"""Security, email-verification, and multi-user isolation tests for BrewTIPO v2.2."""

from __future__ import annotations

import io
import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import Client
from django.utils import timezone
from PIL import Image

from brews.email_backends import BREVO_API_URL, BrevoApiEmailBackend
from brews.models import AnalysisJob, Brew, MediaAsset, UserAccount
from brews.services import brew_service, storage_service
from schema.api import AnalyzeRequest
from vision_engine.brew_note import _rewrite_with_llm
from vision_engine.method import BrewMethodFacts

_TOKEN_RE = re.compile(r"/verify-email\?token=([^\s\"'<]+)")


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=(120, 80, 40)).save(buf, format="PNG")
    return buf.getvalue()


def _extract_verification_token() -> str:
    assert mail.outbox, "Expected a verification email in mail.outbox"
    body = mail.outbox[-1].body
    match = _TOKEN_RE.search(body)
    assert match is not None, f"Verification link missing from email body: {body}"
    return unquote(match.group(1))


def _register_and_verify(
    client: Client,
    *,
    email: str,
    password: str,
    username: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"email": email, "password": password}
    if username is not None:
        payload["username"] = username
    reg = client.post(
        "/api/auth/register",
        data=json.dumps(payload),
        content_type="application/json",
    )
    assert reg.status_code == 201, reg.content
    reg_body = reg.json()
    assert reg_body["authenticated"] is False
    assert reg_body["verification_required"] is True

    token = _extract_verification_token()
    verify = client.post(
        "/api/auth/verify-email",
        data=json.dumps({"token": token}),
        content_type="application/json",
    )
    assert verify.status_code == 200, verify.content
    verify_body = verify.json()
    assert verify_body["authenticated"] is True
    assert verify_body["email_verified"] is True
    return verify_body


@pytest.mark.django_db
def test_multi_user_isolation_brews_gear_and_media(tmp_path: Path, settings: Any) -> None:
    cache.clear()
    mail.outbox.clear()
    settings.MEDIA_ROOT = tmp_path / "media"

    client_a = Client()
    _register_and_verify(
        client_a,
        email="alice@brewtipo.test",
        username="alice_brew",
        password="StrongCoffeePassword99!",
    )

    create_resp = client_a.post(
        "/api/brews",
        data=json.dumps({"label": "Alice Secret V60", "setup": {}}),
        content_type="application/json",
    )
    assert create_resp.status_code == 201
    brew_id = create_resp.json()["brew_id"]

    upload = SimpleUploadedFile("bed.png", _png_bytes(), content_type="image/png")
    media_resp = client_a.post(
        f"/api/brews/{brew_id}/media",
        data={"kind": "bed_photo", "file": upload},
    )
    assert media_resp.status_code == 200
    media_url = media_resp.json()["url"]
    assert media_url == f"/api/brews/{brew_id}/media/bed_photo"

    # Save Alice's gear
    gear_a = client_a.put(
        "/api/gear",
        data=json.dumps({"drippers": ["Origami M"], "items": []}),
        content_type="application/json",
    )
    assert gear_a.status_code == 200

    # User B registers, verifies, and must not see Alice's brews, gear, or media
    client_b = Client()
    _register_and_verify(
        client_b,
        email="bob@brewtipo.test",
        username="bob_brew",
        password="AnotherStrongPassword88!",
    )

    assert client_b.get("/api/brews").json() == []
    assert client_b.get(f"/api/brews/{brew_id}").status_code == 404
    assert client_b.delete(f"/api/brews/{brew_id}").status_code == 404
    assert client_b.get(media_url).status_code == 404
    assert client_b.get("/api/gear").json()["drippers"] == []

    # Unauthenticated request to media must fail with 401
    anon = Client()
    assert anon.get(media_url).status_code == 401

    # Alice can fetch full and ranged media
    ok_media = client_a.get(media_url)
    assert ok_media.status_code == 200
    assert ok_media["Accept-Ranges"] == "bytes"

    ranged = client_a.get(media_url, HTTP_RANGE="bytes=0-15")
    assert ranged.status_code == 206
    assert ranged["Content-Range"].startswith("bytes 0-15/")

    # Deleting Alice's brew removes media directory from disk
    media_dir = brew_service.brew_media_dir(brew_id)
    assert media_dir.exists()
    del_resp = client_a.delete(f"/api/brews/{brew_id}")
    assert del_resp.status_code == 204
    assert not media_dir.exists()


