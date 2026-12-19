"""Private Supabase Storage sync for BrewTIPO media assets.

When ``BREWTIPO_SUPABASE_URL`` and ``BREWTIPO_SUPABASE_SERVICE_ROLE_KEY`` are configured,
uploaded videos, bed photos, and analysis artifacts are persisted to a private Supabase
Storage bucket and lazily hydrated into ``MEDIA_ROOT`` on demand (so Render's ephemeral
filesystem restarts never lose user media).

When unconfigured (local development and tests), all operations cleanly no-op.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import quote, urlparse

from django.conf import settings

logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT_S = 60


def is_remote_storage_enabled() -> bool:
    """Return True when Supabase Storage credentials are configured."""
    url = getattr(settings, "BREWTIPO_SUPABASE_URL", "") or ""
    key = getattr(settings, "BREWTIPO_SUPABASE_SERVICE_ROLE_KEY", "") or ""
    return bool(url.strip() and key.strip())


def _supabase_config() -> tuple[str, str, str]:
    base_url = (getattr(settings, "BREWTIPO_SUPABASE_URL", "") or "").strip().rstrip("/")
    service_key = (getattr(settings, "BREWTIPO_SUPABASE_SERVICE_ROLE_KEY", "") or "").strip()
    bucket = (
        getattr(settings, "BREWTIPO_SUPABASE_STORAGE_BUCKET", "brewtipo-media") or "brewtipo-media"
    ).strip()

    parsed = urlparse(base_url)
    is_local_http = (
        getattr(settings, "DEBUG", False)
        and parsed.scheme == "http"
        and parsed.hostname in {"localhost", "127.0.0.1"}
    )
    if (parsed.scheme != "https" and not is_local_http) or not parsed.netloc:
        raise ValueError("BREWTIPO_SUPABASE_URL must be a valid https:// URL")
    if not bucket or "/" in bucket or ".." in bucket:
        raise ValueError("BREWTIPO_SUPABASE_STORAGE_BUCKET must be a single bucket name")
    return base_url, service_key, bucket


def _clean_object_path(relative_path: str) -> str:
    cleaned = relative_path.strip().lstrip("/")
    parts = cleaned.split("/")
    if (
        not cleaned
        or "\\" in cleaned
        or not parts
        or parts[0] != "brews"
        or any(part in ("", ".", "..") for part in parts)
    ):
        raise ValueError(f"Invalid storage object path: {relative_path!r}")
    return "/".join(parts)


def _auth_headers(service_key: str, *, extra: dict[str, str] | None = None) -> dict[str, str]:
    headers: dict[str, str] = {"apikey": service_key}
    # Legacy JWT service_role keys require Authorization: Bearer, while new sb_secret_ keys
    # authenticate via the apikey header without a Bearer JWT.
    if not service_key.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {service_key}"
    if extra:
        headers.update(extra)
    return headers


def upload_file(
    local_path: Path,
    relative_path: str,
    *,
    content_type: str = "application/octet-stream",
) -> None:
    """Upload a local media file to the private Supabase Storage bucket (upsert)."""
    if not is_remote_storage_enabled():
        return

    base_url, service_key, bucket = _supabase_config()
    object_path = _clean_object_path(relative_path)
    encoded_path = quote(object_path, safe="/")
    url = f"{base_url}/storage/v1/object/{quote(bucket, safe='')}/{encoded_path}"

    data = local_path.read_bytes()
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers=_auth_headers(
            service_key,
            extra={
                "Content-Type": content_type or "application/octet-stream",
                "x-upsert": "true",
            },
        ),
    )
    try:
        with urllib.request.urlopen(req, timeout=_DEFAULT_TIMEOUT_S) as resp:
            if resp.status >= 300:
                raise RuntimeError(f"Supabase Storage upload returned HTTP {resp.status}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        logger.error("Supabase Storage upload failed for %s: %s %s", object_path, exc.code, body)
        raise RuntimeError(f"Failed to persist media file to cloud storage ({exc.code}).") from exc
    except Exception as exc:
        logger.exception("Supabase Storage upload error for %s", object_path)
        raise RuntimeError("Failed to persist media file to cloud storage.") from exc


def ensure_local_file(relative_path: str, local_path: Path) -> bool:
    """Ensure ``local_path`` exists on disk, downloading from Supabase Storage if needed."""
    if local_path.exists():
        return True
    if not is_remote_storage_enabled():
        return False

    base_url, service_key, bucket = _supabase_config()
    object_path = _clean_object_path(relative_path)
    encoded_path = quote(object_path, safe="/")
    url = f"{base_url}/storage/v1/object/authenticated/{quote(bucket, safe='')}/{encoded_path}"

    req = urllib.request.Request(
        url,
        method="GET",
        headers=_auth_headers(service_key),
    )
    local_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with urllib.request.urlopen(req, timeout=_DEFAULT_TIMEOUT_S) as resp:
            fd, raw_tmp = tempfile.mkstemp(dir=str(local_path.parent), prefix=".dl_")
            tmp_path = Path(raw_tmp)
            with os.fdopen(fd, "wb") as handle:
                while True:
                    chunk = resp.read(65_536)
                    if not chunk:
                        break
                    handle.write(chunk)
        os.replace(tmp_path, local_path)
        return True
    except urllib.error.HTTPError as exc:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        if exc.code in (400, 404):
            return False
        logger.warning("Supabase Storage download failed for %s: HTTP %s", object_path, exc.code)
        return False
    except Exception:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        logger.exception("Supabase Storage download error for %s", object_path)
        return False


def delete_files(relative_paths: Sequence[str]) -> None:
    """Remove a list of brew media objects from Supabase Storage (best-effort)."""
    if not is_remote_storage_enabled() or not relative_paths:
        return

    base_url, service_key, bucket = _supabase_config()
    prefixes = [_clean_object_path(p) for p in relative_paths if p]
    if not prefixes:
        return

    url = f"{base_url}/storage/v1/object/{quote(bucket, safe='')}"
    payload = json.dumps({"prefixes": prefixes}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        method="DELETE",
        headers=_auth_headers(service_key, extra={"Content-Type": "application/json"}),
    )
    try:
        with urllib.request.urlopen(req, timeout=_DEFAULT_TIMEOUT_S):
            return
    except Exception:
        logger.warning("Supabase Storage cleanup failed for %d object(s)", len(prefixes))
