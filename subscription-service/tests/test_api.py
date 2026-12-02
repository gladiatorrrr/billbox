"""API tests: users, plans, subscriptions, payments and error codes — through HTTP, in-process.

Note on validation errors: FastAPI's default is 422, but main.py turns them into 400
("bad input"), so these tests expect 400 for invalid bodies.
"""

from datetime import date, timedelta

from conftest import BASIC, PREMIUM, STANDARD

from app.models import SubscriptionStatus


def create_user(client, name="Asha", email="asha@example.com"):
    return client.post("/users", json={"name": name, "email": email})


# ---------------------------------------------------------------- users
def test_create_user_returns_201_and_lowercases_email(client):
    r = create_user(client, email="Asha@Example.COM")
    assert r.status_code == 201
    body = r.json()
    assert body["id"] == 1
    assert body["email"] == "asha@example.com"
    assert "created_at" in body


def test_duplicate_email_is_409_even_with_different_case(client):
    create_user(client)
    r = create_user(client, name="Other", email="ASHA@example.com")
    assert r.status_code == 409
    assert "already registered" in r.json()["detail"]


def test_invalid_email_is_400_with_field_details(client):
    r = create_user(client, email="not-an-email")
    assert r.status_code == 400
    assert r.json()["detail"][0]["loc"] == ["body", "email"]


def test_missing_name_is_400(client):
    r = client.post("/users", json={"email": "a@example.com"})
    assert r.status_code == 400


def test_get_user_and_404(client):
    create_user(client)
    assert client.get("/users/1").json()["name"] == "Asha"
    r = client.get("/users/999")
    assert r.status_code == 404
    assert r.json()["detail"] == "User 999 not found"


def test_find_user_by_email(client):
    create_user(client)
    assert client.get("/users/by-email", params={"email": "ASHA@example.com"}).json()["id"] == 1
    assert client.get("/users/by-email", params={"email": "nobody@example.com"}).status_code == 404
    assert client.get("/users/by-email", params={"email": "bad"}).status_code == 400


# ---------------------------------------------------------------- plans
def test_list_plans_sorted_by_price(client):
    plans = client.get("/plans").json()
    assert [(p["name"], p["price_inr"]) for p in plans] == [("Basic", 199), ("Standard", 499), ("Premium", 799)]
    assert all(p["billing_cycle_days"] == 30 for p in plans)


# ---------------------------------------------------------------- subscriptions
def test_subscribe_sets_renewal_date_and_active(client):
    create_user(client)
    r = client.post("/subscriptions", json={"user_id": 1, "plan_id": PREMIUM, "start_date": "2026-12-01"})
    assert r.status_code == 201
    sub = r.json()
    assert sub["renewal_date"] == "2026-12-31"           # start + 30 days
    assert sub["status"] == "ACTIVE"
    assert sub["plan"]["name"] == "Premium"              # nested plan
    assert sub["last_reminder_sent_at"] is None


def test_subscribe_without_start_date_uses_today(client):
    create_user(client)
    sub = client.post("/subscriptions", json={"user_id": 1, "plan_id": BASIC}).json()
    start = date.fromisoformat(sub["start_date"])
    assert date.fromisoformat(sub["renewal_date"]) - start == timedelta(days=30)


def test_subscribe_unknown_user_or_plan_is_404(client):
    create_user(client)
    assert client.post("/subscriptions", json={"user_id": 99, "plan_id": BASIC}).status_code == 404
    r = client.post("/subscriptions", json={"user_id": 1, "plan_id": 99})
    assert r.status_code == 404
    assert r.json()["detail"] == "Plan 99 not found"


def test_get_subscription_and_list_for_user(client):
    create_user(client)
    client.post("/subscriptions", json={"user_id": 1, "plan_id": BASIC})
    client.post("/subscriptions", json={"user_id": 1, "plan_id": PREMIUM})
    assert client.get("/subscriptions/2").json()["plan"]["name"] == "Premium"
    assert [s["id"] for s in client.get("/users/1/subscriptions").json()] == [1, 2]
    assert client.get("/subscriptions/99").status_code == 404
    assert client.get("/users/99/subscriptions").status_code == 404


def test_change_plan(client):
    create_user(client)
    sub = client.post("/subscriptions", json={"user_id": 1, "plan_id": BASIC}).json()
    r = client.patch("/subscriptions/1/plan", json={"plan_id": STANDARD})
    assert r.status_code == 200
    assert r.json()["plan"]["name"] == "Standard"
    assert r.json()["renewal_date"] == sub["renewal_date"]  # renewal date is kept


def test_change_plan_errors(client):
    create_user(client)
    client.post("/subscriptions", json={"user_id": 1, "plan_id": BASIC})
    assert client.patch("/subscriptions/1/plan", json={"plan_id": BASIC}).status_code == 400   # same plan
    assert client.patch("/subscriptions/1/plan", json={"plan_id": 99}).status_code == 404      # unknown plan
    assert client.patch("/subscriptions/99/plan", json={"plan_id": BASIC}).status_code == 404  # unknown sub
    client.post("/subscriptions/1/cancel")
    r = client.patch("/subscriptions/1/plan", json={"plan_id": PREMIUM})
    assert r.status_code == 400
    assert "CANCELLED" in r.json()["detail"]


def test_cancel_and_cancel_twice(client):
    create_user(client)
    client.post("/subscriptions", json={"user_id": 1, "plan_id": BASIC})
    r = client.post("/subscriptions/1/cancel")
    assert r.status_code == 200
    assert r.json()["status"] == SubscriptionStatus.CANCELLED.value
    r = client.post("/subscriptions/1/cancel")
    assert r.status_code == 400
    assert r.json()["detail"] == "Subscription is already CANCELLED"


# ---------------------------------------------------------------- payments + misc
def test_payments_empty_and_404(client):
    create_user(client)
    assert client.get("/users/1/payments").json() == []
    assert client.get("/users/99/payments").status_code == 404


def test_cors_allows_only_configured_origin(client):
    allowed = client.get("/plans", headers={"Origin": "http://localhost:5173"})
    other = client.get("/plans", headers={"Origin": "http://evil.example"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "access-control-allow-origin" not in other.headers


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}