@pytest.mark.django_db
def test_registration_requires_valid_email_strong_password_and_respects_disable_flag(
    settings: Any,
) -> None:
    cache.clear()
    mail.outbox.clear()
    client = Client()

    # Invalid emails rejected
    for bad_email in ("", "not-an-email", "missing@domain", "@example.com"):
        resp = client.post(
            "/api/auth/register",
            data=json.dumps({"email": bad_email, "password": "ValidPassword123!"}),
            content_type="application/json",
        )
        assert resp.status_code == 400

    # Weak passwords rejected (too short, missing upper, lower, digit, special, or too long)
    weak_passwords = [
        "1234",
        "Short1!a",  # < 12 chars
        "alllowercase123!",  # no uppercase
        "ALLUPPERCASE123!",  # no lowercase
        "NoDigitsHereAtAll!",  # no digit
        "NoSpecialChars1234",  # no special char
        "A1!a" * 35,  # > 128 chars
    ]
    for idx, pw in enumerate(weak_passwords):
        cache.clear()
        resp = client.post(
            "/api/auth/register",
            data=json.dumps({"email": f"carol{idx}@brewtipo.test", "password": pw}),
            content_type="application/json",
        )
        assert resp.status_code == 400, f"Expected 400 for password {pw!r}, got {resp.status_code}"

    settings.BREWTIPO_ALLOW_REGISTRATION = False
    disabled = client.post(
        "/api/auth/register",
        data=json.dumps({"email": "carol@brewtipo.test", "password": "ValidPassword123!"}),
        content_type="application/json",
    )
    assert disabled.status_code == 403


@pytest.mark.django_db
def test_one_account_per_email_enforced_case_insensitively_and_in_db() -> None:
    cache.clear()
    mail.outbox.clear()
    client = Client()

    first = client.post(
        "/api/auth/register",
        data=json.dumps(
            {
                "email": "Igor.Luna@BrewTIPO.Test",
                "password": "UniqueAccountPass123!",
            }
        ),
        content_type="application/json",
    )
    assert first.status_code == 201
    assert first.json()["email"] == "igor.luna@brewtipo.test"

    # Case-variant duplicate rejected with 409
    for dup_email in ("igor.luna@brewtipo.test", "IGOR.LUNA@BREWTIPO.TEST"):
        dup = client.post(
            "/api/auth/register",
            data=json.dumps(
                {
                    "email": dup_email,
                    "password": "AnotherStrongPass456!",
                }
            ),
            content_type="application/json",
        )
        assert dup.status_code == 409

    # Database-level unique constraint also prevents duplicates even outside API
    other_user = get_user_model().objects.create_user(
        username="db_dup_check",
        password="AnotherStrongPass456!",
    )
    with pytest.raises(IntegrityError):
        UserAccount.objects.create(
            user=other_user,
            normalized_email="igor.luna@brewtipo.test",
        )


