# File Path: backend/app/services/rate_limit.py
# Timestamp: 2026-12-20T18:00:00+08:00
# Version: v0.2
# M1 S4 (MS-BE-010): the key starts with t:{tenant_id}: (app.db.tenancy.redis_key); old ratelimit:* keys are no
# longer read and expire by themselves within 120 seconds (P6.10 step 3 and step 8).

from datetime import UTC, datetime

from app.core.redis_client import get_redis_client
from app.db.tenancy import redis_key


class RateLimitResult:
    def __init__(self, allowed: bool, remaining: int) -> None:
        self.allowed = allowed
        self.remaining = remaining


def check_rpm_limit(scope_key: str, rpm_limit: int) -> RateLimitResult:
    now = datetime.now(UTC)
    minute_bucket = now.strftime("%Y%m%d%H%M")
    key = redis_key("ratelimit", scope_key, minute_bucket)

    client = get_redis_client()
    pipeline = client.pipeline()
    pipeline.incr(key)
    pipeline.expire(key, 120)
    result = pipeline.execute()
    current_count = int(result[0])

    if current_count > rpm_limit:
        return RateLimitResult(allowed=False, remaining=0)
    return RateLimitResult(allowed=True, remaining=max(0, rpm_limit - current_count))
