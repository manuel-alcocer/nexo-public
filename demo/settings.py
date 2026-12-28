"""Demo settings: no database, and any visitor may sign in. Never use them in production."""
import os

os.environ.update(DEBUG="1", PUBLIC_ORIGIN=os.environ.get("DEMO_ORIGIN", "http://127.0.0.1:8099"),
                  GATEWAY_URL="http://demo.invalid", PDNS_URL="http://demo.invalid",
                  DNS_SINKHOLE="blocked.example.net", HENET_USERNAME="demo")

from config.settings import *  # noqa: E402,F403

SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
ROOT_URLCONF = "demo.urls"
