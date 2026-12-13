"""Redis client: used later for caching, rate limiting and the background job queue."""

from functools import lru_cache

import redis

from app.config import get_settings


@lru_cache
def get_redis() -> redis.Redis:
    s = get_settings()
    return redis.Redis(
        host=s.redis_host,
        port=s.redis_port,
        password=s.redis_password.get_secret_value(),
        socket_timeout=2,
        socket_connect_timeout=2,
        decode_responses=True,
    )
