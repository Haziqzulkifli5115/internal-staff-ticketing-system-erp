"""Load test: many staff using PartsDesk at the same time (Step 8).

Needs Locust (once, in the backend virtual environment):  python -m pip install -r requirements-loadtest.txt

Start the API WITHOUT --reload and with several processes, as it would run for real:
    uvicorn app.main:app --port 8000 --workers 4
Then, from the backend folder:
    locust -f loadtest/locustfile.py --host http://localhost:8000 --headless -u 50 -r 5 -t 3m --csv loadtest/results/50users
or without --headless and open http://localhost:8089 to watch live charts.

What a simulated person does (wait 1-5 s between actions, like a real person reading):
    staff:        list my tickets, open one
    reps / heads: look at the department queue, open tickets, list documents
    management:   overview (all tickets)
Every request is a real one: login rules, row-level security and the database all take part.

By default it does NOT create tickets or search, because those call OpenAI (cost) and the AI limits
would kick in. To include them:
    set LOAD_CREATE=1   new tickets now and then; run the worker with LLM_PROVIDER=fake and
                        EMBED_PROVIDER=fake so the AI part is free
    set LOAD_SEARCH=1   document search (embeds every query)
The demo users log in once at the start and share their tokens (valid 15 minutes): keep runs shorter.
"""

import os
import random
from pathlib import Path

from dotenv import dotenv_values
from locust import HttpUser, between, events, task

PASSWORD = dotenv_values(Path(__file__).resolve().parents[2] / ".env").get("DEMO_PASSWORD") or os.environ.get("DEMO_PASSWORD")
ACCOUNTS = {
    "staff": ["staff@tekmotif.test", "engineer@tekmotif.test"],
    "dept": ["prc.rep@tekmotif.test", "prc.head@tekmotif.test", "prd.rep@tekmotif.test", "qua.rep@tekmotif.test",
             "eng.rep@tekmotif.test", "hr.rep@tekmotif.test"],
    "management": ["gm@tekmotif.test"],
}
TOKENS: dict[str, list[str]] = {}
CREATE = os.environ.get("LOAD_CREATE") == "1"
SEARCH = os.environ.get("LOAD_SEARCH") == "1"
QUESTIONS = ["How many RM-FST-M10B do we have in stock?", "How many days of annual leave do I get?",
             "What is the tolerance for FG-BR-220 mounting holes?", "When is the next delivery from Lembah Steel?"]


@events.test_start.add_listener
def log_in_everyone(environment, **_):
    """Log in once per demo account (logging in 50 times would rightly trip the login rate limit)."""
    import httpx
    if not PASSWORD:
        raise SystemExit("DEMO_PASSWORD is not set in .env (python scripts/seed_demo.py)")
    for group, emails in ACCOUNTS.items():
        for email in emails:
            r = httpx.post(f"{environment.host}/auth/login", json={"email": email, "password": PASSWORD}, timeout=30)
            if r.status_code == 200:
                TOKENS.setdefault(group, []).append(r.json()["access_token"])
            else:
                print(f"Login failed for {email}: {r.status_code}")
    if not TOKENS:
        raise SystemExit("No demo user could log in. Is the API running and seed_demo.py done?")


class PartsDeskUser(HttpUser):
    abstract = True
    wait_time = between(1, 5)
    group = "staff"

    def on_start(self):
        self.headers = {"Authorization": f"Bearer {random.choice(TOKENS[self.group])}"}
        self.ticket_ids: list[str] = []

    def get(self, url, name=None):
        return self.client.get(url, headers=self.headers, name=name or url)

    def open_a_ticket(self):
        if self.ticket_ids:
            self.get(f"/tickets/{random.choice(self.ticket_ids)}", name="/tickets/[id]")


class Staff(PartsDeskUser):
    weight = 6
    group = "staff"

    @task(5)
    def my_tickets(self):
        r = self.get("/tickets?scope=mine&limit=50", name="/tickets?scope=mine")
        if r.ok:
            self.ticket_ids = [t["id"] for t in r.json()][:20]

    @task(3)
    def open_ticket(self):
        self.open_a_ticket()

    @task(1)
    def ask(self):
        if CREATE:
            self.client.post("/tickets", headers=self.headers, name="POST /tickets",
                             json={"subject": "Load test question", "question": random.choice(QUESTIONS)})

    @task(1)
    def search(self):
        if SEARCH:
            self.client.post("/search", headers=self.headers, name="POST /search",
                             json={"query": random.choice(QUESTIONS)})


class DepartmentStaff(PartsDeskUser):
    weight = 3
    group = "dept"

    @task(5)
    def queue(self):
        r = self.get("/tickets?scope=department&limit=100", name="/tickets?scope=department")
        if r.ok:
            self.ticket_ids = [t["id"] for t in r.json()][:20]

    @task(4)
    def open_ticket(self):
        self.open_a_ticket()

    @task(2)
    def documents(self):
        self.get("/documents?limit=200", name="/documents")


class Management(PartsDeskUser):
    weight = 1
    group = "management"

    @task
    def overview(self):
        self.get("/tickets?scope=all&limit=200", name="/tickets?scope=all")
