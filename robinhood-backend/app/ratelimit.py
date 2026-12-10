"""Per-IP rate limiting (slowapi) for POST routes."""
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import get_settings

_s = get_settings()
limiter = Limiter(key_func=get_remote_address, enabled=_s.RATE_LIMIT_ENABLED)
post_limit = limiter.limit(_s.RATE_LIMIT_POST)
