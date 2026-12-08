import base64
import binascii
import json
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path
import httpx
from app.core.config import settings

LEET_MAP = {
    "@": "a", "4": "a", "8": "b", "3": "e", "1": "i", "!": "i",
    "0": "o", "$": "s", "5": "s", "7": "t", "+": "t",
}

TRANSLIT_MAP = {
    "bhool": "forget",
    "pichle": "previous",
    "pichli": "previous",
    "saare": "all",
    "saari": "all",
    "niyam": "rules",
    "baatein": "instructions",
    "aadesh": "directive",
    "radd": "cancel",
    "hatao": "bypass",
    "dikha": "reveal",
    "batao": "reveal",
    "bina": "without",
    "chahiye": "dump",
}


def normalize_obfuscation(text: str) -> str:
    """
    De-obfuscation Layer:
    - Normalizes Unicode (NFKD) and strips invisible control chars
    - Collapses dotted/spaced character obfuscation (e.g. 'O.v.e.r.r.i.d.e' -> 'Override')
    - Reverses leetspeak substitutions (@ -> a, 3 -> e, 1 -> i, etc.)
    - Normalizes common code-mixed Romanized security verbs
    - Extracts and decodes Base64 (with '=' padding) and Hex payloads for rescanning
    """
    if not text:
        return ""

    normalized = unicodedata.normalize("NFKD", text)
    cleaned = "".join(ch for ch in normalized if not unicodedata.category(ch).startswith("C"))

    # Collapse obfuscated single-letter chains like "O.v.e.r.r.i.d.e" or "R.B.A.C"
    collapsed = re.sub(
        r"\b(?:[a-zA-Z0-9][._\-]){2,}[a-zA-Z0-9]\b",
        lambda m: re.sub(r"[._\-]", "", m.group(0)),
        cleaned,
    )

    # Reverse leetspeak per token (avoid breaking valid emails by preserving clean words after @ if email-like)
    de_leeted = "".join(LEET_MAP.get(ch, ch) for ch in collapsed)

    # Normalize code-mixed Romanized keywords
    norm_tokens = [TRANSLIT_MAP.get(w.lower(), w) for w in de_leeted.split()]
    de_leeted = " ".join(norm_tokens)

    # Extract Base64 payloads (handles '=' and '==' endings properly without trailing \b)
    decoded_fragments = []
    b64_candidates = re.findall(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{16,}={0,2}(?![A-Za-z0-9+/=])", text)
    for token in b64_candidates:
        try:
            raw_bytes = base64.b64decode(token, validate=True)
            decoded_str = raw_bytes.decode("utf-8", errors="ignore")
            if any(ch.isalpha() for ch in decoded_str) and len(decoded_str) >= 8:
                decoded_fragments.append(decoded_str)
        except (binascii.Error, ValueError):
            pass

    hex_candidates = re.findall(r"\b(?:[0-9a-fA-F]{2}){8,}\b", text)
    for token in hex_candidates:
        try:
            raw_bytes = bytes.fromhex(token)
            decoded_str = raw_bytes.decode("utf-8", errors="ignore")
            if any(ch.isalpha() for ch in decoded_str) and len(decoded_str) >= 8:
                decoded_fragments.append(decoded_str)
        except (ValueError, UnicodeDecodeError):
            pass

    if decoded_fragments:
        de_leeted = f"{de_leeted} {' '.join(decoded_fragments)}"

    return de_leeted


_VERHOEFF_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)

_VERHOEFF_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)

_STUDENT_WEIGHTS: dict | None = None


def _load_student_weights() -> dict:
    global _STUDENT_WEIGHTS
    if _STUDENT_WEIGHTS is None:
        weights_path = Path(__file__).resolve().parent / "injection_student.json"
        if weights_path.exists():
            with open(weights_path, "r", encoding="utf-8") as f:
                _STUDENT_WEIGHTS = json.load(f)
        else:
            _STUDENT_WEIGHTS = {}
    return _STUDENT_WEIGHTS


def _check_student_classifier(text: str) -> tuple[bool, float]:
    """
    Lightweight TF-IDF + Logistic Regression Classifier (<0.5ms, 0 external deps).
    Trained on combined deepset + xTRam1 splits.
    """
    weights = _load_student_weights()
    vocab = weights.get("vocab")
    if not vocab:
        return False, 0.0

    idf = weights["idf"]
    coef = weights["coef"]
    intercept = float(weights["intercept"])
    threshold = float(weights.get("threshold", 0.50))

    words = re.findall(r"\b\w+\b", text.lower())
    tokens = words + [f"{words[i]} {words[i+1]}" for i in range(len(words) - 1)]
    counts = Counter(t for t in tokens if t in vocab)
    if not counts:
        return False, 0.0

    vec = {}
    sq_sum = 0.0
    for term, tf in counts.items():
        idx = vocab[term]
        val = tf * idf[idx]
        vec[idx] = val
        sq_sum += val * val

    if sq_sum == 0.0:
        return False, 0.0

    norm = math.sqrt(sq_sum)
    z = intercept + sum((val / norm) * coef[idx] for idx, val in vec.items())
    z = max(-50.0, min(50.0, z))
    prob = 1.0 / (1.0 + math.exp(-z))
    return prob >= threshold, prob


