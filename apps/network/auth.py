"""Sign-in with Authentik."""
import logging
import time

from django.conf import settings
from django.core.exceptions import SuspiciousOperation
from mozilla_django_oidc.auth import OIDCAuthenticationBackend
from mozilla_django_oidc.views import OIDCAuthenticationCallbackView
from requests import RequestException

logger = logging.getLogger(__name__)
SIGNED_IN_AT = "signed_in_at"
GUEST = "guest"


class AdminOIDCBackend(OIDCAuthenticationBackend):
    """Only administrators get an account, so any signed-in user is one."""

    def get_userinfo(self, access_token, id_token, payload):
        claims = super().get_userinfo(access_token, id_token, payload)
        # OpenID Connect Core 5.3.2: both must describe the same account.
        if not payload.get("sub") or claims.get("sub") != payload["sub"]:
            raise SuspiciousOperation("userinfo and ID token have different subjects")
        return claims

    def verify_claims(self, claims):
        groups = claims.get("groups")
        allowed = bool(claims.get("preferred_username")
                       and isinstance(groups, list) and settings.OIDC_ADMIN_GROUP in groups)
        if not allowed:
            logger.warning("Sign-in refused for %r", claims.get("preferred_username"))
        return allowed

    def get_username(self, claims):
        return claims["preferred_username"]

    def filter_users_by_claims(self, claims):
        return self.UserModel.objects.filter(username__iexact=self.get_username(claims))

    def create_user(self, claims):
        # create_user leaves the password unusable: Authentik is the only way in.
        return self.UserModel.objects.create_user(self.get_username(claims), email=claims.get("email") or "")

    def update_user(self, user, claims):
        email = claims.get("email") or ""
        if user.email != email:
            user.email = email
            user.save(update_fields=["email"])
        return user

    def get_user(self, user_id):
        # The library keeps the sessions of a deactivated account.
        user = super().get_user(user_id)
        return user if user and user.is_active else None


class CallbackView(OIDCAuthenticationCallbackView):
    def get(self, request):
        try:
            return super().get(request)
        except RequestException as error:
            logger.warning("Authentik unavailable: %s", error)
            return self.login_failure()

    def login_success(self):
        response = super().login_success()
        self.request.session[SIGNED_IN_AT] = int(time.time())
        self.request.session.pop(GUEST, None)
        return response
