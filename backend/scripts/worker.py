"""The PartsDesk background worker. Keep it running next to the API.

    python scripts/worker.py               2 threads (WORKER_THREADS in .env)
    python scripts/worker.py --threads 4   more at once: each thread handles one ticket or document
    python scripts/worker.py --once        do what is waiting now, then stop (handy for checks)

What it does:
  * runs the AI on new tickets
  * reads uploaded documents (text, chunks, embeddings)
  * sends queued e-mails
  * once a minute: moves tickets past their deadline up to the head, then management

You can run it more than once (two terminals, or two machines): they never take the same item, and the
deadline check runs in only one of them each minute. Stop it with Ctrl+C; an item it was working on is
picked up again automatically a few minutes later.
"""

import argparse
import logging
import os
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import redis  # noqa: E402

from app import jobs  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import close_pool, open_pool  # noqa: E402
from app.tickets.service import check_overdue  # noqa: E402

log = logging.getLogger("partsdesk.worker")
POLL_SECONDS = 5           # look for work at least this often, even without a wake-up
SLA_EVERY_SECONDS = 60


def blocking_redis() -> redis.Redis:
    """A separate connection for waiting: the shared one gives up after 2 seconds."""
    s = get_settings()
    return redis.Redis(host=s.redis_host, port=s.redis_port, password=s.redis_password.get_secret_value(),
                       socket_timeout=POLL_SECONDS + 5, socket_connect_timeout=2, decode_responses=True)


def work_loop(name: str, stop: threading.Event) -> None:
    r = blocking_redis()
    while not stop.is_set():
        try:
            handled = jobs.run_once(name)
            if handled:
                log.info("%s handled %s item(s)", name, handled)
        except Exception:  # noqa: BLE001 - e.g. the database restarted; try again shortly
            log.exception("%s: unexpected problem; trying again in %s s", name, POLL_SECONDS)
            stop.wait(POLL_SECONDS)
            continue
        try:
            r.brpop([jobs.WAKE_KEY], timeout=POLL_SECONDS)   # sleep until the API says there is work
        except redis.RedisError:
            stop.wait(POLL_SECONDS)


def housekeeping(name: str, stop: threading.Event) -> None:
    """Heartbeat (so /health and check_setup can see a worker) and the once-a-minute deadline check."""
    from app.cache import get_redis
    last_sla = 0.0
    while not stop.is_set():
        try:
            get_redis().set(jobs.HEARTBEAT_KEY, name, ex=60)
        except redis.RedisError:
            pass
        if time.monotonic() - last_sla >= SLA_EVERY_SECONDS:
            last_sla = time.monotonic()
            try:
                # Only one worker per minute, if several are running
                if get_redis().set("pd:sla:lock", name, nx=True, ex=SLA_EVERY_SECONDS - 5):
                    moved = check_overdue()
                    if moved:
                        log.info("Deadline check: %s ticket(s) moved up", moved)
            except redis.RedisError:
                moved = check_overdue()   # no Redis: still run it (worst case twice in a minute)
            except Exception:  # noqa: BLE001
                log.exception("Deadline check failed; trying again next minute")
        stop.wait(20)


def main() -> None:
    parser = argparse.ArgumentParser(description="PartsDesk background worker")
    parser.add_argument("--threads", type=int, default=get_settings().worker_threads)
    parser.add_argument("--once", action="store_true", help="do what is waiting now, then stop")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if jobs.inline():
        log.warning("JOBS_MODE=inline: the API does the work itself, so this worker is not needed")

    open_pool()
    base = f"{socket.gethostname()}:{os.getpid()}"
    try:
        if args.once:
            print(f"Handled {jobs.run_once(base)} item(s).")
            return
        stop = threading.Event()
        threads = [threading.Thread(target=work_loop, args=(f"{base}/{i + 1}", stop), daemon=True)
                   for i in range(max(1, min(args.threads, 8)))]
        threads.append(threading.Thread(target=housekeeping, args=(base, stop), daemon=True))
        for t in threads:
            t.start()
        log.info("Worker %s running with %s thread(s). Ctrl+C to stop.", base, len(threads) - 1)
        try:
            while not stop.is_set():
                stop.wait(1)
        except KeyboardInterrupt:
            log.info("Stopping; anything half-done is picked up again later")
            stop.set()
            for t in threads:
                t.join(timeout=5)
    finally:
        close_pool()


if __name__ == "__main__":
    main()