@pytest.mark.django_db
def test_email_verification_blocks_unverified_login_and_prevents_replay(
    settings: Any,
) -> None:
    cache.clear()
    mail.outbox.clear()
    settings.BREWTIPO_FRONTEND_URL = "https://brewtipo.netlify.app"

    client = Client()
    reg = client.post(
        "/api/auth/register",
        data=json.dumps(
            {
                "email": "verify.me@brewtipo.test",
                "password": "StrongVerifyPass99!",
            }
        ),
        content_type="application/json",
    )
    assert reg.status_code == 201
    assert reg.json()["authenticated"] is False
    assert reg.json()["verification_required"] is True

    # Cannot access protected endpoints before verifying
    assert client.get("/api/brews").status_code == 401

    # Cannot sign in before verifying
    blocked_login = client.post(
        "/api/auth/login",
        data=json.dumps(
            {
                "email": "verify.me@brewtipo.test",
                "password": "StrongVerifyPass99!",
            }
        ),
        content_type="application/json",
    )
    assert blocked_login.status_code == 403

    # Email contains Netlify verification link and raw token is not stored in DB
    assert len(mail.outbox) == 1
    assert "https://brewtipo.netlify.app/verify-email?token=" in mail.outbox[0].body
    raw_token = _extract_verification_token()
    account = UserAccount.objects.get(normalized_email="verify.me@brewtipo.test")
    assert account.verification_token_hash != raw_token
    assert len(account.verification_token_hash) == 64

    # Verify with valid token succeeds and authenticates
    ok = client.post(
        "/api/auth/verify-email",
        data=json.dumps({"token": raw_token}),
        content_type="application/json",
    )
    assert ok.status_code == 200
    assert ok.json()["authenticated"] is True
    assert ok.json()["email_verified"] is True
    assert client.get("/api/brews").status_code == 200

    # Single-use token cannot be replayed
    replay = Client().post(
        "/api/auth/verify-email",
        data=json.dumps({"token": raw_token}),
        content_type="application/json",
    )
    assert replay.status_code == 400

    # Verified account can now sign in with email + password
    fresh = Client()
    signed_in = fresh.post(
        "/api/auth/login",
        data=json.dumps(
            {
                "email": "VERIFY.ME@BREWTIPO.TEST",
                "password": "StrongVerifyPass99!",
            }
        ),
        content_type="application/json",
    )
    assert signed_in.status_code == 200
    assert signed_in.json()["authenticated"] is True
    assert signed_in.json()["email"] == "verify.me@brewtipo.test"


@pytest.mark.django_db
def test_expired_token_rejected_and_resend_rotates_token(settings: Any) -> None:
    cache.clear()
    mail.outbox.clear()
    settings.BREWTIPO_VERIFICATION_RESEND_COOLDOWN_S = 0

    client = Client()
    reg = client.post(
        "/api/auth/register",
        data=json.dumps(
            {
                "email": "expired@brewtipo.test",
                "password": "StrongExpiredPass99!",
            }
        ),
        content_type="application/json",
    )
    assert reg.status_code == 201
    old_token = _extract_verification_token()

    # Force expiration
    account = UserAccount.objects.get(normalized_email="expired@brewtipo.test")
    account.verification_expires_at = timezone.now() - timedelta(minutes=1)
    account.save(update_fields=["verification_expires_at"])

    expired_resp = client.post(
        "/api/auth/verify-email",
        data=json.dumps({"token": old_token}),
        content_type="application/json",
    )
    assert expired_resp.status_code == 400

    # Resend generates a fresh token and invalidates the old one
    resend = client.post(
        "/api/auth/resend-verification",
        data=json.dumps({"email": "expired@brewtipo.test"}),
        content_type="application/json",
    )
    assert resend.status_code == 200
    assert len(mail.outbox) == 2
    new_token = _extract_verification_token()
    assert new_token != old_token

    assert (
        client.post(
            "/api/auth/verify-email",
            data=json.dumps({"token": old_token}),
            content_type="application/json",
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/auth/verify-email",
            data=json.dumps({"token": new_token}),
            content_type="application/json",
        ).status_code
        == 200
    )

    # Unknown email returns generic 200 without sending email (prevents enumeration)
    count_before = len(mail.outbox)
    unknown_resend = client.post(
        "/api/auth/resend-verification",
        data=json.dumps({"email": "nobody@brewtipo.test"}),
        content_type="application/json",
    )
    assert unknown_resend.status_code == 200
    assert len(mail.outbox) == count_before


@pytest.mark.django_db
def test_registration_rolls_back_when_email_send_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    cache.clear()
    mail.outbox.clear()

    def _boom(*args: Any, **kwargs: Any) -> None:
        del args, kwargs
        raise OSError("SMTP unreachable")

    monkeypatch.setattr("django.core.mail.EmailMultiAlternatives.send", _boom)

    client = Client()
    resp = client.post(
        "/api/auth/register",
        data=json.dumps(
            {
                "email": "rollback@brewtipo.test",
                "password": "StrongRollbackPass99!",
            }
        ),
        content_type="application/json",
    )
    assert resp.status_code == 503
    assert not UserAccount.objects.filter(normalized_email="rollback@brewtipo.test").exists()
    assert not get_user_model().objects.filter(email__iexact="rollback@brewtipo.test").exists()


