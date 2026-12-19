"""Security headers and strict CORS middleware for BrewTIPO."""

from __future__ import annotations

from urllib.parse import urlparse

from django.conf import settings
from django.http import HttpRequest, HttpResponse


def _is_allowed_origin(origin: str) -> bool:
    if not origin:
        return False

    parsed = urlparse(origin)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False

    # Never allow wildcard '*' when credentials are enabled.
    explicit = [o for o in getattr(settings, "CORS_ALLOWED_ORIGINS", []) if o != "*"]
    if origin in explicit:
        return True

    trusted = getattr(settings, "CSRF_TRUSTED_ORIGINS", [])
    if origin in trusted:
        return True

    if getattr(settings, "DEBUG", False) and parsed.hostname in {"localhost", "127.0.0.1"}:
        return True

    return False


class LocalCorsMiddleware:
    """Attach strict CORS headers, handle preflight OPTIONS, and apply security headers."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        origin = request.headers.get("Origin", "")
        allowed = _is_allowed_origin(origin)

        if request.method == "OPTIONS":
            response = HttpResponse(status=204 if allowed else 403)
        else:
            response = self.get_response(request)

        if allowed:
            response["Access-Control-Allow-Origin"] = origin
            response["Access-Control-Allow-Credentials"] = "true"
            response["Access-Control-Allow-Headers"] = (
                "Authorization, Content-Type, X-CSRFToken"
            )
            response["Access-Control-Allow-Methods"] = (
                "GET, POST, PUT, PATCH, DELETE, OPTIONS"
            )
            response["Access-Control-Max-Age"] = "600"
            response["Vary"] = "Origin"

        # Baseline defense-in-depth headers for every API response
        response.setdefault("X-Content-Type-Options", "nosniff")
        response.setdefault("X-Frame-Options", "DENY")
        response.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
        if request.path.startswith("/api/"):
            response.setdefault("Cache-Control", "no-store")

        return response
