"""Signed token tests + the Continue/Cancel endpoints that use them."""

import base64
import json
from datetime import timedelta

import pytest
from itsdangerous import URLSafeTimedSerializer

from app.models import SubscriptionStatus
from app.timeutils import today_local
from app.tokens import TokenError, make_token, read_token


# ---------------------------------------------------------------- tokens
def test_valid_token_round_trip():
    renewal = today_local() + timedelta(days=7)
    token = make_token(5, "confirm", renewal)
    assert read_token(token, "confirm") == (5, renewal)


def test_token_valid_until_end_of_renewal_day():
    assert read_token(make_token(5, "cancel", today_local()), "cancel")[0] == 5


def test_expired_token():
    with pytest.raises(TokenError, match="expired"):
        read_token(make_token(5, "confirm", today_local() - timedelta(days=1)), "confirm")


def test_wrong_action_token_is_rejected():
    token = make_token(5, "confirm", today_local() + timedelta(days=7))
    with pytest.raises(TokenError, match="not valid"):
        read_token(token, "cancel")


def test_tampered_subscription_id_is_rejected():
    token = make_token(5, "confirm", today_local() + timedelta(days=7))
    payload, timestamp, signature = token.split(".")
    data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    data["subscription_id"] = 6  # attacker edits the id but keeps the old signature
    forged = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).decode().rstrip("=")
    with pytest.raises(TokenError, match="not valid"):
        read_token(f"{forged}.{timestamp}.{signature}", "confirm")


def test_token_signed_with_other_secret_is_rejected():
    fake = URLSafeTimedSerializer("guessed", salt="billbox-subscription-confirm").dumps(
        {"subscription_id": 5, "action": "confirm", "renewal_date": str(today_local())}
    )
    with pytest.raises(TokenError):
        read_token(fake, "confirm")


@pytest.mark.parametrize("token", ["", "abc", "a.b.c"])
def test_garbage_tokens_are_rejected(token):
    with pytest.raises(TokenError):
        read_token(token, "confirm")


# ---------------------------------------------------------------- /actions endpoints
def test_get_shows_page_without_changing_status(client, db, make_sub):
    sub = make_sub(days=7, status=SubscriptionStatus.REMINDER_SENT)
    r = client.get("/actions/confirm", params={"token": make_token(sub.id, "confirm", sub.renewal_date)})
    assert r.status_code == 200
    assert "Yes, continue" in r.text
    db.refresh(sub)
    assert sub.status == SubscriptionStatus.REMINDER_SENT


def test_post_confirm_then_idempotent(client, db, make_sub):
    sub = make_sub(days=7, status=SubscriptionStatus.REMINDER_SENT)
    token = make_token(sub.id, "confirm", sub.renewal_date)
    r = client.post("/actions/confirm", data={"token": token})
    assert r.status_code == 200 and "all set" in r.text
    db.refresh(sub)
    assert sub.status == SubscriptionStatus.CONFIRMED
    again = client.post("/actions/confirm", data={"token": token})
    assert again.status_code == 200 and "Already confirmed" in again.text


def test_switch_confirmed_to_cancelled_before_renewal_day(client, db, make_sub):
    sub = make_sub(days=3, status=SubscriptionStatus.CONFIRMED)
    client.post("/actions/cancel", data={"token": make_token(sub.id, "cancel", sub.renewal_date)})
    db.refresh(sub)
    assert sub.status == SubscriptionStatus.CANCELLED


def test_no_switching_on_renewal_day(client, db, make_sub):
    sub = make_sub(days=0, status=SubscriptionStatus.CONFIRMED)
    r = client.post("/actions/cancel", data={"token": make_token(sub.id, "cancel", sub.renewal_date)})
    assert r.status_code == 400
    db.refresh(sub)
    assert sub.status == SubscriptionStatus.CONFIRMED


def test_expired_subscription_and_bad_tokens_get_400_page(client, make_sub):
    expired = make_sub(days=5, status=SubscriptionStatus.EXPIRED)
    expired_token = make_token(expired.id, "confirm", expired.renewal_date)
    assert client.post("/actions/confirm", data={"token": expired_token}).status_code == 400
    assert client.get("/actions/confirm", params={"token": "tampered"}).status_code == 400
    assert client.get("/actions/cancel").status_code == 400  # missing token -> friendly page, not JSON


def test_link_from_old_email_is_out_of_date(client, db, make_sub):
    sub = make_sub(days=7, status=SubscriptionStatus.REMINDER_SENT)
    old_token = make_token(sub.id, "confirm", sub.renewal_date)
    sub.renewal_date += timedelta(days=30)
    db.commit()
    r = client.get("/actions/confirm", params={"token": old_token})
    assert r.status_code == 400 and "out of date" in r.text