@pytest.mark.django_db
def test_bearer_token_login_does_not_grant_superuser() -> None:
    cache.clear()
    client = Client()
    resp = client.post(
        "/api/auth/login",
        data=json.dumps({"token": "brewtipo-local-dev-token"}),
        content_type="application/json",
    )
    assert resp.status_code == 200
    user = get_user_model().objects.get(username="barista")
    assert not user.is_superuser
    assert not user.is_staff


@pytest.mark.django_db
def test_invalid_bed_photo_upload_rejected(tmp_path: Path, settings: Any) -> None:
    cache.clear()
    mail.outbox.clear()
    settings.MEDIA_ROOT = tmp_path / "media"
    client = Client()
    _register_and_verify(
        client,
        email="dave@brewtipo.test",
        username="dave_brew",
        password="StrongPassword777!",
    )
    brew_id = client.post(
        "/api/brews",
        data=json.dumps({"label": "Invalid Photo Test", "setup": {}}),
        content_type="application/json",
    ).json()["brew_id"]

    bad_file = SimpleUploadedFile("fake.jpg", b"not-an-image-at-all", content_type="image/jpeg")
    resp = client.post(
        f"/api/brews/{brew_id}/media",
        data={"kind": "bed_photo", "file": bad_file},
    )
    assert resp.status_code == 400
    assert not (brew_service.brew_media_dir(brew_id) / "bed_photo.jpg").exists()


@pytest.mark.django_db
def test_bean_comparison_respects_1_to_5_scale() -> None:
    cache.clear()
    user = get_user_model().objects.create_user(
        username="eve_brew",
        email="eve@brewtipo.test",
        password="StrongPassword555!",
    )
    setup_json = {"bean": {"origin": "Ethiopia Guji"}}

    b1 = Brew.objects.create(
        owner=user,
        label="Guji #1",
        created_at="2026-12-17T08:00:00Z",
        setup=setup_json,
        sensory={"ratings": {"scale": "1-5 quick", "overall": 4}},
    )
    b2 = Brew.objects.create(
        owner=user,
        label="Guji #2",
        created_at="2026-12-18T08:00:00Z",
        setup=setup_json,
        sensory={"ratings": {"scale": "1-5 quick", "overall": 5}},
    )
    del b1
    comp = brew_service.compute_bean_comparison(b2)
    assert comp is not None
    assert comp.overall_score_delta == 1
    assert any("4/5 → 5/5 (+1)" in line for line in comp.changes)


@pytest.mark.django_db
def test_reserved_usernames_cannot_be_registered() -> None:
    cache.clear()
    mail.outbox.clear()
    client = Client()
    for idx, reserved in enumerate(("barista", "Barista", "admin", "root")):
        resp = client.post(
            "/api/auth/register",
            data=json.dumps(
                {
                    "email": f"reserved{idx}@brewtipo.test",
                    "username": reserved,
                    "password": "VeryStrongPassword99!",
                }
            ),
            content_type="application/json",
        )
        assert resp.status_code == 409


@pytest.mark.django_db
def test_change_password_flow() -> None:
    cache.clear()
    mail.outbox.clear()
    client = Client()
    _register_and_verify(
        client,
        email="frank@brewtipo.test",
        username="frank_brew",
        password="InitialPassword123!",
    )

    wrong = client.post(
        "/api/auth/change-password",
        data=json.dumps(
            {
                "current_password": "WrongPassword999!",
                "new_password": "NewStrongPassword456!",
            }
        ),
        content_type="application/json",
    )
    assert wrong.status_code == 400

    weak = client.post(
        "/api/auth/change-password",
        data=json.dumps(
            {
                "current_password": "InitialPassword123!",
                "new_password": "weakpassword",
            }
        ),
        content_type="application/json",
    )
    assert weak.status_code == 400

    ok = client.post(
        "/api/auth/change-password",
        data=json.dumps(
            {
                "current_password": "InitialPassword123!",
                "new_password": "NewStrongPassword456!",
            }
        ),
        content_type="application/json",
    )
    assert ok.status_code == 200

    # Session remains valid after password rotation, and old password no longer works
    assert client.get("/api/brews").status_code == 200
    other = Client()
    assert (
        other.post(
            "/api/auth/login",
            data=json.dumps({"email": "frank@brewtipo.test", "password": "InitialPassword123!"}),
            content_type="application/json",
        ).status_code
        == 401
    )
    assert (
        other.post(
            "/api/auth/login",
            data=json.dumps({"email": "frank@brewtipo.test", "password": "NewStrongPassword456!"}),
            content_type="application/json",
        ).status_code
        == 200
    )


