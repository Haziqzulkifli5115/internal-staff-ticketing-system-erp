"""Daily caps on AI use, so one person (or a bug, or an attacker with a stolen login) cannot run up the
OpenAI bill.

Two counters per day, in the company's time zone:
  * per person: AI_USER_DAILY_LIMIT tickets the AI may work on for them (more go straight to people)
  * company:    AI_DAILY_LIMIT tickets in total

Over a cap nothing breaks: the ticket simply goes to the department without the AI. If Redis is down the
AI is allowed (and it is logged), because tickets must keep flowing; the per-person ticket rate limit
still applies.
"""

import logging
from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

import redis

from app.cache import get_redis
from app.config import get_settings

log = logging.getLogger(__name__)


def _today() -> str:
    return datetime.now(ZoneInfo(get_settings().company_timezone)).strftime("%Y-%m-%d")


def take(user_id: UUID | str) -> str | None:
    """Use one AI run for this person. Returns None if allowed, otherwise the reason it is not."""
    s = get_settings()
    day = _today()
    user_key, company_key = f"ai:user:{user_id}:{day}", f"ai:company:{day}"
    try:
        pipe = get_redis().pipeline()
        pipe.incr(user_key)
        pipe.expire(user_key, 2 * 86400, nx=True)
        pipe.incr(company_key)
        pipe.expire(company_key, 2 * 86400, nx=True)
        user_count, _, company_count, _ = pipe.execute()
    except redis.RedisError as error:
        log.warning("AI budget counter unavailable (%s); allowing the AI", type(error).__name__)
        return None
    if user_count > s.ai_user_daily_limit:
        return f"you have reached today's limit of {s.ai_user_daily_limit} questions for the AI assistant"
    if company_count > s.ai_daily_limit:
        log.warning("Company-wide daily AI limit (%s) reached", s.ai_daily_limit)
        return "the AI assistant has reached the company's daily limit"
    return None


def used_today() -> int:
    try:
        return int(get_redis().get(f"ai:company:{_today()}") or 0)
    except redis.RedisError:
        return -1
