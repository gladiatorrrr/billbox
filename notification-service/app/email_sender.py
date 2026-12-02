"""
email_sender.py — build the reminder email from templates and send it over SMTP.

SMTP = the standard protocol for sending email. Locally it goes to Mailpit
(localhost:1025, nothing really delivered); with Gmail settings in .env it goes
to smtp.gmail.com:587. The code is the same — only .env changes.

Three functions, used by consumer.py in this order:
    render_reminder(event)   -> (subject, text, html)        build the email content
    send_with_retry(...)     -> tries send_email() up to 4 times with waits of 1 s, 2 s, 4 s
    send_email(...)          -> ONE attempt: connect to the SMTP server and hand over the email
"""

import logging
import smtplib  # Python's built-in SMTP client
import ssl  # for encrypting the connection (STARTTLS)
import time
from email.message import EmailMessage  # Python's built-in way to build an email
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from app.config import settings
from app.events import PaymentSucceededEvent, ReminderEvent, SubscriptionEndedEvent

logger = logging.getLogger(__name__)

# Jinja2 loads templates from app/templates/.
# autoescape for .html: if a user's name contained "<script>", it's shown as text, not run as HTML.
# StrictUndefined: a typo like {{ user_nmae }} raises an error instead of silently printing nothing.
_templates = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),  # this file's folder + /templates
    autoescape=select_autoescape(["html"]),
    undefined=StrictUndefined,
)


class EmailSendError(Exception):
    """Sending failed even after all retries.

    Our own exception type, so consumer.py can catch exactly this case
    (-> release lock + DLQ) without accidentally catching unrelated errors.
    """


def _render_pair(name: str, context: dict) -> tuple[str, str]:
    """Render templates/<name>.txt and templates/<name>.html with the same values."""
    text = _templates.get_template(f"{name}.txt").render(context)
    html = _templates.get_template(f"{name}.html").render(context)
    return text, html


def _nice(d) -> str:
    return d.strftime("%d %B %Y")  # "08 December 2026"


def render_email(event) -> tuple[str, str, str]:
    """Pick the right email for the event type. Returns (subject, text, html).

    This is the "routing by event_type": one consumer, three kinds of email.
    """
    if isinstance(event, ReminderEvent):
        return render_reminder(event)
    if isinstance(event, PaymentSucceededEvent):
        return render_receipt(event)
    if isinstance(event, SubscriptionEndedEvent):
        return render_ended(event)
    raise ValueError(f"No email template for {type(event).__name__}")


def render_receipt(event: PaymentSucceededEvent) -> tuple[str, str, str]:
    """Receipt email for PAYMENT_SUCCEEDED."""
    price = f"₹{event.amount_inr:,}"
    context = {
        "user_name": event.user_name,
        "plan_name": event.plan_name,
        "amount": price,
        "payment_id": event.payment_id,
        "period": f"{_nice(event.period_start)} – {_nice(event.period_end)}",
        "next_renewal_date": _nice(event.next_renewal_date),
        "paid_on": _nice(event.created_at),
    }
    subject = f"Payment received: {price} for your {event.plan_name} plan"
    return (subject, *_render_pair("receipt", context))


def render_ended(event: SubscriptionEndedEvent) -> tuple[str, str, str]:
    """'Your subscription has ended' email for SUBSCRIPTION_ENDED."""
    context = {
        "user_name": event.user_name,
        "plan_name": event.plan_name,
        "ended_on": _nice(event.ended_on),
        "reason": event.reason,   # the template words it differently for "cancelled" / "no_reply"
    }
    subject = f"Your {event.plan_name} plan has ended"
    return (subject, *_render_pair("ended", context))


def render_reminder(event: ReminderEvent) -> tuple[str, str, str]:
    """Return (subject, plain_text_body, html_body) for a RENEWAL_REMINDER event."""
    # days_left = the real number (Step 6); older events only have days_before (the tier)
    days = event.days_left if event.days_left is not None else event.days_before
    days_text = "1 day" if days == 1 else f"{days} days"  # "1 day" but "3 days"

    # The values the templates can use as {{ name }}
    context = {
        "user_name": event.user_name,
        "plan_name": event.plan_name,
        "price": f"₹{event.price_inr:,}",                     # 799 -> "₹799", 1299 -> "₹1,299"
        "renewal_date": event.renewal_date.strftime("%d %B %Y"),  # "08 December 2026"
        "days_text": days_text,
        # The signed links from the event (None for old events -> templates hide the buttons).
        # We don't need the secret: we just copy the links subscription-service made.
        "confirm_url": event.confirm_url,
        "cancel_url": event.cancel_url,
    }
    subject = f"Your {event.plan_name} plan renews in {days_text}"
    # get_template() reads the file; render() replaces every {{ ... }} with the values above
    text = _templates.get_template("reminder.txt").render(context)
    html = _templates.get_template("reminder.html").render(context)
    return subject, text, html


def send_email(to: str, subject: str, text: str, html: str) -> None:
    """Send ONE email. Raises an exception if anything goes wrong."""
    # An email with two versions of the body: plain text + HTML.
    # The reader's email app shows HTML if it can, otherwise the text.
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)                      # the plain-text version
    msg.add_alternative(html, subtype="html")  # the HTML version (same message, other format)

    # `with` = open the connection, and ALWAYS close it at the end (even after an error).
    # timeout -> give up if the server doesn't answer in N seconds (instead of hanging forever).
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds) as smtp:
        if settings.smtp_use_tls:
            smtp.starttls(context=ssl.create_default_context())  # encrypt the connection (Gmail requires it)
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)  # Gmail: your address + App Password
        smtp.send_message(msg)  # hand the email to the server. If this returns, the server accepted it.


def send_with_retry(to: str, subject: str, text: str, html: str) -> int:
    """Send, retrying with backoff (1 s, 2 s, 4 s). Returns the number of attempts used.

    Raises EmailSendError if every attempt failed.

    "Backoff" = wait a bit longer after each failure. A server that's briefly
    overloaded or restarting gets time to recover, and we don't hammer it.
    """
    delays = settings.retry_delays_seconds     # [1, 2, 4]
    max_attempts = len(delays) + 1             # 1 first try + 3 retries = 4

    for attempt in range(1, max_attempts + 1):  # attempt = 1, 2, 3, 4
        try:
            send_email(to, subject, text, html)
            return attempt                      # success -> stop here
        except (smtplib.SMTPException, OSError) as e:
            # SMTPException = the server said no (e.g. bad login, recipient refused)
            # OSError covers "connection refused", timeouts, DNS errors...
            logger.warning("Send attempt %d/%d to %s failed: %s", attempt, max_attempts, to, e)
            if attempt == max_attempts:
                # Out of attempts -> raise OUR error. "from e" keeps the original error attached.
                raise EmailSendError(f"{type(e).__name__}: {e} (after {max_attempts} attempts)") from e
            time.sleep(delays[attempt - 1])     # after attempt 1 wait 1 s, after 2 wait 2 s, after 3 wait 4 s