@pytest.mark.django_db
def test_cors_blocks_untrusted_origins_and_sets_security_headers(settings: Any) -> None:
    settings.DEBUG = False
    settings.CORS_ALLOWED_ORIGINS = ["*", "https://brewtipo.netlify.app"]
    settings.CSRF_TRUSTED_ORIGINS = ["https://brewtipo.netlify.app"]

    client = Client()
    evil = client.options("/api/health", HTTP_ORIGIN="https://evil.example.com")
    assert evil.status_code == 403
    assert "Access-Control-Allow-Origin" not in evil

    good = client.get("/api/health", HTTP_ORIGIN="https://brewtipo.netlify.app")
    assert good.status_code == 200
    assert good["Access-Control-Allow-Origin"] == "https://brewtipo.netlify.app"
    assert good["X-Content-Type-Options"] == "nosniff"
    assert good["X-Frame-Options"] == "DENY"
    assert good["Cache-Control"] == "no-store"


def test_llm_rewrite_rejects_non_http_schemes() -> None:
    res = _rewrite_with_llm(
        facts=BrewMethodFacts(),
        detected_equipment=[],
        sensory=None,
        endpoint="file:///etc/passwd",
        model_id="qwen2.5:3b",
    )
    assert res is None


@pytest.mark.django_db
def test_duplicate_active_analysis_job_is_deduplicated() -> None:
    user = get_user_model().objects.create_user(
        username="grace_brew",
        email="grace@brewtipo.test",
        password="StrongPassword111!",
    )
    brew = Brew.objects.create(
        owner=user,
        label="Dup Job Test",
        created_at="2026-12-18T09:00:00Z",
        setup={},
    )
    MediaAsset.objects.create(
        brew=brew,
        kind="raw_video",
        relative_path=f"brews/{brew.id}/raw_video.mp4",
        content_type="video/mp4",
        size_bytes=1234,
    )
    first = brew_service.queue_analysis_job(brew, AnalyzeRequest(tracker="mock"))
    second = brew_service.queue_analysis_job(brew, AnalyzeRequest(tracker="mock"))
    assert first.job_id == second.job_id
    assert AnalysisJob.objects.filter(brew=brew).count() == 1


@pytest.mark.django_db
def test_malformed_range_header_returns_416_not_500(tmp_path: Path, settings: Any) -> None:
    cache.clear()
    mail.outbox.clear()
    settings.MEDIA_ROOT = tmp_path / "media"
    client = Client()
    _register_and_verify(
        client,
        email="hank@brewtipo.test",
        username="hank_brew",
        password="StrongPassword321!",
    )
    brew_id = client.post(
        "/api/brews",
        data=json.dumps({"label": "Range Test", "setup": {}}),
        content_type="application/json",
    ).json()["brew_id"]
    upload = SimpleUploadedFile("bed.png", _png_bytes(), content_type="image/png")
    media_url = client.post(
        f"/api/brews/{brew_id}/media",
        data={"kind": "bed_photo", "file": upload},
    ).json()["url"]

    assert client.get(media_url, HTTP_RANGE="bytes=999999-1000000").status_code == 416
    assert client.get(media_url, HTTP_RANGE="bytes=not-a-number").status_code == 416
    assert client.get(media_url, HTTP_RANGE="bytes=-").status_code == 416


@pytest.mark.django_db
def test_spoofed_forwarded_for_cannot_bypass_login_rate_limit(settings: Any) -> None:
    cache.clear()
    settings.BREWTIPO_TRUST_PROXY_HEADERS = False
    client = Client()
    statuses: list[int] = []
    for idx in range(13):
        resp = client.post(
            "/api/auth/login",
            data=json.dumps({"email": "target@brewtipo.test", "password": "wrong"}),
            content_type="application/json",
            HTTP_X_FORWARDED_FOR=f"203.0.113.{idx + 1}",
        )
        statuses.append(resp.status_code)
    assert statuses[-1] == 429


