"""PostgreSQL holds the accounts and sessions. /api/traffic, read by Nexo TV,
needs neither."""
from pathlib import Path
from urllib.parse import urlsplit

import environ

env = environ.Env()
BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"

DEBUG = env.bool("DEBUG", False)
SECRET_KEY = env("SECRET_KEY", default="local-development-only") if DEBUG else env("SECRET_KEY")
# Address in the browser. The only origin allowed to change the WAN and the DNS
PUBLIC_ORIGIN = env("PUBLIC_ORIGIN", default="https://nexo.example.com").rstrip("/")
# The health probes use localhost
ALLOWED_HOSTS = [urlsplit(PUBLIC_ORIGIN).hostname, "localhost", *env.list("ALLOWED_HOSTS", default=[])]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "mozilla_django_oidc",
    "apps.network",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.network.middleware.ResponseHeaders",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
]
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [WEB_DIR]}]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql",
    "HOST": env("POSTGRES_HOST", default="127.0.0.1"),
    "PORT": env.int("POSTGRES_PORT", default=5432),
    "NAME": env("POSTGRES_DB", default="nexo"),
    "USER": env("POSTGRES_USER", default="nexo"),
    "PASSWORD": env("POSTGRES_PASSWORD", default=""),
    "OPTIONS": {"connect_timeout": 5},
}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = env("TIME_ZONE", default="Europe/Madrid")
LANGUAGE_CODE = "es"

# Going through Authentik again is silent while its own session lasts, and checks
# the group again. Seconds since the last time: for the page and for /wan.
SIGN_IN_MAX_AGE = 24 * 60 * 60
WAN_SIGN_IN_MAX_AGE = 60 * 60
SESSION_COOKIE_NAME = "nexo_session"
SESSION_COOKIE_AGE = 7 * 24 * 60 * 60
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = not DEBUG
# Only the reverse proxy may reach the pod (NetworkPolicy), as it sets this header.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Authentik, through mozilla-django-oidc
AUTHENTICATION_BACKENDS = ["apps.network.auth.AdminOIDCBackend"]
OIDC_CALLBACK_CLASS = "apps.network.auth.CallbackView"
OIDC_RP_CLIENT_ID = env("OIDC_RP_CLIENT_ID", default="")
OIDC_RP_CLIENT_SECRET = env("OIDC_RP_CLIENT_SECRET", default="")
OIDC_OP_BASE_URL = env("OIDC_OP_BASE_URL", default="https://auth.example.com/application/o").rstrip("/")
OIDC_OP_AUTHORIZATION_ENDPOINT = f"{OIDC_OP_BASE_URL}/authorize/"
OIDC_OP_TOKEN_ENDPOINT = f"{OIDC_OP_BASE_URL}/token/"
OIDC_OP_USER_ENDPOINT = f"{OIDC_OP_BASE_URL}/userinfo/"
OIDC_OP_JWKS_ENDPOINT = f"{OIDC_OP_BASE_URL}/{env('OIDC_APP_SLUG', default='nexo')}/jwks/"
OIDC_RP_SIGN_ALGO = "RS256"
OIDC_RP_SCOPES = "openid email profile groups"
OIDC_USE_PKCE = True
OIDC_TIMEOUT = 10
OIDC_ADMIN_GROUP = env("OIDC_ADMIN_GROUP", default="authentik Admins")
LOGIN_REDIRECT_URL = "/"
LOGIN_REDIRECT_URL_FAILURE = "/login?failed"
LOGOUT_REDIRECT_URL = "/"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
