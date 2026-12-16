import time
from contextvars import ContextVar

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse

_current_user = ContextVar("current_user", default=None)
_current_request = ContextVar("current_request", default=None)


def get_current_user():
    return _current_user.get()


def get_current_request():
    return _current_request.get()


def get_client_ip(request):
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        # Traefik (Coolify) puts the real client address first in the chain.
        return forwarded.split(",")[0].strip()[:45] or None
    return (request.META.get("REMOTE_ADDR") or "")[:45] or None


def _minute():
    return int(time.time() // 60)


def check_rate_limit(request, bucket, limit=None, increment=True):
    """Fixed-window counter in the configured cache. True means over the limit."""
    if not settings.RATELIMIT_ENABLED:
        return False
    if limit is None:
        limit = settings.RATELIMIT_RULES.get(bucket, 0)
    if limit <= 0:
        return False
    user = getattr(request, "user", None)
    ident = f"u{user.pk}" if getattr(user, "is_authenticated", False) else f"ip{get_client_ip(request) or 'unknown'}"
    key = f"rl:{bucket}:{ident}:{_minute()}"
    if not increment:
        return (cache.get(key) or 0) >= limit
    cache.add(key, 0, timeout=120)
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=120)
        count = 1
    return count > limit


def rate_limited_response():
    response = HttpResponse(
        "<!doctype html><title>Too many requests</title>"
        "<h1>Too many requests</h1><p>Please wait a minute and try again.</p>",
        status=429,
        content_type="text/html; charset=utf-8",
    )
    response["Retry-After"] = "60"
    return response


class CurrentUserMiddleware:
    """Expose the acting user (and request) to signal handlers for the audit log."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user_token = _current_user.set(getattr(request, "user", None))
        request_token = _current_request.set(request)
        try:
            return self.get_response(request)
        finally:
            _current_request.reset(request_token)
            _current_user.reset(user_token)


class RateLimitMiddleware:
    """Throttle expensive or abuse-prone endpoint groups."""

    PREFIXES = (
        ("/api/", "api"),
        ("/ai-analyst/", "assistant"),
        ("/documents/", "download"),
        ("/reports/", "download"),
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        for prefix, bucket in self.PREFIXES:
            if request.path.startswith(prefix) and check_rate_limit(request, bucket):
                return rate_limited_response()
        return self.get_response(request)
