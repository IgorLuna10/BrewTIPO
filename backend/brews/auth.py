"""Authentication: per-user Bearer tokens (mobile/cross-site), dev token, and Django sessions."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.http import HttpRequest
from django.utils import timezone
from ninja.security import APIKeyQuery, HttpBearer, SessionAuth

from brews.models import AuthSessionToken, UserAccount

_MEDIA_TOKEN_SALT = "brewtipo-media-v1"
_TOKEN_TOUCH_INTERVAL = timedelta(minutes=5)


def hash_auth_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of an opaque auth token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def is_user_email_verified(user: Any) -> bool:
    """Return False if the user has a linked UserAccount whose email is not yet verified."""
    account = UserAccount.objects.filter(user=user).first()
    if account is None:
        return True
    return bool(account.email_verified)


def _session_ttl_seconds() -> int:
    return max(300, int(getattr(settings, "SESSION_COOKIE_AGE", 14 * 24 * 3600)))


def issue_auth_session_token(user: Any) -> tuple[str, AuthSessionToken]:
    """Create a fresh opaque bearer token for ``user`` and prune expired tokens."""
    now = timezone.now()
    AuthSessionToken.objects.filter(user=user, expires_at__lte=now).delete()
    raw_token = secrets.token_urlsafe(32)
    record = AuthSessionToken.objects.create(
        user=user,
        token_hash=hash_auth_token(raw_token),
        expires_at=now + timedelta(seconds=_session_ttl_seconds()),
        last_used_at=now,
    )
    return raw_token, record


def revoke_request_auth_token(request: HttpRequest) -> None:
    """Revoke the bearer AuthSessionToken attached to ``request``, if any."""
    token_id = getattr(request, "_brewtipo_auth_token_id", None)
    if isinstance(token_id, int):
        AuthSessionToken.objects.filter(id=token_id).delete()


def revoke_all_user_auth_tokens(user: Any) -> None:
    """Revoke every active bearer AuthSessionToken belonging to ``user``."""
    AuthSessionToken.objects.filter(user=user).delete()


def issue_media_token(user: Any, *, token_id: int | None = None) -> str:
    """Sign a read-only media token so <video>/<img> work without 3rd-party cookies."""
    signer = TimestampSigner(salt=_MEDIA_TOKEN_SALT)
    scope = str(token_id) if token_id is not None else "session"
    return signer.sign(f"{user.pk}:{scope}")


def _authenticate_user_token(request: HttpRequest, raw_token: str) -> Any | None:
    if not raw_token or len(raw_token) > 256:
        return None
    now = timezone.now()
    record = (
        AuthSessionToken.objects.select_related("user")
        .filter(token_hash=hash_auth_token(raw_token), expires_at__gt=now)
        .first()
    )
    if record is None:
        return None
    user = record.user
    if not getattr(user, "is_active", False) or not is_user_email_verified(user):
        return None
    if record.last_used_at is None or (now - record.last_used_at) > _TOKEN_TOUCH_INTERVAL:
        record.last_used_at = now
        record.save(update_fields=["last_used_at"])
    request._brewtipo_auth_token_id = record.id  # type: ignore[attr-defined]
    return user


def _authenticate_dev_bearer(raw_token: str) -> Any | None:
    expected = getattr(settings, "BREWTIPO_API_TOKEN", "")
    if expected and hmac.compare_digest(raw_token, expected):
        user_model = get_user_model()
        user, _ = user_model.objects.get_or_create(
            username="barista",
            defaults={"is_staff": False, "is_superuser": False},
        )
        return user
    return None


def authenticate_bearer_header(request: HttpRequest) -> Any | None:
    """Authenticate an ``Authorization: Bearer <token>`` header for endpoints with ``auth=None``."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header:
        return None
    parts = auth_header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    raw_token = parts[1].strip()
    if not raw_token:
        return None
    user = _authenticate_user_token(request, raw_token)
    if user is not None:
        return user
    return _authenticate_dev_bearer(raw_token)


class UserTokenAuth(HttpBearer):
    """Per-user opaque bearer session token (works on mobile Safari with ITP enabled)."""

    def authenticate(self, request: HttpRequest, token: str) -> Any | None:
        return _authenticate_user_token(request, token)


class ApiBearerAuth(HttpBearer):
    """Constant-time bearer token check mapped to a non-superuser local account."""

    def authenticate(self, request: HttpRequest, token: str) -> Any | None:
        del request
        return _authenticate_dev_bearer(token)


class LocalSessionAuth(SessionAuth):
    """Django session cookie + CSRF authentication for same-origin web clients."""

    def authenticate(self, request: HttpRequest, key: str | None) -> Any | None:
        user = super().authenticate(request, key)
        if user is None:
            return None
        if not getattr(user, "is_active", False) or not is_user_email_verified(user):
            return None
        return user


class MediaQueryTokenAuth(APIKeyQuery):
    """Read-only signed query token (?mt=...) for <video>/<img> media & frame endpoints."""

    param_name = "mt"

    def authenticate(self, request: HttpRequest, key: str | None) -> Any | None:
        del request
        if not key:
            return None
        signer = TimestampSigner(salt=_MEDIA_TOKEN_SALT)
        try:
            payload = signer.unsign(key, max_age=_session_ttl_seconds())
        except (BadSignature, SignatureExpired):
            return None
        if ":" not in payload:
            return None
        user_id_str, scope = payload.split(":", 1)
        try:
            user_id = int(user_id_str)
        except ValueError:
            return None

        if scope != "session":
            try:
                token_id = int(scope)
            except ValueError:
                return None
            if not AuthSessionToken.objects.filter(
                id=token_id,
                user_id=user_id,
                expires_at__gt=timezone.now(),
            ).exists():
                return None

        user_model = get_user_model()
        user = user_model.objects.filter(pk=user_id, is_active=True).first()
        if user is None or not is_user_email_verified(user):
            return None
        return user


local_auth = [UserTokenAuth(), ApiBearerAuth(), LocalSessionAuth()]
local_media_auth = [UserTokenAuth(), ApiBearerAuth(), LocalSessionAuth(), MediaQueryTokenAuth()]
