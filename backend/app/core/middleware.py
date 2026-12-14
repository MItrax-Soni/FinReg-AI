"""HTTP middleware: request ids, security headers, CSRF guard, rate limiting."""
from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque
from threading import Lock

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_settings

settings = get_settings()


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        request.state.request_id = rid
        resp = await call_next(request)
        resp.headers["X-Request-ID"] = rid
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        resp.headers["Cache-Control"] = resp.headers.get("Cache-Control", "no-store")
        if settings.cookie_secure:
            resp.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        return resp


class CSRFMiddleware(BaseHTTPMiddleware):
    """Cookie-authenticated state-changing requests must carry X-Requested-With.

    Browsers cannot add custom headers to cross-site form posts without a CORS preflight,
    which our CORS policy only allows for configured origins. Combined with SameSite=Lax
    cookies this blocks CSRF. Bearer-token and service-token clients are unaffected.
    """

    SAFE = {"GET", "HEAD", "OPTIONS"}
    # Login sets the cookie, so it is checked even without one (blocks login CSRF:
    # a cross-site form signing the victim into an attacker-controlled account).
    ALWAYS = {"/api/v1/auth/login"}

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if (request.method not in self.SAFE and path.startswith("/api/")
                and (request.cookies.get(settings.cookie_name) or path in self.ALWAYS)
                and not request.headers.get("authorization")
                and request.headers.get("x-requested-with") != "FinRegAI"):
            return JSONResponse({"detail": "CSRF check failed: missing X-Requested-With header"}, status_code=403)
        return await call_next(request)


class RateLimiter:
    """Sliding-window limiter keyed by client + bucket. In-process (single API instance);
    a multi-instance deployment should move this to Redis."""

    def __init__(self):
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = Lock()

    def allow(self, key: str, limit: int, window_s: int = 60) -> tuple[bool, int]:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                return False, int(window_s - (now - q[0])) + 1
            q.append(now)
            return True, 0


limiter = RateLimiter()

_BUCKETS = [
    ("/api/v1/auth/login", 10),
    ("/api/v1/copilot", settings.copilot_rate_limit_per_minute),
    ("/api/v1/audit-assistant", settings.copilot_rate_limit_per_minute),
]


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path.startswith("/api/") and settings.environment != "test":
            client = request.client.host if request.client else "unknown"
            limit, bucket = settings.rate_limit_per_minute, "global"
            for prefix, lim in _BUCKETS:
                if request.url.path.startswith(prefix) and request.method != "GET":
                    limit, bucket = lim, prefix
                    break
            ok, retry = limiter.allow(f"{client}:{bucket}", limit)
            if not ok:
                return JSONResponse({"detail": "Rate limit exceeded"}, status_code=429, headers={"Retry-After": str(retry)})
        return await call_next(request)
