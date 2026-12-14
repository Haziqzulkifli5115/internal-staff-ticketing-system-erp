"""Simple Redis rate limiter: at most N attempts per key per time window."""

import logging

import redis
from fastapi import HTTPException, status

from app.cache import get_redis

log = logging.getLogger(__name__)


def hit(key: str, limit: int, window_seconds: int) -> bool:
    """Count one attempt. False when the limit is already used up.

    If Redis is down this allows the request (and logs it): the per-account lockout in the database
    still stops password guessing, and logins keep working during a Redis outage.
    """
    full_key = f"rl:{key}"
    try:
        pipe = get_redis().pipeline()
        pipe.incr(full_key)
        pipe.expire(full_key, window_seconds, nx=True)
        count, _ = pipe.execute()
    except redis.RedisError as error:
        log.warning("Rate limiter unavailable (%s); allowing request", type(error).__name__)
        return True
    return count <= limit


def enforce(key: str, limit: int, window_seconds: int) -> None:
    if not hit(key, limit, window_seconds):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Wait a few minutes and try again.",
            headers={"Retry-After": str(window_seconds)},
        )
