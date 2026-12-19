"""Dual authentication: Bearer token (optional LAN/CLI) or Django session (Web)."""

from __future__ import annotations

import hmac
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import HttpRequest
from ninja.security import HttpBearer, SessionAuth

from brews.models import UserAccount


def is_user_email_verified(user: Any) -> bool:
    """Return False if the user has a linked UserAccount whose email is not yet verified."""
    account = UserAccount.objects.filter(user=user).first()
    if account is None:
        return True
    return bool(account.email_verified)


class ApiBearerAuth(HttpBearer):
    """Constant-time bearer token check mapped to a non-superuser local account."""

    def authenticate(self, request: HttpRequest, token: str) -> Any | None:
        del request
        expected = getattr(settings, "BREWTIPO_API_TOKEN", "")
        if expected and hmac.compare_digest(token, expected):
            user_model = get_user_model()
            user, _ = user_model.objects.get_or_create(
                username="barista",
                defaults={"is_staff": False, "is_superuser": False},
            )
            return user
        return None


class LocalSessionAuth(SessionAuth):
    """Django session cookie + CSRF authentication for the Vite web client."""

    def authenticate(self, request: HttpRequest, key: str | None) -> Any | None:
        user = super().authenticate(request, key)
        if user is None:
            return None
        if not getattr(user, "is_active", False) or not is_user_email_verified(user):
            return None
        return user


local_auth = [ApiBearerAuth(), LocalSessionAuth()]
