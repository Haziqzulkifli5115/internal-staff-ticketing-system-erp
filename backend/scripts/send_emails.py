"""Send queued e-mails from the outbox.

The API already sends right after each request; this catches anything that failed (mail server down)
and retries it. In Step 8 this becomes a background worker in Docker.

Run from the backend folder:
    python scripts/send_emails.py          send once
    python scripts/send_emails.py --loop   keep running, every 30 seconds (Ctrl+C to stop)
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import close_pool  # noqa: E402
from app.mailer import send_pending  # noqa: E402


def main() -> None:
    loop = "--loop" in sys.argv
    try:
        while True:
            sent = send_pending()
            if sent or not loop:
                print(f"{sent} e-mail(s) sent")
            if not loop:
                break
            time.sleep(30)
    except KeyboardInterrupt:
        pass
    finally:
        close_pool()


if __name__ == "__main__":
    main()
