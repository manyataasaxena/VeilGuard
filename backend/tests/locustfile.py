import requests
from locust import HttpUser, task, between, events

ADMIN_TOKEN = ""


@events.test_start.add_listener
def on_test_start(environment, **kwargs):
    global ADMIN_TOKEN
    base = environment.host.rstrip("/")
    r = requests.post(
        f"{base}/auth/login",
        json={"email": "admin@fincorp.com", "password": "demo1234"},
        timeout=15,
    )
    r.raise_for_status()
    ADMIN_TOKEN = r.json()["access_token"]
    print("[Locust] Logged in successfully! Token ready.")


class VeilGuardUser(HttpUser):
    wait_time = between(0.02, 0.1)

    def on_start(self):
        self.headers = {"Authorization": f"Bearer {ADMIN_TOKEN}"}

    @task(5)
    def check_health(self):
        self.client.get("/health")

    @task(3)
    def list_rbac_docs(self):
        self.client.get("/docs/list", headers=self.headers)

    @task(2)
    def get_finops_analytics(self):
        self.client.get("/admin/analytics", headers=self.headers)

    @task(1)
    def ask_cached_or_rate_limited(self):
        with self.client.post(
            "/chat/ask",
            headers=self.headers,
            json={
                "query": "What projects are mentioned in the document?",
                "simulate_failover": False,
            },
            catch_response=True,
        ) as resp:
            if resp.status_code in (200, 429):
                resp.success()
            else:
                resp.failure(f"Unexpected status {resp.status_code}")