from django.http import HttpResponseRedirect
from django.urls import include, path
from django.utils.http import url_has_allowed_host_and_scheme


def enter(request):
    """Takes the place of Authentik."""
    request.session.flush()
    request.session["demo"] = True
    target = request.GET.get("next", "/")
    return HttpResponseRedirect(target if url_has_allowed_host_and_scheme(target, None) else "/")


urlpatterns = [
    path("oidc/authenticate/", enter, name="oidc_authentication_init"),
    path("", include("config.urls")),
]