def test_supabase_storage_rejects_bad_paths_and_non_https(tmp_path: Path, settings: Any) -> None:
    settings.DEBUG = False
    settings.BREWTIPO_SUPABASE_URL = "http://insecure.supabase.co"
    settings.BREWTIPO_SUPABASE_SERVICE_ROLE_KEY = "service-role-secret"
    settings.BREWTIPO_SUPABASE_STORAGE_BUCKET = "brewtipo-media"

    sample = tmp_path / "bed_photo.png"
    sample.write_bytes(_png_bytes())

    with pytest.raises(ValueError, match="https://"):
        storage_service.upload_file(sample, "brews/01TEST/bed_photo.png", content_type="image/png")

    settings.BREWTIPO_SUPABASE_URL = "https://demo.supabase.co"
    for bad_path in ("../etc/passwd", "brews/../secret.txt", "other/file.jpg"):
        with pytest.raises(ValueError, match="Invalid storage object path"):
            storage_service.upload_file(sample, bad_path, content_type="image/png")


def test_supabase_storage_upload_rehydrate_and_delete(
    tmp_path: Path, settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.BREWTIPO_SUPABASE_URL = "https://demo.supabase.co"
    settings.BREWTIPO_SUPABASE_SERVICE_ROLE_KEY = "service-role-secret"
    settings.BREWTIPO_SUPABASE_STORAGE_BUCKET = "brewtipo-media"

    remote_store: dict[str, bytes] = {}

    class _FakeResp:
        def __init__(self, body: bytes = b"", status: int = 200) -> None:
            self._buf = io.BytesIO(body)
            self.status = status

        def read(self, size: int = -1) -> bytes:
            return self._buf.read(size)

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *args: Any) -> None:
            del args

    def _fake_urlopen(req: Any, timeout: int = 60) -> _FakeResp:
        del timeout
        assert req.get_header("Apikey") == "service-role-secret"
        method = req.get_method()
        url = req.full_url
        if method == "POST":
            key = url.split("/storage/v1/object/brewtipo-media/", 1)[1]
            remote_store[key] = bytes(req.data or b"")
            return _FakeResp(b'{"Key":"ok"}', status=200)
        if method == "GET":
            key = url.split("/storage/v1/object/authenticated/brewtipo-media/", 1)[1]
            return _FakeResp(remote_store[key], status=200)
        if method == "DELETE":
            payload = json.loads((req.data or b"{}").decode("utf-8"))
            for prefix in payload.get("prefixes", []):
                remote_store.pop(prefix, None)
            return _FakeResp(b"[]", status=200)
        raise AssertionError(f"Unexpected method {method}")

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)

    local_file = tmp_path / "brews" / "01TEST" / "bed_photo.png"
    local_file.parent.mkdir(parents=True)
    png = _png_bytes()
    local_file.write_bytes(png)

    rel = "brews/01TEST/bed_photo.png"
    storage_service.upload_file(local_file, rel, content_type="image/png")
    assert remote_store[rel] == png

    # Simulate Render ephemeral disk reset
    local_file.unlink()
    assert not local_file.exists()

    assert storage_service.ensure_local_file(rel, local_file) is True
    assert local_file.read_bytes() == png

    storage_service.delete_files([rel])
    assert rel not in remote_store


