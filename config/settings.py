"""Django settings for the PNG Political Observatory.

All deployment-specific values come from environment variables so the same
image runs locally, in Docker Compose and on Coolify. Nothing secret is
committed; see env.example for the full list.
"""
import os
from pathlib import Path

from apps.core.deploy import coolify_hosts, coolify_origins

BASE_DIR = Path(__file__).resolve().parent.parent


def env(key, default=None):
    return os.environ.get(key, default)


def env_bool(key, default="0"):
    return env(key, default).strip().lower() in {"1", "true", "yes", "on"}


def env_int(key, default):
    try:
        return int(env(key, str(default)))
    except (TypeError, ValueError):
        return default


def env_list(key, default=""):
    return [item.strip() for item in env(key, default).split(",") if item.strip()]


# --------------------------------------------------------------------------
# Core
# --------------------------------------------------------------------------
DEBUG = env_bool("DJANGO_DEBUG", "0")
SECRET_KEY = env("DJANGO_SECRET_KEY") or ("dev-only-insecure-key" if DEBUG else None)
if not SECRET_KEY:
    raise RuntimeError("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG=0")

# Coolify terminates TLS in Traefik and forwards to the container over HTTP.
# The domain Coolify published for this service is trusted automatically so a
# missing DJANGO_ALLOWED_HOSTS cannot turn every request into a 400.
_coolify_hosts = coolify_hosts(os.environ)
ALLOWED_HOSTS = list(dict.fromkeys(env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,web") + _coolify_hosts))
CSRF_TRUSTED_ORIGINS = list(dict.fromkeys(
    env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "") + coolify_origins(_coolify_hosts)))

SITE_NAME = env("PNGPO_SITE_NAME", "PNG Political Observatory")
SITE_URL = env("PNGPO_SITE_URL", "http://localhost:8000").rstrip("/")
DEFAULT_FROM_EMAIL = env("DJANGO_DEFAULT_FROM_EMAIL", "observatory@example.org")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "apps.accounts",
    "apps.core",
    "apps.politics",
    "apps.accountability",
    "apps.intelligence",
    "apps.reporting",
    "apps.connectors",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.core.middleware.CurrentUserMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.RateLimitMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.navigation",
                "apps.core.context_processors.site",
            ],
        },
    }
]

# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------
if env("DB_ENGINE", "postgres") == "sqlite":
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("POSTGRES_DB", "pngpo"),
            "USER": env("POSTGRES_USER", "pngpo"),
            "PASSWORD": env("POSTGRES_PASSWORD", ""),
            "HOST": env("POSTGRES_HOST", "db"),
            "PORT": env("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": env_int("DJANGO_CONN_MAX_AGE", 60),
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"

# --------------------------------------------------------------------------
# Internationalisation
# --------------------------------------------------------------------------
LANGUAGE_CODE = "en-au"
TIME_ZONE = "Pacific/Port_Moresby"
USE_I18N = True
USE_TZ = True

# --------------------------------------------------------------------------
# Static and media
# --------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

# Uploaded evidence lives outside MEDIA_ROOT and is only reachable through
# permission-checked views (see apps/intelligence/views.py).
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env("DJANGO_MEDIA_ROOT", BASE_DIR / "media"))
PRIVATE_MEDIA_ROOT = Path(env("DJANGO_PRIVATE_MEDIA_ROOT", BASE_DIR / "private_media"))

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "private": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": PRIVATE_MEDIA_ROOT, "base_url": None},
    },
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

WHITENOISE_USE_FINDERS = DEBUG
WHITENOISE_MAX_AGE = 0 if DEBUG else 31536000

DATA_UPLOAD_MAX_MEMORY_SIZE = env_int("DJANGO_MAX_UPLOAD_BYTES", 25 * 1024 * 1024)
FILE_UPLOAD_MAX_MEMORY_SIZE = env_int("DJANGO_MAX_UPLOAD_BYTES", 25 * 1024 * 1024)

