"""Find tickets past their response deadline and remind the department head, then management.

Run from the backend folder:
    python scripts/check_sla.py          check once
    python scripts/check_sla.py --loop   every 5 minutes (Ctrl+C to stop); a Docker worker in Step 8
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import close_pool  # noqa: E402
from app.mailer import send_pending  # noqa: E402
from app.tickets.service import check_overdue  # noqa: E402


def main() -> None:
    loop = "--loop" in sys.argv
    try:
        while True:
            overdue = check_overdue()
            sent = send_pending()
            if overdue or sent or not loop:
                print(f"{overdue} overdue ticket(s) escalated, {sent} e-mail(s) sent")
            if not loop:
                break
            time.sleep(300)
    except KeyboardInterrupt:
        pass
    finally:
        close_pool()


if __name__ == "__main__":
    main()