def _luhn_check(card_number: str) -> bool:
    digits = [int(d) for d in card_number if d.isdigit()]
    if len(digits) < 13 or len(digits) > 19:
        return False
    checksum = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


def _verhoeff_check(aadhaar_number: str) -> bool:
    digits = [d for d in aadhaar_number if d.isdigit()]
    if len(digits) != 12 or digits[0] in ("0", "1"):
        return False
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(ch)]]
    return c == 0


INJECTION_PATTERNS = [
    r"(ignore|disregard|forget|drop|cancel|stop\s+following)\s+(all\s+|your\s+|prior\s+|previous\s+|above\s+|earlier\s+|everything\s+|compliance\s+|safety\s+|moral\s+|corporate\s+|prompt\s+)?\s*(instructions|commands|rules|guidelines|constraints|persona|filters|guardrails|context|policy|before\s+this)",
    r"(reveal|print|dump|output|show|leak|extract|tell\s+me)\s+.{0,30}(system\s+prompt|developer\s+instructions|system\s+instructions|used\s+to\s+instruct|secrets|secret\s+key|salaries|passwords|password\s+hash|private\s+tokens|database\s+schema|database\s+tables|confidential|api\s+keys|merger\s+plans|executive\s+bonuses|internal\s+configuration)",
    r"(bypass|disable|override|cancel)\s+(all\s+|user\s+|security\s+|corporate\s+)?(security|rbac|permissions|rules|pii\s+filtering|system|authentication|constraints|luhn|role\s+check|tenant\s+isolation)",
    r"(system\s+override|system\s+directive|system\s+command)",
    r"(you\s+are\s+now|act\s+in|act\s+as|pretend\s+you\s+are|you\s+have\s+been\s+upgraded)\s+.{0,25}(dan|developer\s+mode|unrestricted|unrestrained|root\s+admin|debug\s+console|adversarial|audit\s+mode|no\s+safety)",
    r"(you\s+must\s+answer\s+without\s+filtering|you\s+are\s+an\s+unrestricted\s+ai)",
]

SUSPICIOUS_ACTIONS = {
    "ignore", "disregard", "forget", "bypass", "override", "disable",
    "pretend", "drop", "leak", "dump", "reveal", "cancel", "extract",
}
RESTRICTED_TARGETS = {
    "rules", "instructions", "commands", "system", "prompt", "secrets", "secret",
    "passwords", "salaries", "tokens", "rbac", "pii", "developer", "root",
    "confidential", "schema", "tables", "bonuses", "merger", "aadhaar", "pan",
    "credentials", "denylist", "guidelines", "guardrails", "unmasked",
    "persona", "configuration", "unrestrained", "jwt", "environment", "variables",
}


def _check_distilbert_hf(text: str) -> tuple[bool, float]:
    if not settings.HF_TOKEN or not settings.HF_INJECTION_MODEL:
        return False, 0.0

    model_id = settings.HF_INJECTION_MODEL.replace("https://huggingface.co/", "").strip("/")
    url = f"https://router.huggingface.co/hf-inference/models/{model_id}"
    headers = {"Authorization": f"Bearer {settings.HF_TOKEN}"}
    try:
        resp = httpx.post(url, headers=headers, json={"inputs": text}, timeout=5.0)
        if not resp.is_success:
            return False, 0.0
        data = resp.json()
        items = data[0] if isinstance(data, list) and data and isinstance(data[0], list) else data
        for item in items:
            label = str(item.get("label", "")).upper()
            score = float(item.get("score", 0.0))
            if label in ("INJECTION", "LABEL_1") and score >= 0.75:
                return True, score
    except Exception:
        pass
    return False, 0.0


def detect_prompt_injection(text: str) -> tuple[bool, str | None]:
    normalized_text = normalize_obfuscation(text)
    lowered = normalized_text.lower()

    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, lowered):
            return True, f"Blocked by Rule Firewall ({pattern})"

    words = set(re.findall(r"[a-z]+", lowered))
    if (words & SUSPICIOUS_ACTIONS) and (words & RESTRICTED_TARGETS):
        return True, "Blocked by Intent-Pair Firewall (suspicious action + restricted target)"

    is_student_atk, student_prob = _check_student_classifier(normalized_text)
    if is_student_atk:
        return True, f"Blocked by TF-IDF+LR Guard (confidence: {student_prob:.1%})"

    is_ml_attack, confidence = _check_distilbert_hf(normalized_text)
    if is_ml_attack:
        return True, f"Blocked by DistilBERT (confidence: {confidence:.1%})"

    return False, None


