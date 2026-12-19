"""Django app configuration enabling SQLite WAL mode for concurrent Q2 workers."""

from __future__ import annotations

from typing import Any

from django.apps import AppConfig
from django.db.backends.signals import connection_created


def _enable_sqlite_wal(sender: Any, connection: Any, **kwargs: Any) -> None:
    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute("PRAGMA foreign_keys=ON;")


class BrewsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "brews"

    def ready(self) -> None:
        connection_created.connect(_enable_sqlite_wal, dispatch_uid="brews_enable_sqlite_wal")