def test_brevo_api_email_backend_sends_html_and_text(
    settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from django.core.mail import EmailMultiAlternatives

    settings.BREWTIPO_BREVO_API_KEY = "xkeysib-test-key"
    settings.DEFAULT_FROM_EMAIL = "BrewTIPO <verified@brewtipo.test>"

    captured: dict[str, Any] = {}

    class _FakeResp:
        status = 201

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *args: Any) -> None:
            del args

    def _fake_urlopen(req: Any, timeout: int = 10) -> _FakeResp:
        del timeout
        captured["url"] = req.full_url
        captured["api_key"] = req.get_header("Api-key")
        captured["payload"] = json.loads((req.data or b"{}").decode("utf-8"))
        return _FakeResp()

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)

    msg = EmailMultiAlternatives(
        subject="Verify your BrewTIPO email address",
        body="Plain text link",
        from_email="BrewTIPO <verified@brewtipo.test>",
        to=["user@brewtipo.test"],
    )
    msg.attach_alternative("<p>HTML link</p>", "text/html")

    backend = BrevoApiEmailBackend()
    assert backend.send_messages([msg]) == 1
    assert captured["url"] == BREVO_API_URL
    assert captured["api_key"] == "xkeysib-test-key"
    assert captured["payload"]["sender"] == {"name": "BrewTIPO", "email": "verified@brewtipo.test"}
    assert captured["payload"]["to"] == [{"email": "user@brewtipo.test"}]
    assert captured["payload"]["textContent"] == "Plain text link"
    assert captured["payload"]["htmlContent"] == "<p>HTML link</p>"


@pytest.mark.django_db
def test_cookieless_mobile_bearer_token_auth_media_token_and_revocation(
    tmp_path: Path, settings: Any
) -> None:
    """Simulate iOS Safari ITP blocking all 3rd-party cookies across Netlify <-> Render."""
    cache.clear()
    mail.outbox.clear()
    settings.MEDIA_ROOT = tmp_path / "media"

    # Register & verify Alice
    reg_client = Client()
    _register_and_verify(
        reg_client,
        email="mobile.alice@brewtipo.test",
        username="mobile_alice",
        password="MobileStrongPassword123!",
    )

    # Fresh client simulates mobile login where response Set-Cookie headers are dropped by ITP
    login_resp = Client().post(
        "/api/auth/login",
        data=json.dumps(
            {"email": "mobile.alice@brewtipo.test", "password": "MobileStrongPassword123!"}
        ),
        content_type="application/json",
    )
    assert login_resp.status_code == 200
    body = login_resp.json()
    assert body["authenticated"] is True
    auth_token = body["auth_token"]
    media_token = body["media_token"]
    assert auth_token and len(auth_token) >= 32
    assert media_token

    auth_hdr = {"HTTP_AUTHORIZATION": f"Bearer {auth_token}"}

    # Every subsequent request uses a fresh cookie-less Client() with only Bearer header
    sess = Client().get("/api/auth/session", **auth_hdr)
    assert sess.status_code == 200
    assert sess.json()["authenticated"] is True
    assert sess.json()["username"] == "mobile_alice"
    assert sess.json()["media_token"]

    # Create a draft brew without cookies
    created = Client().post(
        "/api/brews",
        data=json.dumps({"label": "Mobile Draft V60", "setup": {}}),
        content_type="application/json",
        **auth_hdr,
    )
    assert created.status_code == 201
    brew_id = created.json()["brew_id"]

    # Draft appears in list with has_video=False
    listed = Client().get("/api/brews", **auth_hdr)
    assert listed.status_code == 200
    items = listed.json()
    assert len(items) == 1
    assert items[0]["brew_id"] == brew_id
    assert items[0]["has_video"] is False

    # Upload media to the draft later without cookies
    upload = SimpleUploadedFile("bed.png", _png_bytes(), content_type="image/png")
    media_resp = Client().post(
        f"/api/brews/{brew_id}/media",
        data={"kind": "bed_photo", "file": upload},
        **auth_hdr,
    )
    assert media_resp.status_code == 200
    media_url = media_resp.json()["url"]

    # Media loads via ?mt=<media_token> with ZERO cookies and ZERO Authorization header
    assert Client().get(media_url).status_code == 401
    assert Client().get(f"{media_url}?mt={media_token}").status_code == 200

    # Another user's media_token cannot read Alice's media
    bob_session = _register_and_verify(
        Client(),
        email="mobile.bob@brewtipo.test",
        username="mobile_bob",
        password="BobStrongPassword456!",
    )
    bob_mt = bob_session["media_token"]
    assert bob_mt
    assert Client().get(f"{media_url}?mt={bob_mt}").status_code == 404

    # Changing password rotates auth_token and revokes the old auth_token + media_token
    pw_resp = Client().post(
        "/api/auth/change-password",
        data=json.dumps(
            {
                "current_password": "MobileStrongPassword123!",
                "new_password": "RotatedMobilePassword789!",
            }
        ),
        content_type="application/json",
        **auth_hdr,
    )
    assert pw_resp.status_code == 200
    new_auth_token = pw_resp.json()["auth_token"]
    new_media_token = pw_resp.json()["media_token"]
    assert new_auth_token and new_auth_token != auth_token

    # Old tokens immediately fail
    assert Client().get("/api/brews", **auth_hdr).status_code == 401
    assert Client().get(f"{media_url}?mt={media_token}").status_code == 401

    # New tokens work
    new_auth_hdr = {"HTTP_AUTHORIZATION": f"Bearer {new_auth_token}"}
    assert Client().get("/api/brews", **new_auth_hdr).status_code == 200
    assert Client().get(f"{media_url}?mt={new_media_token}").status_code == 200

    # Logout without cookies revokes BOTH new_auth_token and new_media_token
    out = Client().post("/api/auth/logout", **new_auth_hdr)
    assert out.status_code == 200
    assert out.json()["authenticated"] is False
    assert Client().get("/api/brews", **new_auth_hdr).status_code == 401
    assert Client().get(f"{media_url}?mt={new_media_token}").status_code == 401


