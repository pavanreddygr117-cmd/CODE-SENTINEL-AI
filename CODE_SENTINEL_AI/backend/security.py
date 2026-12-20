"""Request rate limiting (in-memory sliding window per client IP) and response hardening headers."""
import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, per_minute: int = 60, window: float = 60.0, clock=time.monotonic):
        super().__init__(app)
        self.limit, self.window, self.clock = per_minute, window, clock
        self.hits: dict[str, deque] = defaultdict(deque)

    async def dispatch(self, request, call_next):
        if request.url.path.startswith("/api/") and self.limit > 0:
            ip = request.client.host if request.client else "unknown"
            now, q = self.clock(), self.hits[ip]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return JSONResponse({"detail": "Too many requests. Please wait a moment and try again."},
                                    status_code=429, headers={"Retry-After": str(int(self.window))})
            q.append(now)
            if len(self.hits) > 10_000:   # bound memory
                self.hits.clear()
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Content-Security-Policy",
                                    "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:")
        return response
