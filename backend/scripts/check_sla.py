import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import close_pool
from app.mailer import send_pending
from app.tickets.service import check_overdue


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

