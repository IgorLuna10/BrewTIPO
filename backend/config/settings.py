"""Django 5.2 settings for BrewTIPO local-network backend."""

from __future__ import annotations

import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BASE_DIR.parent

_DEV_SECRET_KEY = "dev-only-insecure-secret-key-change-for-shared-networks"
SECRET_KEY = os.environ.get("BREWTIPO_SECRET_KEY", _DEV_SECRET_KEY)
DEBUG = os.environ.get("BREWTIPO_DEBUG", "true").lower() in ("1", "true", "yes")

ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get(
        "BREWTIPO_ALLOWED_HOSTS",
        "localhost,127.0.0.1,0.0.0.0" if not DEBUG else "localhost,127.0.0.1,0.0.0.0,*",
    ).split(",")
    if h.strip()
]
_RENDER_HOST = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip()
if _RENDER_HOST and _RENDER_HOST not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(_RENDER_HOST)

if not DEBUG:
    if SECRET_KEY == _DEV_SECRET_KEY or len(SECRET_KEY) < 32:
        raise ImproperlyConfigured(
            "BREWTIPO_SECRET_KEY must be set to a strong (>=32 char) secret when DEBUG is false."
        )
    if "*" in ALLOWED_HOSTS:
        raise ImproperlyConfigured(
            "Wildcard '*' in BREWTIPO_ALLOWED_HOSTS is forbidden when DEBUG is false."
        )

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_q",
    "brews.apps.BrewsConfig",
]

MIDDLEWARE = [
    "config.middleware.LocalCorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DB_PATH = Path(os.environ.get("BREWTIPO_DB_PATH", str(BASE_DIR / "db.sqlite3")))
DATABASE_URL = os.environ.get("BREWTIPO_DATABASE_URL") or os.environ.get("DATABASE_URL", "")

if DATABASE_URL:
    DATABASES = {
        "default": dj_database_url.parse(
            DATABASE_URL,
            conn_max_age=int(os.environ.get("BREWTIPO_DB_CONN_MAX_AGE", "600")),
            conn_health_checks=True,
            ssl_require=os.environ.get("BREWTIPO_DB_SSL_REQUIRE", "true").lower()
            in ("1", "true", "yes"),
        )
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": DB_PATH,
            "OPTIONS": {
                "timeout": 20,
            },
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    {"NAME": "brews.validators.StrongPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = Path(os.environ.get("BREWTIPO_STATIC_ROOT", str(BASE_DIR / "staticfiles")))
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("BREWTIPO_MEDIA_ROOT", str(BASE_DIR / "media")))
BREW_DATASET_ROOT = Path(os.environ.get("BREWTIPO_DATASET_ROOT", str(REPO_ROOT / "BrewDataset")))

# Optional Supabase Storage (private bucket) for persistent media across ephemeral restarts.
BREWTIPO_SUPABASE_URL = os.environ.get("BREWTIPO_SUPABASE_URL", "").strip().rstrip("/")
BREWTIPO_SUPABASE_SERVICE_ROLE_KEY = os.environ.get(
    "BREWTIPO_SUPABASE_SERVICE_ROLE_KEY", ""
).strip()
BREWTIPO_SUPABASE_STORAGE_BUCKET = (
    os.environ.get("BREWTIPO_SUPABASE_STORAGE_BUCKET", "brewtipo-media").strip() or "brewtipo-media"
)
BARISTA_ROOT = (
    Path(os.environ["BREWTIPO_BARISTA_ROOT"]).resolve()
    if os.environ.get("BREWTIPO_BARISTA_ROOT")
    else None
)

# Optional local bearer token (disabled by default when DEBUG is false).
BREWTIPO_API_TOKEN = os.environ.get(
    "BREWTIPO_API_TOKEN",
    "brewtipo-local-dev-token" if DEBUG else "",
)
BREWTIPO_ALLOW_REGISTRATION = os.environ.get(
    "BREWTIPO_ALLOW_REGISTRATION",
    "true",
).lower() in ("1", "true", "yes")
BREWTIPO_TRUST_PROXY_HEADERS = os.environ.get(
    "BREWTIPO_TRUST_PROXY_HEADERS",
    "false",
).lower() in ("1", "true", "yes")

# Optional automatic analysis after raw_video upload and optional LLM brew-note rewrite.
BREWTIPO_AUTO_ANALYZE_ON_UPLOAD = os.environ.get(
    "BREWTIPO_AUTO_ANALYZE_ON_UPLOAD", "true"
).lower() in ("1", "true", "yes")
_DEFAULT_BG_THREADS = "true" if (_RENDER_HOST or not DEBUG) else "false"
BREWTIPO_BACKGROUND_THREADS = os.environ.get(
    "BREWTIPO_BACKGROUND_THREADS", _DEFAULT_BG_THREADS
).lower() in (
    "1",
    "true",
    "yes",
)
BREWTIPO_ANALYSIS_MAX_LONG_SIDE = int(os.environ.get("BREWTIPO_ANALYSIS_MAX_LONG_SIDE", "0"))
BREWTIPO_ANALYSIS_MAX_FRAMES = int(os.environ.get("BREWTIPO_ANALYSIS_MAX_FRAMES", "0"))
BREWTIPO_ANALYSIS_STALE_TIMEOUT_S = int(os.environ.get("BREWTIPO_ANALYSIS_STALE_TIMEOUT_S", "300"))
# 15 fps on 512 MB cloud (Render) for fast low-RAM streaming; 30 fps locally on Mac/desktop.
_DEFAULT_POUR_MAP_FPS = "15.0" if BREWTIPO_BACKGROUND_THREADS else "30.0"
BREWTIPO_POUR_MAP_FPS = float(os.environ.get("BREWTIPO_POUR_MAP_FPS", _DEFAULT_POUR_MAP_FPS))
BREWTIPO_POUR_MAP_MAX_LONG_SIDE = int(os.environ.get("BREWTIPO_POUR_MAP_MAX_LONG_SIDE", "640"))
BREWTIPO_POUR_MAP_MAX_FRAMES = int(os.environ.get("BREWTIPO_POUR_MAP_MAX_FRAMES", "6000"))
BREWTIPO_SEG_ONNX_PATH = os.environ.get("BREWTIPO_SEG_ONNX_PATH", "").strip()
BREWTIPO_BREW_NOTE_LLM_ENABLED = os.environ.get(
    "BREWTIPO_BREW_NOTE_LLM_ENABLED", "false"
).lower() in ("1", "true", "yes")
BREWTIPO_BREW_NOTE_LLM_ENDPOINT = os.environ.get(
    "BREWTIPO_BREW_NOTE_LLM_ENDPOINT", "http://localhost:11434/api/chat"
)
BREWTIPO_BREW_NOTE_LLM_MODEL = os.environ.get("BREWTIPO_BREW_NOTE_LLM_MODEL", "qwen2.5:3b")

_DEFAULT_TRUSTED_ORIGINS = (
    "https://brewtipo.netlify.app,http://localhost:5173,http://127.0.0.1:5173"
    if DEBUG
    else "https://brewtipo.netlify.app"
)

CSRF_TRUSTED_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "BREWTIPO_CSRF_TRUSTED_ORIGINS",
        _DEFAULT_TRUSTED_ORIGINS,
    ).split(",")
    if o.strip()
]

