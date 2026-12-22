"""Django Ninja REST API for BrewTIPO (/api/docs)."""

from __future__ import annotations

import hashlib
import hmac
import html
import logging
import re
import secrets
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import (
    get_user_model,
    login,
    logout,
    update_session_auth_hash,
)
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import EmailValidator
from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from django.http import FileResponse, HttpRequest, HttpResponse, StreamingHttpResponse
from django.http.response import HttpResponseBase
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import File, Form, NinjaAPI, Schema, Status
from ninja.errors import HttpError
from ninja.files import UploadedFile

from brews.auth import (
    authenticate_bearer_header,
    is_user_email_verified,
    issue_auth_session_token,
    issue_media_token,
    local_auth,
    local_media_auth,
    revoke_all_user_auth_tokens,
    revoke_request_auth_token,
)
from brews.models import AnalysisJob, Brew, MediaAsset, UserAccount
from brews.services import brew_service, storage_service
from brews.tasks import dispatch_brew_analysis
from brews.validators import MAX_PASSWORD_LENGTH
from datasets.provenance import ProvenanceViolationError
from schema.api import (
    AnalysisJobStatus,
    AnalyzeRequest,
    BrewDetail,
    BrewListItem,
    CreateBrewRequest,
    EquipmentUpdatePayload,
    ExportResponse,
    MediaAssetOut,
    ObjectPromptItem,
    PhasesUpdatePayload,
    PromptsUpdatePayload,
    SensorySubmission,
    SuggestionFeedbackPayload,
)
from schema.brew_graph import (
    BrewNote,
    BrewSetup,
    DetectedEquipmentItem,
    MyGearProfile,
    PourMapResult,
    ProcessStep,
)
from schema.sensory_log import SensoryLog
from vision_engine.decoder import extract_jpeg_frame
from vision_engine.pour_map_pdf import build_pdf_filename, render_single_page_pour_map_pdf

api = NinjaAPI(
    title="BrewTIPO API",
    version="2.2.0",
    docs_url="/docs" if settings.DEBUG else None,
    openapi_url="/openapi.json" if settings.DEBUG else None,
)

_logger = logging.getLogger(__name__)
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_RESERVED_USERNAMES = frozenset({"barista", "admin", "administrator", "root", "system"})
_EMAIL_VALIDATOR = EmailValidator()
_AUTH_BACKEND = "django.contrib.auth.backends.ModelBackend"


class HealthOut(Schema):
    status: str


class SessionOut(Schema):
    authenticated: bool
    username: str | None
    email: str | None = None
    email_verified: bool = False
    verification_required: bool = False
    detail: str | None = None
    csrf_token: str
    auth_token: str | None = None
    media_token: str | None = None


class MessageOut(Schema):
    detail: str
    csrf_token: str


class LoginIn(Schema):
    email: str | None = None
    password: str | None = None
    token: str | None = None


class RegisterIn(Schema):
    email: str
    password: str
    username: str | None = None


class VerifyEmailIn(Schema):
    token: str


class ResendVerificationIn(Schema):
    email: str


class ChangePasswordIn(Schema):
    current_password: str
    new_password: str


def _client_ip(request: HttpRequest) -> str:
    if getattr(settings, "BREWTIPO_TRUST_PROXY_HEADERS", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return str(request.META.get("REMOTE_ADDR", "unknown"))


def _enforce_rate_limit(
    request: HttpRequest,
    *,
    bucket: str,
    limit: int,
    window_s: int,
    subject: str | None = None,
) -> None:
    ident = subject or _client_ip(request)
    key = f"brewtipo:rl:{bucket}:{ident}"
    current = cache.get(key)
    if current is None:
        cache.set(key, 1, timeout=window_s)
        return
    if int(current) >= limit:
        raise HttpError(429, "Too many attempts. Please wait a few minutes and try again.")
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, int(current) + 1, timeout=window_s)


def _current_user(request: HttpRequest) -> Any:
    auth_obj = getattr(request, "auth", None)
    if getattr(auth_obj, "is_authenticated", False):
        return auth_obj
    if getattr(request.user, "is_authenticated", False):
        return request.user
    raise HttpError(401, "Authentication required")


