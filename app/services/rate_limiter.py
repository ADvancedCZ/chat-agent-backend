# =============================================================================
# app/services/rate_limiter.py — In-Memory Rate Limiter
# =============================================================================
# Java analogy: A simple Bucket4j / Resilience4j RateLimiter, implemented as
# a FastAPI dependency (like a Spring Filter or HandlerInterceptor).
#
# Algorithm: Sliding window counter per client IP address.
# Each IP gets a list of request timestamps. On each request, we:
#   1. Remove timestamps older than the window (60 seconds)
#   2. Count remaining timestamps
#   3. If count >= max_requests, reject with HTTP 429
#   4. Otherwise, append the current timestamp and allow
#
# This is NOT thread-safe (Python's GIL makes it safe enough for dev use).
# For production with multiple workers, swap to Redis-based rate limiting.
#
# Key Python concepts:
#   - defaultdict(list) ≈ new HashMap<>() with computeIfAbsent(k, v -> new ArrayList<>())
#   - __call__(self, request) makes the instance callable like a function
#     ≈ Java's Function<Request, Void> or a Spring HandlerInterceptor
#   - Depends(rate_limiter) in FastAPI ≈ @Bean + FilterRegistrationBean
# =============================================================================

import logging
import time
from collections import defaultdict

from fastapi import HTTPException, Request

from app.config import RATE_LIMIT

logger = logging.getLogger(__name__)


class RateLimiter:
    """Sliding-window rate limiter keyed by client IP address.

    Java analogy: A custom HandlerInterceptor that checks request counts
    per client and returns 429 when exceeded.

    Configurable via RATE_LIMIT env var (default: 30 requests per 60s window).
    """

    def __init__(self, max_requests: int = 30, window_seconds: int = 60):
        """Constructor — like a Java class constructor.

        max_requests:   Requests allowed per window (default 30).
        window_seconds: Duration of the rate limit window in seconds (default 60).

        self._clients stores: {"1.2.3.4": [timestamp1, timestamp2, ...]}
        defaultdict(list) auto-creates an empty list when a new key is accessed —
        like map.computeIfAbsent(key, k -> new ArrayList<>()) but lazier.
        """
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._clients: dict[str, list[float]] = defaultdict(list)

    def _cleanup(self):
        """Periodically remove entries for clients with no recent activity.
        Prevents unbounded memory growth from one-time visitors.
        Triggered every ~100 requests per IP (arbitrary, low-cost heuristic).
        """
        now = time.time()
        cutoff = now - self.window_seconds * 2
        stale = [
            ip for ip, timestamps in self._clients.items()
            if not timestamps or timestamps[-1] < cutoff
        ]
        for ip in stale:
            del self._clients[ip]  # del ≈ map.remove(key)

    def __call__(self, request: Request):
        """The method called by FastAPI for every request using this dependency.

        __call__ makes the instance "callable" — like implementing a
        functional interface. FastAPI's Depends() calls this for each request.

        Parameters:
            request: The FastAPI Request object (≈ HttpServletRequest).
                     We extract client.host to identify the caller.

        Raises:
            HTTPException(429): If the rate limit is exceeded.
        """
        # Identify the client by IP address (like request.getRemoteAddr())
        ip = request.client.host if request.client else "unknown"
        now = time.time()                     # current Unix timestamp (float)
        cutoff = now - self.window_seconds    # oldest allowed timestamp

        # Get the list of timestamps for this IP (auto-created by defaultdict if new)
        timestamps = self._clients[ip]

        # Filter: keep only timestamps within the current window.
        # [t for t in timestamps if t > cutoff]
        #   ≈ timestamps.stream().filter(t -> t > cutoff).toList()
        self._clients[ip] = [t for t in timestamps if t > cutoff]

        # Check rate limit
        if len(self._clients[ip]) >= self.max_requests:
            logger.warning(
                "rate limit exceeded: ip=%s count=%d", ip, len(self._clients[ip])
            )
            # HTTPException(429) ≈ ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS)
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please try again later."
            )

        # Allow the request — record this timestamp
        self._clients[ip].append(now)

        # Periodic stale-entry cleanup (every ~100 requests from this IP)
        if len(self._clients[ip]) % 100 == 0:
            self._cleanup()


# Singleton instance, configured from env var.
# Java analogy: @Bean public RateLimiter rateLimiter() { ... }
rate_limiter = RateLimiter(max_requests=RATE_LIMIT, window_seconds=60)