CORS_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "BREWTIPO_CORS_ALLOWED_ORIGINS",
        ",".join(CSRF_TRUSTED_ORIGINS),
    ).split(",")
    if o.strip() and o.strip() != "*"
]

BREWTIPO_FRONTEND_URL = os.environ.get(
    "BREWTIPO_FRONTEND_URL",
    "http://localhost:5173" if DEBUG else "https://brewtipo.netlify.app",
).rstrip("/")
BREWTIPO_EMAIL_VERIFICATION_TTL_HOURS = int(
    os.environ.get("BREWTIPO_EMAIL_VERIFICATION_TTL_HOURS", "24")
)
BREWTIPO_VERIFICATION_RESEND_COOLDOWN_S = int(
    os.environ.get("BREWTIPO_VERIFICATION_RESEND_COOLDOWN_S", "60")
)

BREWTIPO_BREVO_API_KEY = os.environ.get("BREWTIPO_BREVO_API_KEY", "").strip()
EMAIL_HOST = os.environ.get("BREWTIPO_EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("BREWTIPO_EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("BREWTIPO_EMAIL_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("BREWTIPO_EMAIL_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("BREWTIPO_EMAIL_USE_TLS", "true").lower() in ("1", "true", "yes")
EMAIL_USE_SSL = os.environ.get("BREWTIPO_EMAIL_USE_SSL", "false").lower() in ("1", "true", "yes")
EMAIL_TIMEOUT = int(os.environ.get("BREWTIPO_EMAIL_TIMEOUT", "10"))
DEFAULT_FROM_EMAIL = os.environ.get("BREWTIPO_FROM_EMAIL", "BrewTIPO <no-reply@brewtipo.app>")
EMAIL_BACKEND = os.environ.get(
    "BREWTIPO_EMAIL_BACKEND",
    "brews.email_backends.BrevoApiEmailBackend"
    if BREWTIPO_BREVO_API_KEY
    else (
        "django.core.mail.backends.smtp.EmailBackend"
        if EMAIL_HOST or not DEBUG
        else "django.core.mail.backends.console.EmailBackend"
    ),
)

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = int(os.environ.get("BREWTIPO_SESSION_AGE_S", str(14 * 24 * 3600)))
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

if BREWTIPO_TRUST_PROXY_HEADERS:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31_536_000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SESSION_COOKIE_SAMESITE = os.environ.get("BREWTIPO_COOKIE_SAMESITE", "None")
    CSRF_COOKIE_SAMESITE = os.environ.get("BREWTIPO_COOKIE_SAMESITE", "None")
else:
    SESSION_COOKIE_SAMESITE = "Lax"
    CSRF_COOKIE_SAMESITE = "Lax"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024  # 10 MB for JSON/form bodies
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # Stream >5 MB videos to temp disk, not RAM

Q_CLUSTER = {
    "name": "brewtipo",
    "workers": 1,  # Keep single MPS worker on 16 GB M2
    "timeout": 1800,
    "retry": 2100,
    "queue_limit": 20,
    "bulk": 1,
    "orm": "default",
    "sync": os.environ.get("BREWTIPO_Q_SYNC", "false").lower() in ("1", "true", "yes"),
}