def _owned_brews_qs(user: Any) -> QuerySet[Brew]:
    if getattr(user, "is_staff", False):
        return Brew.objects.filter(Q(owner=user) | Q(owner__isnull=True))
    return Brew.objects.filter(owner=user)


def _get_owned_brew(
    request: HttpRequest,
    brew_id: str,
    *,
    qs: QuerySet[Brew] | None = None,
) -> Brew:
    user = _current_user(request)
    base = qs if qs is not None else _owned_brews_qs(user)
    return get_object_or_404(base, id=brew_id)


def _file_chunk_iterator(path: Path, start: int, length: int, chunk_size: int = 65_536):
    remaining = length
    with path.open("rb") as handle:
        handle.seek(start)
        while remaining > 0:
            data = handle.read(min(chunk_size, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


@api.get("/health", auth=None, response=HealthOut)
def health(request: HttpRequest) -> HealthOut:
    del request
    return HealthOut(status="ok")


def _normalize_email(raw: str | None) -> str:
    email = (raw or "").strip().lower()
    if not email or len(email) > 254:
        raise HttpError(400, "Please enter a valid email address.")
    try:
        _EMAIL_VALIDATOR(email)
    except DjangoValidationError as exc:
        raise HttpError(400, "Please enter a valid email address.") from exc
    return email


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _derive_unique_username(email: str, requested: str | None) -> str:
    user_model = get_user_model()
    cleaned = (requested or "").strip()
    if cleaned:
        if len(cleaned) < 2 or len(cleaned) > 64:
            raise HttpError(400, "Display name must be between 2 and 64 characters.")
        if not _USERNAME_RE.match(cleaned):
            raise HttpError(
                400,
                "Display name may only contain letters, numbers, dots, hyphens, and underscores.",
            )
        if cleaned.lower() in _RESERVED_USERNAMES:
            raise HttpError(409, "That display name is reserved.")
        if user_model.objects.filter(username__iexact=cleaned).exists():
            raise HttpError(409, "That display name is already taken.")
        return cleaned

    local_part = re.sub(r"[^A-Za-z0-9._-]", "", email.split("@", 1)[0])[:40]
    if len(local_part) < 2 or local_part.lower() in _RESERVED_USERNAMES:
        local_part = "brewer"
    candidate = local_part
    while (
        candidate.lower() in _RESERVED_USERNAMES
        or user_model.objects.filter(username__iexact=candidate).exists()
    ):
        candidate = f"{local_part[:32]}_{secrets.token_hex(3)}"
    return candidate


def _issue_verification_token(account: UserAccount) -> str:
    raw_token = secrets.token_urlsafe(32)
    now = timezone.now()
    ttl_hours = max(1, int(getattr(settings, "BREWTIPO_EMAIL_VERIFICATION_TTL_HOURS", 24)))
    account.verification_token_hash = _hash_token(raw_token)
    account.verification_sent_at = now
    account.verification_expires_at = now + timedelta(hours=ttl_hours)
    account.save()
    return raw_token


def _send_verification_email(email: str, username: str, raw_token: str) -> None:
    frontend_url = getattr(settings, "BREWTIPO_FRONTEND_URL", "https://brewtipo.netlify.app")
    frontend_url = frontend_url.rstrip("/")
    verify_url = f"{frontend_url}/verify-email?token={quote(raw_token, safe='')}"
    ttl_hours = max(1, int(getattr(settings, "BREWTIPO_EMAIL_VERIFICATION_TTL_HOURS", 24)))

    subject = "Verify your BrewTIPO email address"
    text_body = (
        f"Hi {username},\n\n"
        "Welcome to BrewTIPO! Please verify your email address to activate your account:\n\n"
        f"{verify_url}\n\n"
        f"This link expires in {ttl_hours} hours and can only be used once.\n"
        "If you did not create a BrewTIPO account, you can safely ignore this email.\n"
    )
    safe_username = html.escape(username)
    safe_verify_url = html.escape(verify_url)
    html_body = (
        "<div style=\"font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;"
        "max-width:520px;margin:0 auto;padding:24px;background:#f6eedc;color:#16140f;"
        'border:3px solid #16140f;border-radius:16px;">'
        '<h1 style="margin:0 0 12px;font-size:24px;">Verify your BrewTIPO email</h1>'
        f"<p>Hi <strong>{safe_username}</strong>, confirm your email address to start saving "
        "pour-over recipes and tasting notes.</p>"
        f'<p style="margin:24px 0;"><a href="{safe_verify_url}" '
        'style="display:inline-block;padding:12px 20px;background:#ffd23f;color:#16140f;'
        'font-weight:700;text-decoration:none;border:3px solid #16140f;border-radius:12px;">'
        "Verify email address</a></p>"
        f'<p style="font-size:13px;color:#4e493e;">This single-use link expires in '
        f"{ttl_hours} hours. If the button does not work, copy and paste this URL:<br/>"
        f"<span>{safe_verify_url}</span></p>"
        "</div>"
    )
    msg = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[email],
    )
    msg.attach_alternative(html_body, "text/html")
    msg.send(fail_silently=False)


def _session_for_user(
    request: HttpRequest,
    user: Any,
    *,
    detail: str | None = None,
    auth_token: str | None = None,
    token_id: int | None = None,
) -> SessionOut:
    account = UserAccount.objects.filter(user=user).first()
    email = (
        account.normalized_email if account is not None else (getattr(user, "email", "") or None)
    )
    verified = account.email_verified if account is not None else True
    resolved_token_id = (
        token_id if token_id is not None else getattr(request, "_brewtipo_auth_token_id", None)
    )
    return SessionOut(
        authenticated=True,
        username=user.get_username(),
        email=email,
        email_verified=verified,
        verification_required=False,
        detail=detail,
        csrf_token=get_token(request),
        auth_token=auth_token,
        media_token=issue_media_token(
            user,
            token_id=resolved_token_id if isinstance(resolved_token_id, int) else None,
        ),
    )


@api.get("/auth/session", auth=None, response=SessionOut)
def auth_session(request: HttpRequest) -> SessionOut:
    token = get_token(request)
    bearer_user = authenticate_bearer_header(request)
    if bearer_user is not None:
        return _session_for_user(request, bearer_user)
    if request.user.is_authenticated:
        if not is_user_email_verified(request.user):
            logout(request)
            return SessionOut(
                authenticated=False,
                username=None,
                email=None,
                email_verified=False,
                verification_required=False,
                csrf_token=get_token(request),
            )
        return _session_for_user(request, request.user)
    return SessionOut(
        authenticated=False,
        username=None,
        email=None,
        email_verified=False,
        verification_required=False,
        csrf_token=token,
    )


@api.post("/auth/login", auth=None, response=SessionOut)
def auth_login(request: HttpRequest, payload: LoginIn) -> SessionOut:
    _enforce_rate_limit(request, bucket="login", limit=20, window_s=300)
    user_model = get_user_model()

    if payload.token:
        expected = getattr(settings, "BREWTIPO_API_TOKEN", "")
        if expected and hmac.compare_digest(payload.token, expected):
            user, _ = user_model.objects.get_or_create(
                username="barista",
                defaults={"is_staff": False, "is_superuser": False},
            )
            login(request, user, backend=_AUTH_BACKEND)
            raw_token, token_record = issue_auth_session_token(user)
            return _session_for_user(
                request,
                user,
                auth_token=raw_token,
                token_id=token_record.id,
            )
        raise HttpError(401, "Invalid access token.")

    raw_email = (payload.email or "").strip().lower()
    password = payload.password or ""
    if not raw_email or not password:
        raise HttpError(400, "Email and password are required.")

    _enforce_rate_limit(
        request,
        bucket="login_email",
        limit=12,
        window_s=300,
        subject=f"email:{raw_email}",
    )

    if len(password) > MAX_PASSWORD_LENGTH:
        raise HttpError(401, "Invalid email or password.")

    account = UserAccount.objects.select_related("user").filter(normalized_email=raw_email).first()
    user: Any | None = account.user if account is not None else None
    if user is None:
        user = user_model.objects.filter(email__iexact=raw_email).first()

    if user is None:
        # Run PBKDF2 hashing work to equalize response timing against unknown emails.
        user_model().set_password(password)
        raise HttpError(401, "Invalid email or password.")

    if not user.is_active or not user.check_password(password):
        raise HttpError(401, "Invalid email or password.")

    if account is not None and not account.email_verified:
        raise HttpError(
            403,
            "Please verify your email address before signing in. "
            "Check your inbox or resend the verification email.",
        )

    login(request, user, backend=_AUTH_BACKEND)
    raw_token, token_record = issue_auth_session_token(user)
    return _session_for_user(
        request,
        user,
        auth_token=raw_token,
        token_id=token_record.id,
    )


@api.post("/auth/register", auth=None, response={201: SessionOut})
def auth_register(request: HttpRequest, payload: RegisterIn) -> Status[SessionOut]:
    if not getattr(settings, "BREWTIPO_ALLOW_REGISTRATION", True):
        raise HttpError(403, "Account registration is disabled on this server.")
    _enforce_rate_limit(request, bucket="register", limit=10, window_s=900)

    email = _normalize_email(payload.email)
    _enforce_rate_limit(
        request,
        bucket="register_email",
        limit=5,
        window_s=900,
        subject=f"email:{email}",
    )

    password = payload.password or ""
    if len(password) > MAX_PASSWORD_LENGTH:
        raise HttpError(
            400,
            f"Password must be at most {MAX_PASSWORD_LENGTH} characters long.",
        )

    user_model = get_user_model()
    if (
        UserAccount.objects.filter(normalized_email=email).exists()
        or user_model.objects.filter(email__iexact=email).exists()
    ):
        raise HttpError(409, "An account with this email already exists.")

    username = _derive_unique_username(email, payload.username)
    candidate_user = user_model(username=username, email=email)
    try:
        validate_password(password, user=candidate_user)
    except DjangoValidationError as exc:
        raise HttpError(400, " ".join(exc.messages)) from exc

    try:
        with transaction.atomic():
            user = user_model.objects.create_user(
                username=username,
                email=email,
                password=password,
            )
            account = UserAccount.objects.create(
                user=user,
                normalized_email=email,
                email_verified=False,
            )
            raw_token = _issue_verification_token(account)
            _send_verification_email(email, username, raw_token)
    except IntegrityError as exc:
        raise HttpError(409, "An account with this email already exists.") from exc
    except Exception as exc:
        _logger.exception("Failed to send verification email for %s", email)
        raise HttpError(
            503,
            "Could not send the verification email right now. Please try again later.",
        ) from exc

    return Status(
        201,
        SessionOut(
            authenticated=False,
            username=username,
            email=email,
            email_verified=False,
            verification_required=True,
            detail=(
                "Account created. Please check your email and click the "
                "verification link to sign in."
            ),
            csrf_token=get_token(request),
        ),
    )


@api.post("/auth/verify-email", auth=None, response=SessionOut)
def auth_verify_email(request: HttpRequest, payload: VerifyEmailIn) -> SessionOut:
    _enforce_rate_limit(request, bucket="verify_email", limit=20, window_s=900)
    raw_token = (payload.token or "").strip()
    if not raw_token or len(raw_token) > 256:
        raise HttpError(400, "Invalid or expired verification link.")

    token_hash = _hash_token(raw_token)
    account = (
        UserAccount.objects.select_related("user")
        .filter(verification_token_hash=token_hash)
        .first()
    )
    if account is None:
        raise HttpError(400, "Invalid or expired verification link.")

    now = timezone.now()
    if account.verification_expires_at is None or account.verification_expires_at < now:
        raise HttpError(
            400,
            "Verification link has expired. Please request a new verification email.",
        )

    if not account.user.is_active:
        raise HttpError(403, "This account is disabled.")

    account.email_verified = True
    account.email_verified_at = now
    account.verification_token_hash = ""
    account.verification_expires_at = None
    account.save(
        update_fields=[
            "email_verified",
            "email_verified_at",
            "verification_token_hash",
            "verification_expires_at",
            "updated_at",
        ]
    )

    login(request, account.user, backend=_AUTH_BACKEND)
    raw_session_token, token_record = issue_auth_session_token(account.user)
    return _session_for_user(
        request,
        account.user,
        detail="Email verified. You are now signed in.",
        auth_token=raw_session_token,
        token_id=token_record.id,
    )


@api.post("/auth/resend-verification", auth=None, response=MessageOut)
def auth_resend_verification(
    request: HttpRequest,
    payload: ResendVerificationIn,
) -> MessageOut:
    _enforce_rate_limit(request, bucket="resend_verify", limit=5, window_s=900)
    email = _normalize_email(payload.email)
    _enforce_rate_limit(
        request,
        bucket="resend_verify_email",
        limit=3,
        window_s=900,
        subject=f"email:{email}",
    )

    cooldown_s = int(getattr(settings, "BREWTIPO_VERIFICATION_RESEND_COOLDOWN_S", 60))
    if cooldown_s > 0:
        _enforce_rate_limit(
            request,
            bucket="resend_verify_cd",
            limit=1,
            window_s=cooldown_s,
            subject=f"email:{email}",
        )

    account = UserAccount.objects.select_related("user").filter(normalized_email=email).first()
    if account is not None and not account.email_verified and account.user.is_active:
        try:
            with transaction.atomic():
                raw_token = _issue_verification_token(account)
                _send_verification_email(
                    account.normalized_email,
                    account.user.get_username(),
                    raw_token,
                )
        except Exception as exc:
            _logger.exception("Failed to resend verification email for %s", email)
            raise HttpError(
                503,
                "Could not send the verification email right now. Please try again later.",
            ) from exc

    return MessageOut(
        detail=(
            "If an unverified account exists for this email, a new verification link has been sent."
        ),
        csrf_token=get_token(request),
    )


@api.post("/auth/change-password", auth=local_auth, response=SessionOut)
def auth_change_password(request: HttpRequest, payload: ChangePasswordIn) -> SessionOut:
    user = _current_user(request)
    _enforce_rate_limit(
        request,
        bucket="change_pw",
        limit=10,
        window_s=900,
        subject=f"user:{user.id}",
    )
    if len(payload.current_password) > MAX_PASSWORD_LENGTH or not user.check_password(
        payload.current_password
    ):
        raise HttpError(400, "Current password is incorrect.")
    if len(payload.new_password) > MAX_PASSWORD_LENGTH:
        raise HttpError(
            400,
            f"Password must be at most {MAX_PASSWORD_LENGTH} characters long.",
        )
    try:
        validate_password(payload.new_password, user=user)
    except DjangoValidationError as exc:
        raise HttpError(400, " ".join(exc.messages)) from exc
    user.set_password(payload.new_password)
    user.save(update_fields=["password"])
    update_session_auth_hash(request, user)
    revoke_all_user_auth_tokens(user)
    raw_token, token_record = issue_auth_session_token(user)
    return _session_for_user(
        request,
        user,
        auth_token=raw_token,
        token_id=token_record.id,
    )


@api.post("/auth/logout", auth=local_auth, response=SessionOut)
def auth_logout(request: HttpRequest) -> SessionOut:
    revoke_request_auth_token(request)
    logout(request)
    return SessionOut(
        authenticated=False,
        username=None,
        email=None,
        email_verified=False,
        verification_required=False,
        csrf_token=get_token(request),
    )


@api.post("/brews", auth=local_auth, response={201: BrewDetail})
def create_brew_endpoint(request: HttpRequest, payload: CreateBrewRequest) -> Status[BrewDetail]:
    user = _current_user(request)
    try:
        detail = brew_service.create_brew(payload, owner=user)
    except PermissionError as exc:
        raise HttpError(403, str(exc)) from exc
    return Status(201, detail)


@api.post("/brews/{brew_id}/media", auth=local_auth, response=MediaAssetOut)
def upload_media_endpoint(
    request: HttpRequest,
    brew_id: str,
    kind: Form[str],
    file: File[UploadedFile],
) -> MediaAssetOut:
    user = _current_user(request)
    _enforce_rate_limit(
        request,
        bucket="upload",
        limit=30,
        window_s=900,
        subject=f"user:{user.id}",
    )
    brew = _get_owned_brew(request, brew_id)
    try:
        asset = brew_service.save_media_asset(brew, kind=kind, uploaded=file)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc

    if kind == "raw_video" and getattr(settings, "BREWTIPO_AUTO_ANALYZE_ON_UPLOAD", True):
        job_status = brew_service.queue_analysis_job(
            brew,
            AnalyzeRequest(),
            require_prompts=False,
            auto_triggered=True,
            supersede_active=True,
        )
        dispatch_brew_analysis(job_status.job_id)
    return asset


@api.get("/brews/{brew_id}/media/{kind}", auth=local_media_auth)
def get_media_endpoint(request: HttpRequest, brew_id: str, kind: str) -> HttpResponseBase:
    brew = _get_owned_brew(request, brew_id)
    asset = get_object_or_404(MediaAsset, brew=brew, kind=kind)
    media_path = (Path(settings.MEDIA_ROOT) / asset.relative_path).resolve()
    allowed_dir = brew_service.brew_media_dir(brew.id).resolve()
    if not media_path.is_relative_to(allowed_dir):
        raise HttpError(404, "Media file not found")
    if not media_path.exists() and not storage_service.ensure_local_file(
        asset.relative_path, media_path
    ):
        raise HttpError(404, "Media file not found")

    file_size = media_path.stat().st_size
    content_type = asset.content_type or "application/octet-stream"
    range_header = request.headers.get("Range", "").strip()

    if range_header:
        match = _RANGE_RE.match(range_header)
        if not match:
            resp = HttpResponse(status=416)
            resp["Content-Range"] = f"bytes */{file_size}"
            return resp
        start_s, end_s = match.groups()
        if start_s == "" and end_s == "":
            resp = HttpResponse(status=416)
            resp["Content-Range"] = f"bytes */{file_size}"
            return resp
        if start_s == "":
            suffix_len = int(end_s)
            start = max(0, file_size - suffix_len)
            end = file_size - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s else file_size - 1
        end = min(end, file_size - 1)
        if start >= file_size or start > end:
            resp = HttpResponse(status=416)
            resp["Content-Range"] = f"bytes */{file_size}"
            return resp
        length = end - start + 1
        stream_resp = StreamingHttpResponse(
            _file_chunk_iterator(media_path, start, length),
            status=206,
            content_type=content_type,
        )
        stream_resp["Content-Length"] = str(length)
        stream_resp["Content-Range"] = f"bytes {start}-{end}/{file_size}"
        stream_resp["Accept-Ranges"] = "bytes"
        stream_resp["Cache-Control"] = "private, max-age=300"
        return stream_resp

    resp = FileResponse(media_path.open("rb"), content_type=content_type)
    resp["Content-Length"] = str(file_size)
    resp["Accept-Ranges"] = "bytes"
    resp["Cache-Control"] = "private, max-age=300"
    return resp


@api.get("/brews/{brew_id}/pour-map.pdf", auth=local_media_auth)
def get_pour_map_pdf_endpoint(
    request: HttpRequest,
    brew_id: str,
    inline: bool = False,
) -> HttpResponse:
    """Generate and return a standalone single-page A4 Pour Map PDF report for a brew."""
    brew = _get_owned_brew(request, brew_id)
    if not brew.pour_map:
        raise HttpError(404, "Pour map is not available for this brew yet.")

    pour_map = PourMapResult.model_validate(brew.pour_map)
    setup = BrewSetup.model_validate(brew.setup) if brew.setup else None

    png_path: Path | None = None
    png_asset = brew.media_assets.filter(kind="pour_map_png").first()
    if png_asset is not None:
        candidate = (Path(settings.MEDIA_ROOT) / png_asset.relative_path).resolve()
        allowed_dir = brew_service.brew_media_dir(brew.id).resolve()
        if candidate.is_relative_to(allowed_dir):
            if candidate.exists() or storage_service.ensure_local_file(
                png_asset.relative_path, candidate
            ):
                png_path = candidate

    created_label = (
        timezone.localtime(brew.created_at).strftime("%Y-%m-%d")
        if brew.created_at is not None
        else None
    )
    raw_total = (brew.method_facts or {}).get("total_brew_time_s")
    total_brew_time_s = float(raw_total) if isinstance(raw_total, (int, float)) else None
    pdf_bytes = render_single_page_pour_map_pdf(
        brew_label=brew.label,
        pour_map=pour_map,
        setup=setup,
        pour_map_png_path=png_path,
        total_brew_time_s=total_brew_time_s,
        created_at_label=created_label,
    )
    filename = build_pdf_filename(brew.label)
    disposition = "inline" if inline else "attachment"
    resp = HttpResponse(pdf_bytes, content_type="application/pdf")
    resp["Content-Disposition"] = f'{disposition}; filename="{filename}"'
    resp["Content-Length"] = str(len(pdf_bytes))
    resp["Cache-Control"] = "private, max-age=120"
    return resp


@api.get("/brews", auth=local_auth, response=list[BrewListItem])
def list_brews_endpoint(request: HttpRequest) -> list[BrewListItem]:
    user = _current_user(request)
    brew_service.reap_stale_jobs(owner=user)
    brews = (
        _owned_brews_qs(user)
        .prefetch_related("media_assets", "jobs")
        .select_related("export_record")
    )
    return [brew_service.build_brew_list_item(b) for b in brews]


@api.get("/brews/{brew_id}", auth=local_auth, response=BrewDetail)
def get_brew_endpoint(request: HttpRequest, brew_id: str) -> BrewDetail:
    user = _current_user(request)
    qs = (
        _owned_brews_qs(user)
        .prefetch_related("media_assets", "prompts", "jobs")
        .select_related("export_record")
    )
    brew = _get_owned_brew(request, brew_id, qs=qs)
    if brew_service.reap_stale_jobs(brew=brew):
        brew = _get_owned_brew(request, brew_id, qs=qs)
    return brew_service.build_brew_detail(brew)


@api.delete("/brews/{brew_id}", auth=local_auth, response={204: None})
def delete_brew_endpoint(request: HttpRequest, brew_id: str) -> Status[None]:
    brew = _get_owned_brew(request, brew_id)
    brew_service.delete_brew(brew)
    return Status(204, None)


@api.get("/brews/{brew_id}/frames/{t}", auth=local_media_auth)
def get_frame_endpoint(request: HttpRequest, brew_id: str, t: float) -> HttpResponse:
    brew = _get_owned_brew(request, brew_id)
    asset = brew.media_assets.filter(kind="raw_video").first()
    if asset is None:
        raise HttpError(404, "Raw video not uploaded for this brew")
    video_path = (Path(settings.MEDIA_ROOT) / asset.relative_path).resolve()
    allowed_dir = brew_service.brew_media_dir(brew.id).resolve()
    if not video_path.is_relative_to(allowed_dir):
        raise HttpError(404, "Raw video file not found")
    if not video_path.exists() and not storage_service.ensure_local_file(
        asset.relative_path, video_path
    ):
        raise HttpError(404, "Raw video file not found")
    try:
        jpeg_bytes = extract_jpeg_frame(video_path, t)
    except (ValueError, FileNotFoundError) as exc:
        raise HttpError(404, str(exc)) from exc
    return HttpResponse(jpeg_bytes, content_type="image/jpeg")


@api.put("/brews/{brew_id}/prompts", auth=local_auth, response=list[ObjectPromptItem])
def update_prompts_endpoint(
    request: HttpRequest, brew_id: str, payload: PromptsUpdatePayload
) -> list[ObjectPromptItem]:
    brew = _get_owned_brew(request, brew_id)
    return brew_service.save_prompts(brew, payload)


@api.post("/brews/{brew_id}/analyze", auth=local_auth, response={202: AnalysisJobStatus})
def analyze_brew_endpoint(
    request: HttpRequest,
    brew_id: str,
    payload: AnalyzeRequest | None = None,
) -> Status[AnalysisJobStatus]:
    user = _current_user(request)
    _enforce_rate_limit(
        request,
        bucket="analyze",
        limit=20,
        window_s=900,
        subject=f"user:{user.id}",
    )
    brew = _get_owned_brew(request, brew_id)
    config = payload or AnalyzeRequest()
    brew_service.reap_stale_jobs(brew=brew)
    had_active = brew.jobs.filter(status__in=("queued", "running")).exists()
    try:
        job_status = brew_service.queue_analysis_job(brew, config)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc

    if not had_active:
        dispatch_brew_analysis(job_status.job_id)
    refreshed = AnalysisJob.objects.get(id=job_status.job_id)
    return Status(202, brew_service.job_to_schema(refreshed))


@api.get("/jobs/{job_id}", auth=local_auth, response=AnalysisJobStatus)
def get_job_endpoint(request: HttpRequest, job_id: str) -> AnalysisJobStatus:
    user = _current_user(request)
    owned_ids = _owned_brews_qs(user).values_list("id", flat=True)
    job = get_object_or_404(AnalysisJob, id=job_id, brew_id__in=owned_ids)
    if job.status in ("queued", "running") and brew_service.reap_stale_jobs(brew=job.brew):
        job.refresh_from_db()
    return brew_service.job_to_schema(job)


@api.put("/brews/{brew_id}/phases", auth=local_auth, response=list[ProcessStep])
def update_phases_endpoint(
    request: HttpRequest, brew_id: str, payload: PhasesUpdatePayload
) -> list[ProcessStep]:
    brew = _get_owned_brew(request, brew_id)
    return brew_service.update_phases(brew, payload)


@api.put(
    "/brews/{brew_id}/equipment",
    auth=local_auth,
    response=list[DetectedEquipmentItem],
)
def update_equipment_endpoint(
    request: HttpRequest, brew_id: str, payload: EquipmentUpdatePayload
) -> list[DetectedEquipmentItem]:
    brew = _get_owned_brew(request, brew_id)
    return brew_service.update_equipment(brew, payload)


@api.put(
    "/brews/{brew_id}/suggestions/feedback",
    auth=local_auth,
    response=BrewNote,
)
def update_suggestion_feedback_endpoint(
    request: HttpRequest, brew_id: str, payload: SuggestionFeedbackPayload
) -> BrewNote:
    brew = _get_owned_brew(request, brew_id)
    try:
        return brew_service.save_suggestion_feedback(brew, payload)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@api.get("/gear", auth=local_auth, response=MyGearProfile)
def get_gear_endpoint(request: HttpRequest) -> MyGearProfile:
    return brew_service.load_my_gear(owner=_current_user(request))


@api.put("/gear", auth=local_auth, response=MyGearProfile)
def update_gear_endpoint(request: HttpRequest, payload: MyGearProfile) -> MyGearProfile:
    return brew_service.save_my_gear(payload, owner=_current_user(request))


@api.put("/brews/{brew_id}/sensory", auth=local_auth, response=SensoryLog)
def update_sensory_endpoint(
    request: HttpRequest, brew_id: str, payload: SensorySubmission
) -> SensoryLog:
    brew = _get_owned_brew(request, brew_id)
    return brew_service.save_sensory(brew, payload)


@api.post("/brews/{brew_id}/export", auth=local_auth, response=ExportResponse)
def export_brew_endpoint(request: HttpRequest, brew_id: str) -> ExportResponse:
    brew = _get_owned_brew(request, brew_id)
    try:
        return brew_service.export_brew(brew)
    except (ValueError, ProvenanceViolationError) as exc:
        raise HttpError(400, str(exc)) from exc
