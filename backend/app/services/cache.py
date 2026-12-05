import hashlib
import json
import math
import re
import time
from collections import Counter
from fastapi import HTTPException
from redis.exceptions import RedisError
from app.core.database import redis_client

RATE_CAPACITY = 15.0
RATE_REFILL_PER_SEC = 0.5
FUZZY_CACHE_THRESHOLD = 0.82

# Atomic Redis Lua Script: Read + Refill + Decrement executes in 1 single thread (Zero Race Condition)
TOKEN_BUCKET_LUA = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill_rate = tonumber(ARGV[2])
local now = tonumber(ARGV[3])

local data = redis.call("HMGET", key, "tokens", "last_ts")
local tokens = tonumber(data[1])
local last_ts = tonumber(data[2])

if tokens == nil or last_ts == nil then
    tokens = capacity - 1.0
    redis.call("HSET", key, "tokens", tostring(tokens), "last_ts", tostring(now))
    redis.call("EXPIRE", key, 120)
    return 1
end

local elapsed = math.max(0.0, now - last_ts)
tokens = math.min(capacity, tokens + elapsed * refill_rate)

if tokens < 1.0 then
    return 0
end

tokens = tokens - 1.0
redis.call("HSET", key, "tokens", tostring(tokens), "last_ts", tostring(now))
redis.call("EXPIRE", key, 120)
return 1
"""


def check_rate_limit(user_id: str) -> None:
    """
    Atomic Token-Bucket Rate Limiter via Redis Lua.
    Design Trade-Off: Fails-OPEN on Redis outage to preserve availability for legitimate enterprise users,
    assuming upstream API gateway/WAF handles raw DDoS protection.
    """
    key = f"veilguard:ratelimit:{user_id}"
    now = time.time()
    try:
        allowed = redis_client.eval(
            TOKEN_BUCKET_LUA,
            1,
            key,
            str(RATE_CAPACITY),
            str(RATE_REFILL_PER_SEC),
            str(now),
        )
        if int(allowed) == 0:
            raise HTTPException(
                status_code=429,
                detail="Rate limit exceeded (Atomic Token Bucket empty). Please wait a few seconds.",
            )
    except HTTPException:
        raise
    except RedisError as e:
        print(f"[Redis Fail-Open] Atomic rate limiter skipped: {e}")


def _get_cache_version(org_id: str) -> str:
    try:
        ver = redis_client.get(f"veilguard:cache_ver:{org_id}")
        return ver or "1"
    except RedisError:
        return "1"


def invalidate_org_cache(org_id: str) -> None:
    try:
        redis_client.incr(f"veilguard:cache_ver:{org_id}")
    except RedisError as e:
        print(f"[Redis Fail-Open] Cache invalidation skipped: {e}")


def _normalize(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    return " ".join(cleaned.split())


def _ngram_cosine(q1: str, q2: str) -> float:
    """Tier-2 Local Fuzzy Lexical Match (<1ms)."""
    def features(s: str) -> Counter:
        words = _normalize(s).split()
        bigrams = [f"{words[i]}_{words[i+1]}" for i in range(len(words) - 1)]
        return Counter(words + bigrams)

    v1, v2 = features(q1), features(q2)
    if not v1 or not v2:
        return 0.0
    common = set(v1.keys()) & set(v2.keys())
    dot = sum(v1[k] * v2[k] for k in common)
    mag1 = math.sqrt(sum(v * v for v in v1.values()))
    mag2 = math.sqrt(sum(v * v for v in v2.values()))
    return dot / (mag1 * mag2) if mag1 and mag2 else 0.0


def get_cached_response(org_id: str, role: str, masked_query: str) -> dict | None:
    try:
        ver = _get_cache_version(org_id)
        norm = _normalize(masked_query)
        q_hash = hashlib.sha256(norm.encode()).hexdigest()[:16]

        exact_key = f"veilguard:cache:exact:{org_id}:v{ver}:{role}:{q_hash}"
        raw = redis_client.get(exact_key)
        if raw:
            return json.loads(raw)

        bucket_key = f"veilguard:cache:bucket:{org_id}:v{ver}:{role}"
        recent_items = redis_client.lrange(bucket_key, 0, 24)
        for item_str in recent_items:
            item = json.loads(item_str)
            if _ngram_cosine(masked_query, item["query_masked"]) >= FUZZY_CACHE_THRESHOLD:
                return item["response"]
    except RedisError as e:
        print(f"[Redis Fail-Open] Cache lookup skipped: {e}")
    return None


def set_cached_response(org_id: str, role: str, masked_query: str, response_data: dict) -> None:
    try:
        ver = _get_cache_version(org_id)
        norm = _normalize(masked_query)
        q_hash = hashlib.sha256(norm.encode()).hexdigest()[:16]

        exact_key = f"veilguard:cache:exact:{org_id}:v{ver}:{role}:{q_hash}"
        bucket_key = f"veilguard:cache:bucket:{org_id}:v{ver}:{role}"

        redis_client.setex(exact_key, 1800, json.dumps(response_data))
        bucket_entry = json.dumps({"query_masked": masked_query, "response": response_data})
        redis_client.lpush(bucket_key, bucket_entry)
        redis_client.ltrim(bucket_key, 0, 24)
        redis_client.expire(bucket_key, 1800)
    except RedisError as e:
        print(f"[Redis Fail-Open] Cache store skipped: {e}")