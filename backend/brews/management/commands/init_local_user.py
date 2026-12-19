"""Bootstrap single-user local admin/barista account for Django session auth."""

from __future__ import annotations

import os
from typing import Any

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from brews.models import UserAccount


class Command(BaseCommand):
    help = "Create or update the single-user local barista account for Web session sign-in."

    def handle(self, *args: Any, **options: Any) -> None:
        del args, options
        username = os.environ.get("BREWTIPO_LOCAL_USERNAME", "barista")
        email = os.environ.get("BREWTIPO_LOCAL_EMAIL", "barista@localhost.local").strip().lower()
        password = os.environ.get("BREWTIPO_LOCAL_PASSWORD", "BrewTipoLocal!2026")
        user_model = get_user_model()
        user, created = user_model.objects.get_or_create(
            username=username,
            defaults={"email": email, "is_staff": True, "is_superuser": True},
        )
        user.email = email
        user.set_password(password)
        user.save()
        UserAccount.objects.update_or_create(
            user=user,
            defaults={
                "normalized_email": email,
                "email_verified": True,
                "email_verified_at": timezone.now(),
            },
        )
        action = "Created" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{action} local user {username!r} ({email})"))