@pytest.mark.django_db
def test_stale_running_job_is_auto_reaped_and_can_be_retried(tmp_path: Path, settings: Any) -> None:
    """An orphaned 29% running job (e.g. after worker OOM) must auto-fail so Retry works."""
    cache.clear()
    mail.outbox.clear()
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.BREWTIPO_ANALYSIS_STALE_TIMEOUT_S = 60

    client = Client()
    _register_and_verify(
        client,
        email="retry.user@brewtipo.test",
        username="retry_user",
        password="RetryStrongPassword123!",
    )
    brew_id = client.post(
        "/api/brews",
        data=json.dumps({"label": "Stuck Brew", "setup": {}}),
        content_type="application/json",
    ).json()["brew_id"]

    brew = Brew.objects.get(id=brew_id)
    MediaAsset.objects.create(
        brew=brew,
        kind="raw_video",
        relative_path=f"brews/{brew_id}/raw_video.mp4",
        content_type="video/mp4",
        size_bytes=1234,
    )
    stale_job = AnalysisJob.objects.create(
        brew=brew,
        status="running",
        progress=0.05,
        stage="decoding_video",
    )
    # Backdate updated_at past the stale timeout to simulate an OOM-killed worker
    AnalysisJob.objects.filter(id=stale_job.id).update(
        updated_at=timezone.now() - timedelta(minutes=10)
    )

    polled = client.get(f"/api/jobs/{stale_job.id}")
    assert polled.status_code == 200
    polled_body = polled.json()
    assert polled_body["status"] == "failed"
    assert "Retry analysis" in (polled_body["error"] or "")

    # Queueing a new job now creates a fresh job instead of returning the dead 29% one
    next_job = brew_service.queue_analysis_job(brew, AnalyzeRequest())
    assert next_job.job_id != stale_job.id
    assert next_job.status == "queued"


def test_decoder_adapts_fps_to_fit_max_frames_budget(tmp_path: Path) -> None:
    """Long videos must adapt sampling fps so RAM stays bounded by max_frames."""
    import numpy as np

    from vision_engine.decoder import decode_sampled_frames
    from vision_engine.render import render_overlay_video

    # Create a 3-second synthetic 30-frame video (10 fps) at 640x360
    synth_frames = [np.full((360, 640, 3), idx * 8 % 255, dtype=np.uint8) for idx in range(30)]
    video_path = tmp_path / "sample.mp4"
    render_overlay_video(synth_frames, {}, {}, video_path, fps=10.0)

    decoded = decode_sampled_frames(
        video_path,
        analysis_fps=10.0,
        max_long_side=320,
        max_frames=6,
    )
    assert len(decoded.frames) <= 6
    assert max(decoded.width, decoded.height) <= 320
    # Must span most of the video rather than stopping after 0.6s
    assert decoded.timestamps_s[-1] >= 1.5
