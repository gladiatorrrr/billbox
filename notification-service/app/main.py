"""
main.py — entry point of notification-service (a plain Python worker, no web server).

Run from notification-service/:
    python -m app.main
           │  └── run the module app/main.py ...
           └──── ... as part of the "app" package, so imports like `from app import ...` work

What happens when it starts:
    1. Set up logging
    2. Register Ctrl+C / kill handlers (so we can stop cleanly)
    3. Check Redis is reachable (fail fast with a clear error if not)
    4. Make sure the Kafka topics exist
    5. Run the consumer loop until asked to stop (see consumer.py)

Ctrl+C once  -> finish the current message, commit, leave the consumer group, exit.
Ctrl+C twice -> exit immediately.
"""

import logging
import signal  # lets us react to Ctrl+C (SIGINT) and `kill` / `docker stop` (SIGTERM)

# Configure logging FIRST, before importing our modules, so any message they log
# while being imported is already formatted nicely.
#   level=INFO  -> show INFO, WARNING and ERROR messages (hide DEBUG)
#   format      -> "2026-12-02 00:05:28,801 INFO [app.consumer] message..."
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")

# "noqa: E402" tells code linters "yes, I know these imports aren't at the very top — on purpose".
from app import consumer, dedup  # noqa: E402
from app.config import settings  # noqa: E402

logger = logging.getLogger("app.main")

# A simple "please stop" flag. The signal handler sets it to True;
# the consumer loop checks it once per second (see consumer.run).
_stop = False


def _handle_signal(signum, frame) -> None:
    """Called by Python when you press Ctrl+C (SIGINT) or run `kill` / `docker stop` (SIGTERM).

    We DON'T exit right here: we might be in the middle of sending an email.
    We only set the flag, so the loop finishes the current message, commits it, and then stops.
    """
    global _stop  # we want to change the module-level _stop, not create a local variable
    if _stop:
        # Already asked once and user pressed Ctrl+C again -> they're impatient, stop now.
        raise KeyboardInterrupt
    _stop = True
    logger.info("Shutdown requested (%s): finishing the current message...", signal.Signals(signum).name)


def main() -> None:
    # Tell Python: "when SIGINT or SIGTERM arrives, call _handle_signal instead of crashing"
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    # Check Redis now. If the password is wrong or Redis is down, we crash here with a
    # clear error, instead of later in the middle of processing a message.
    dedup.check_connection()
    logger.info("Redis OK (%s:%s db %s)", settings.redis_host, settings.redis_port, settings.redis_db)
    logger.info("SMTP: %s:%s (TLS: %s)", settings.smtp_host, settings.smtp_port, settings.smtp_use_tls)

    # Create "renewal-reminders" and "renewal-reminders-dlq" if they don't exist yet
    consumer.ensure_topics()

    # Runs until _stop becomes True. We pass a small function (lambda) instead of the
    # value itself, so the loop always reads the CURRENT value of _stop.
    consumer.run(stop_requested=lambda: _stop)
    logger.info("Bye")


# This block only runs when the file is executed (python -m app.main),
# not when another file imports it.
if __name__ == "__main__":
    main()
