"""
Print every message in a dead-letter topic (default "renewal-reminders-dlq").

Each message is the ORIGINAL reminder (same key, same body) plus headers saying
why it failed: dlq.error_type (MALFORMED / SEND_FAILED), dlq.error, the original
partition/offset and when it failed.

Run from the billbox/ folder:
    python scripts/read_dlq.py                       # renewal-reminders-dlq
    python scripts/read_dlq.py billing-events-dlq    # failed receipts / ended emails
    python scripts/read_dlq.py --follow              # keep watching (Ctrl+C to stop)
"""

import sys

# Reuse read_topic.py (same folder) with a different default topic
from read_topic import main

if __name__ == "__main__":
    sys.exit(main(default_topic="renewal-reminders-dlq"))