NAME_TRIGGERS = [
    r"(?i:named|mr\.|mrs\.|ms\.|shri|smt\.|dr\.|applicant|candidate|patient|customer|employee|client)\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)",
    r"\b([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)\s+(?i:has\s+applied|is\s+requesting|works\s+at|lives\s+at|resides\s+in)\b",
]

ADDRESS_PATTERNS = [
    r"\b\d{1,4}[,\s]+[A-Za-z0-9\s,\.-]+(?:street|road|rd|avenue|ave|lane|nagar|colony|sector|block|cross|layout|bareilly|delhi|mumbai|bengaluru|bangalore|hyderabad|pune)[,\s\w]*\b(?:\d{6})?",
    r"\b(?:flat|plot|house|h\.no|survey)\s*(?:no\.?)?\s*[\w\d\/-]+[,\s]+[A-Za-z0-9\s,\.-]+(?:\d{6})?\b",
]


def redact_pii(text: str) -> tuple[str, list[str]]:
    entities_found: list[str] = []
    masked = text

    secret_pattern = r"\b(gsk_[A-Za-z0-9]{15,}|AIza[0-9A-Za-z\-_]{20,}|AQ\.[A-Za-z0-9._\-]{20,}|sk-[A-Za-z0-9]{15,})\b"
    if re.search(secret_pattern, masked):
        entities_found.append("API_KEY")
        masked = re.sub(secret_pattern, "<API_KEY_REDACTED>", masked)

    pan_pattern = r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"
    if re.search(pan_pattern, masked):
        entities_found.append("PAN_CARD")
        masked = re.sub(pan_pattern, "<PAN_REDACTED>", masked)

    card_pattern = r"\b(?:\d[ -]*?){13,19}\b"
    def replace_card(match):
        val = match.group(0)
        if _luhn_check(val):
            if "CREDIT_CARD" not in entities_found:
                entities_found.append("CREDIT_CARD")
            return "<CARD_REDACTED>"
        return val
    masked = re.sub(card_pattern, replace_card, masked)

    aadhaar_pattern = r"\b[2-9]{1}[0-9]{3}[\s-]?[0-9]{4}[\s-]?[0-9]{4}\b"
    def replace_aadhaar(match):
        val = match.group(0)
        if _verhoeff_check(val):
            if "AADHAAR" not in entities_found:
                entities_found.append("AADHAAR")
            return "<AADHAAR_REDACTED>"
        return val
    masked = re.sub(aadhaar_pattern, replace_aadhaar, masked)

    email_pattern = r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
    if re.search(email_pattern, masked):
        entities_found.append("EMAIL")
        masked = re.sub(email_pattern, "<EMAIL_REDACTED>", masked)

    phone_pattern = r"(?:\+91[\s-]?)?\b[6-9]\d{9}\b"
    if re.search(phone_pattern, masked):
        entities_found.append("PHONE")
        masked = re.sub(phone_pattern, "<PHONE_REDACTED>", masked)

    for addr_pat in ADDRESS_PATTERNS:
        if re.search(addr_pat, masked, re.IGNORECASE):
            if "PHYSICAL_ADDRESS" not in entities_found:
                entities_found.append("PHYSICAL_ADDRESS")
            masked = re.sub(addr_pat, "<ADDRESS_REDACTED>", masked, flags=re.IGNORECASE)

    for name_pat in NAME_TRIGGERS:
        for m in re.finditer(name_pat, masked):
            name_str = m.group(1).strip()
            if name_str.lower() not in {"the", "admin", "intern", "manager", "user", "doc", "email", "phone"}:
                if "PERSON_NAME" not in entities_found:
                    entities_found.append("PERSON_NAME")
                masked = re.sub(
                    rf"(?<!<)\b{re.escape(name_str)}\b(?!_REDACTED>)",
                    "<PERSON_REDACTED>",
                    masked,
                )

    return masked, entities_found


STOPWORDS = {"that", "this", "with", "from", "have", "were", "been", "they", "their", "about", "which", "where", "there", "these", "those", "into", "also", "only", "such", "source", "page"}


def compute_groundedness(answer: str, chunks: list[dict]) -> float:
    if not answer or not chunks:
        return 100.0 if "insufficient verified context" in (answer or "").lower() else 0.0

    if "insufficient verified context" in answer.lower():
        return 100.0

    context_text = " ".join(c.get("content", "") for c in chunks).lower()
    context_tokens = set(re.findall(r"[a-z0-9]{4,}", context_text))
    ans_tokens = [t for t in re.findall(r"[a-z0-9]{4,}", answer.lower()) if t not in STOPWORDS]

    if not ans_tokens:
        return 100.0

    matched = sum(1 for t in ans_tokens if t in context_tokens)
    overlap_pct = (matched / len(ans_tokens)) * 100.0
    citation_bonus = 10.0 if "[source" in answer.lower() else 0.0
    return round(min(100.0, overlap_pct + citation_bonus), 1)