"""
tokens.py — signed tokens for the Continue / Cancel links in reminder emails.

A token is the data {subscription_id, action, renewal_date} plus a SIGNATURE made with
our secret key (TOKEN_SECRET). Anyone can read the data inside a token (it's only
base64-encoded, not encrypted), but nobody can CHANGE it without the secret: changing
even one character makes the signature check fail.

    make_token(5, "confirm", date(2026, 12, 9))
      -> "eyJzdWJzY3JpcHRpb25faWQiOjUsLi4u.Z0x1aQ.k3j2h1..."
          └─ the data (base64) ─────────┘ └time┘ └signature┘

Three rules make a token useless anywhere else:
  1. Signature  -> can't edit subscription_id / renewal_date / action
  2. Salt per action -> a "confirm" token fails signature check on the cancel endpoint
                        (and the action inside is checked again, belt and braces)
  3. Expiry     -> invalid after the renewal date has passed (end of that day, India time)
"""

from datetime import date

from itsdangerous import BadSignature, URLSafeTimedSerializer

from app.config import settings
from app.timeutils import today_local

ACTIONS = ("confirm", "cancel")


class TokenError(Exception):
    """The link is invalid, tampered with, for another action, or expired.

    The message is safe to show to the user on the error page.
    """


def _serializer(action: str) -> URLSafeTimedSerializer:
    # The salt is mixed into the signature. Different salt per action means a token
    # signed for "confirm" simply does not verify when checked as a "cancel" token.
    return URLSafeTimedSerializer(settings.token_secret, salt=f"billbox-subscription-{action}")


def make_token(subscription_id: int, action: str, renewal_date: date) -> str:
    """Create a signed, URL-safe token for one subscription + one action + one renewal."""
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action!r}")
    data = {"subscription_id": subscription_id, "action": action, "renewal_date": renewal_date.isoformat()}
    return _serializer(action).dumps(data)


def read_token(token: str, expected_action: str) -> tuple[int, date]:
    """Check a token and return (subscription_id, renewal_date). Raises TokenError if not valid."""
    if not token:
        raise TokenError("This link is incomplete. Please use the button in your email.")

    try:
        # loads() recomputes the signature with OUR secret + salt and compares.
        # Any edit to the token, a different secret, or the wrong action's salt -> BadSignature.
        data = _serializer(expected_action).loads(token)
    except BadSignature:
        raise TokenError("This link is not valid. It may have been copied incorrectly.") from None

    # The signature already guarantees this, but checking it again costs nothing.
    if data.get("action") != expected_action:
        raise TokenError("This link is not valid for this action.")

    renewal_date = date.fromisoformat(data["renewal_date"])

    # Valid until the END of the renewal day (India time). From the next day on it's expired.
    # (We trust renewal_date here because it's inside the signed data — nobody could change it.)
    if today_local() > renewal_date:
        raise TokenError("This link has expired because the renewal date has passed.")

    return data["subscription_id"], renewal_date
