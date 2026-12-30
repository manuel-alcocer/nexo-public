"""Network map and WAN controls for administrators. Guests only see the topology.
Traffic data is open."""
import json
import logging
import os
import re
import time
from functools import wraps
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import dns, metrics, wan
from .auth import GUEST, SIGNED_IN_AT
from .henet import PUBLIC
from .inventory import for_guest

logger = logging.getLogger(__name__)
ASSETS = {"style.css": "text/css", "views.css": "text/css",
          "app.js": "text/javascript", "inventory.js": "text/javascript",
          "dns.css": "text/css", "dns.js": "text/javascript",
          "login.css": "text/css", "login.js": "text/javascript", "devices.svg": "image/svg+xml",
          "arenascope-logo.svg": "image/svg+xml", "arenascope-logo-light.svg": "image/svg+xml"}

# They describe the home network. The sign-in page needs the other files.
PRIVATE_ASSETS = ("app.js", "inventory.js")
ADMIN_ASSETS = ("dns.css", "dns.js")


def signed_in(request, max_age):
    return request.user.is_authenticated and (
        time.time() - request.session.get(SIGNED_IN_AT, 0) < max_age)


def is_guest(request):
    return not request.user.is_authenticated and request.session.get(GUEST, False)


def admin_required(max_age):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if signed_in(request, max_age):
                return view(request, *args, **kwargs)
            # A known browser goes straight to Authentik, a new one to the sign-in page.
            # The page's fetch sees an opaque redirect and navigates to a GET.
            login = reverse("oidc_authentication_init") if request.user.is_authenticated else "/login"
            return HttpResponseRedirect(login + "?" + urlencode({"next": request.get_full_path()}, safe="/"))
        return wrapped
    return decorator


def web_file(name):
    return HttpResponse((settings.WEB_DIR / name).read_bytes(),
                        content_type=ASSETS[name] + "; charset=utf-8")


def index(request, guest=False):
    return render(request, "index.html", {
        "guest": guest, "wan": wan.GATEWAY, "blocklist": dns.SINKHOLE,
        "internal_dns": dns.URL, "public_dns": os.environ.get("HENET_USERNAME")})


@require_GET
def health(request):
    return HttpResponse("ok", content_type="text/plain; charset=utf-8")


@require_GET
def asset(request, name):
    if name in PRIVATE_ASSETS and not (signed_in(request, settings.SIGN_IN_MAX_AGE) or is_guest(request)):
        return HttpResponse(status=401)
    if name in ADMIN_ASSETS and not signed_in(request, settings.SIGN_IN_MAX_AGE):
        return HttpResponse(status=401)
    return web_file(name)


@require_GET
def page(request):
    if is_guest(request):
        return index(request, guest=True)
    return admin_page(request)


@admin_required(settings.SIGN_IN_MAX_AGE)
def admin_page(request):
    return index(request)


@require_GET
def traffic(request, key):
    return snapshot(key)


@require_GET
def inventory(request):
    if is_guest(request):
        response = snapshot("inventory")
        if response.status_code != 200:
            return response
        # The page itself says which services are on the map
        keys = re.findall(r'data-service="([^"]+)"', (settings.WEB_DIR / "index.html").read_text())
        return JsonResponse(for_guest(json.loads(response.content), keys))
    if not signed_in(request, settings.SIGN_IN_MAX_AGE):
        # The page reloads and goes through the sign-in
        return JsonResponse({"error": "La sesión ha caducado."}, status=401)
    return snapshot("inventory")


def snapshot(key):
    status, body = metrics.snapshot(key)
    return HttpResponse(body, status=status, content_type="application/json; charset=utf-8")


@csrf_exempt
@require_http_methods(["GET", "POST"])
def public_dns_records(request, zone=None):
    return dns_records(request, zone, PUBLIC)


@csrf_exempt
@require_http_methods(["GET", "POST"])
def dns_records(request, zone=None, server=dns.INTERNAL):
    """GET lists the zones or the records of one. POST changes one record set."""
    writing = request.method == "POST"
    if not signed_in(request, settings.WAN_SIGN_IN_MAX_AGE if writing else settings.SIGN_IN_MAX_AGE):
        # The page keeps the form and goes through Authentik
        return JsonResponse({"error": "Vuelve a iniciar sesión para continuar."}, status=401)
    try:
        if writing:
            # The same protection as the WAN controls
            if (zone is None or request.headers.get("Origin") != settings.PUBLIC_ORIGIN
                    or request.headers.get("X-Nexo-Confirm") != "dns"):
                return JsonResponse({"error": "No se ha autorizado la acción."}, status=403)
            try:
                body = json.loads(request.body)
            except ValueError:
                raise dns.Refused("La petición no es válida.") from None
            dns.change(zone, body, request.user.get_username(), server)
            return JsonResponse({"saved": True})
        return JsonResponse(dns.zone(zone, server, "fresh" in request.GET) if zone else server.zones())
    except dns.Refused as error:
        return JsonResponse({"error": str(error)}, status=error.status)


@require_GET
def login(request):
    # mozilla-django-oidc only follows `next` within this host.
    query = urlencode({"next": request.GET.get("next", "/")})
    failed = "failed" in request.GET
    return render(request, "login.html", status=403 if failed else 200, context={
        "failed": failed, "login_url": reverse("oidc_authentication_init") + "?" + query})


@require_POST
def guest(request):
    # Also leaves an administrator account whose sign-in is too old
    logout(request)
    request.session[GUEST] = True
    return HttpResponseRedirect("/")


@require_GET
@admin_required(settings.WAN_SIGN_IN_MAX_AGE)
def wan_status(request):
    status, body = wan.request()
    return JsonResponse(body, status=status)


# Origin and a header naming the action protect the POST. Another site can send
# neither, as the header needs a CORS preflight that ArenaScope never grants.
@csrf_exempt
@require_http_methods(["GET", "POST"])
@admin_required(settings.WAN_SIGN_IN_MAX_AGE)
def wan_action(request, target, speed=False):
    if request.method == "GET":
        # Back from Authentik: the page reopens the confirmation. GET never acts.
        return index(request)
    action = "speed/" + target if speed else target
    if (request.headers.get("Origin") != settings.PUBLIC_ORIGIN
            or request.headers.get("X-Nexo-Confirm") != action):
        return JsonResponse({"error": "No se ha autorizado la acción."}, status=403)
    logger.info("WAN action %s by %r", action, request.user.get_username())
    status, body = wan.request(target, request.user.get_username(), **({"speed": True} if speed else {}))
    return JsonResponse(body, status=status)