# --------------------------------------------------------------------------
# Security (all toggled from the environment; Coolify sets the https domain)
# --------------------------------------------------------------------------
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", "0")
SECURE_HSTS_SECONDS = env_int("DJANGO_SECURE_HSTS_SECONDS", 0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", "0")
SECURE_HSTS_PRELOAD = env_bool("DJANGO_SECURE_HSTS_PRELOAD", "0")
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

SESSION_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", "1") and not DEBUG
CSRF_COOKIE_SECURE = env_bool("DJANGO_SECURE_COOKIES", "1") and not DEBUG
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 12
X_FRAME_OPTIONS = "DENY"

if not DEBUG:
    CSRF_FAILURE_VIEW = "apps.core.views.csrf_failure"

# --------------------------------------------------------------------------
# Cache / rate limiting
# --------------------------------------------------------------------------
if env("DJANGO_CACHE_URL"):
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache",
                          "LOCATION": env("DJANGO_CACHE_URL")}}
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                          "LOCATION": "pngpo-locmem"}}

RATELIMIT_ENABLED = env_bool("DJANGO_RATELIMIT_ENABLED", "1")
# Requests per minute, per client IP (or per authenticated user).
RATELIMIT_RULES = {
    "login": env_int("RATELIMIT_LOGIN", 10),
    "signup": env_int("RATELIMIT_SIGNUP", 5),
    "api": env_int("RATELIMIT_API", 60),
    "assistant": env_int("RATELIMIT_ASSISTANT", 20),
    "download": env_int("RATELIMIT_DOWNLOAD", 60),
    "default": env_int("RATELIMIT_DEFAULT", 0),
}

# --------------------------------------------------------------------------
# Domain policy: public evidence rules
# --------------------------------------------------------------------------
# The public site only ever shows records with verification_status == VERIFIED.
PUBLIC_VERIFICATION_STATUS = "verified"

INFLUENCE_METHODOLOGY_VERSION = "1.0"
INFLUENCE_DEFAULT_DIMENSIONS = [
    ("institutional", "Institutional position", 25),
    ("patronage", "Patronage and networks", 20),
    ("financial", "Financial reach", 15),
    ("media", "Media and public voice", 15),
    ("electoral", "Electoral weight", 15),
    ("coalition", "Coalition leverage", 10),
]
# Risk scoring: weighted mean of analyst readings, bucketed by these thresholds.
RISK_THRESHOLDS = {
    "low": 0,
    "moderate": 40,
    "high": 65,
    "critical": 85,
}
RISK_MINIMUM_COVERAGE = 0.5

FORECAST_METHODOLOGY_VERSION = "1.0"
# Defaults for the forecast model. Every scenario can override them, and the
# effective values are stored with each forecast snapshot.
FORECAST_DEFAULT_ASSUMPTIONS = {
    "majority_threshold": 0.5,
    "logistic_slope": 12.0,
    "minimum_seat_coverage": 0.5,
    "effective_seats_factor": 1.0,
    "seat_transfers": {},
}

# --------------------------------------------------------------------------
# Ingestion / LLM layer (provider independent; falls back to DB search)
# --------------------------------------------------------------------------
DOCUMENT_MAX_BYTES = env_int("DOCUMENT_MAX_BYTES", 25 * 1024 * 1024)
DOCUMENT_ALLOWED_EXTENSIONS = ["pdf", "docx", "txt", "md", "csv", "xlsx", "html", "htm", "json"]
OCR_ENABLED = env_bool("OCR_ENABLED", "0")
OCR_LANGUAGES = env("OCR_LANGUAGES", "eng")
TESSERACT_CMD = env("TESSERACT_CMD", "")

LLM_PROVIDER = env("LLM_PROVIDER", "none")  # none | openai | anthropic | ollama
LLM_API_KEY = env("LLM_API_KEY", "")
LLM_BASE_URL = env("LLM_BASE_URL", "")
LLM_MODEL = env("LLM_MODEL", "")
LLM_TIMEOUT = env_int("LLM_TIMEOUT", 60)
LLM_MAX_TOKENS = env_int("LLM_MAX_TOKENS", 900)
LLM_TEMPERATURE = float(env("LLM_TEMPERATURE", "0.1"))
EMBEDDINGS_ENABLED = env_bool("EMBEDDINGS_ENABLED", "0")

SEARCH_MIN_QUERY_LENGTH = 2
SEARCH_MAX_RESULTS = env_int("SEARCH_MAX_RESULTS", 25)

# --------------------------------------------------------------------------
# Logging
# --------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", "INFO")},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "pngpo": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", "INFO"), "propagate": False},
    },
}
