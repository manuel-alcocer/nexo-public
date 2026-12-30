"""HTTP behaviour: what is open, what needs an administrator, and the sign-in."""
import json
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.contrib.auth.models import User
from django.db import OperationalError
from django.test import Client, SimpleTestCase, TestCase, override_settings
from requests import ConnectionError

from apps.network.auth import GUEST, SIGNED_IN_AT

HOST = "nexo.example.com"
BACKEND = "apps.network.auth.AdminOIDCBackend."


class OpenTests(SimpleTestCase):
    """Nexo TV has no session. SimpleTestCase also forbids any query."""

    def setUp(self):
        self.client.defaults.update(HTTP_HOST=HOST, HTTP_X_FORWARDED_PROTO="https")

    def test_open_pages_and_headers(self):
        for path, kind in (("/style.css", "text/css"), ("/views.css", "text/css"),
                           ("/login", "text/html"), ("/login.css", "text/css"),
                           ("/login.js", "text/javascript"), ("/devices.svg", "image/svg+xml"),
                           ("/arenascope-logo.svg", "image/svg+xml"), ("/arenascope-logo-light.svg", "image/svg+xml"),
                           ("/healthz", "text/plain")):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertEqual(response["Content-Type"], kind + "; charset=utf-8")
            self.assertEqual(response["Cache-Control"], "no-store")
            self.assertEqual(response["X-Content-Type-Options"], "nosniff")
            self.assertIn("default-src 'self'", response["Content-Security-Policy"])
        for path in ("/manage.py", "/index.html", "/wan/other", "/wan/speed/other", "/api/traffic/2h"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    @patch("apps.network.metrics.snapshot", return_value=(200, b"{}"))
    def test_traffic_needs_no_session(self, snapshot):
        for key in ("15m", "1h", "6h", "24h"):
            response = self.client.get("/api/traffic/" + key)
            self.assertEqual((response.status_code, response.content), (200, b"{}"))
            snapshot.assert_called_with(key)
        snapshot.return_value = 503, b'{"error":"unavailable"}'
        self.assertEqual(self.client.get("/api/traffic/1h").status_code, 503)


@override_settings(OIDC_RP_CLIENT_ID="client", OIDC_RP_CLIENT_SECRET="secret")
class AdminTests(TestCase):
    def setUp(self):
        self.client.defaults.update(HTTP_HOST=HOST, HTTP_X_FORWARDED_PROTO="https")

    def sign_in(self, age=0):
        self.client.force_login(User.objects.get_or_create(username="ana")[0])
        session = self.client.session
        session[SIGNED_IN_AT] = int(time.time()) - age
        session.save()

    def test_brand_on_login_and_map(self):
        login = self.client.get("/login")
        self.client.post("/guest")
        guest = self.client.get("/")
        self.sign_in()
        for page in (login, guest, self.client.get("/")):
            self.assertContains(page, "<title>ArenaScope ·")
            self.assertContains(page, '<div class="brand">ArenaScope</div>')
            for logo in ("arenascope-logo.svg", "arenascope-logo-light.svg"):
                self.assertContains(page, f'rel="icon" href="/{logo}"')

    def test_optional_parts_are_hidden_until_configured(self):
        self.sign_in()
        with patch.dict("os.environ", HENET_USERNAME=""):
            page = self.client.get("/").content.decode()
        self.assertNotIn("data-wan", page)
        self.assertIn('data-view="dns" aria-pressed="false" hidden', page)
        with (patch("apps.network.wan.GATEWAY", "http://gateway"), patch("apps.network.dns.URL", "http://pdns"),
              patch.dict("os.environ", HENET_USERNAME="user")):
            page = self.client.get("/").content.decode()
        self.assertIn("data-wan", page)
        self.assertIn('data-dns="internal" aria-pressed="true">', page)
        self.assertIn('data-dns="public" aria-pressed="false">', page)
        self.assertIn('data-dns="blocked" aria-pressed="false" hidden', page)

    @patch("apps.network.metrics.snapshot", return_value=(200, b"{}"))
    def test_page_and_inventory_need_a_session(self, snapshot):
        self.assertRedirects(self.client.get("/"), "/login?next=/")
        self.assertEqual(self.client.get("/?vista=ingress")["Location"], "/login?next=/%3Fvista%3Dingress")
        private = ("/api/inventory", "/app.js", "/inventory.js")
        self.assertEqual([self.client.get(path).status_code for path in private], [401] * 3)
        snapshot.assert_not_called()
        self.sign_in()
        self.assertEqual([self.client.get(path).status_code for path in private[1:]], [200] * 2)
        self.assertContains(self.client.get("/?vista=ingress"), 'id="invState"')
        self.assertEqual(self.client.get("/api/inventory").status_code, 200)
        snapshot.assert_called_once_with("inventory")

    @patch("apps.network.wan.request")
    @patch("apps.network.metrics.snapshot")
    def test_guests_only_see_the_topology(self, snapshot, request):
        service = {"name": "jellyfin", "address": "10.0.0.1", "activeUsers": 2,
                   "urls": ["https://j64.example/", "https://other.example/"],
                   "endpoints": [{"pod": "one", "addresses": ["10.0.0.2"], "ready": True}]}
        snapshot.return_value = 200, json.dumps({
            "services": {"jellyfin/jellyfin": service, "home/secret": service},
            "routes": [{"name": "site"}], "mesh": {"1": {"clients": 2}}, "time": 60}).encode()
        self.assertEqual(self.client.get("/guest").status_code, 405)
        self.assertRedirects(self.client.post("/guest"), "/")
        page = self.client.get("/?vista=ingress")
        self.assertContains(page, "<body data-guest>")
        self.assertNotContains(page, "Conmutar a ZTE 5G")
        self.assertEqual([self.client.get(path).status_code for path in ("/app.js", "/inventory.js")], [200] * 2)
        self.assertEqual(self.client.get("/api/inventory").json(), {
            "services": {"jellyfin/jellyfin": {
                "endpoints": [{"ready": True}], "urls": ["https://j64.example/"], "activeUsers": 2}},
            "mesh": {"1": {"clients": 2}}, "time": 60})
        snapshot.return_value = 503, b'{"error":"unavailable"}'
        self.assertEqual(self.client.get("/api/inventory").status_code, 503)
        headers = {"Origin": "https://" + HOST, "X-Nexo-Confirm": "zte"}
        for response in (self.client.get("/wan/status"), self.client.get("/wan/zte"),
                         self.client.post("/wan/zte", headers=headers)):
            self.assertTrue(response["Location"].startswith("/login?next=/wan/"))
        request.assert_not_called()

    def test_guest_and_administrator_sessions_do_not_mix(self):
        self.client.post("/guest")
        state = self.start("/wan/zte")["state"]
        self.callback(state, {"preferred_username": "ana", "groups": ["authentik Admins"]})
        self.assertNotIn(GUEST, self.client.session)
        self.assertNotContains(self.client.get("/"), "data-guest")
        self.sign_in(age=25 * 3600)
        self.client.post("/guest")
        self.assertContains(self.client.get("/"), "data-guest")
        self.assertEqual(self.client.get("/wan/status")["Location"], "/login?next=/wan/status")

    def test_guest_button_carries_the_csrf_token(self):
        browser = Client(enforce_csrf_checks=True, HTTP_HOST=HOST, HTTP_X_FORWARDED_PROTO="https")
        origin = {"Origin": "https://" + HOST}
        self.assertEqual(browser.post("/guest", headers=origin).status_code, 403)
        token = browser.get("/login").context["csrf_token"]
        response = browser.post("/guest", {"csrfmiddlewaretoken": str(token)}, headers=origin)
        self.assertEqual(response["Location"], "/")

    @patch("apps.network.wan.request", return_value=(200, {}))
    @patch("apps.network.metrics.snapshot", return_value=(200, b"{}"))
    def test_old_sign_ins_go_through_authentik_again(self, snapshot, request):
        self.sign_in(age=2 * 3600)
        self.assertEqual(self.client.get("/").status_code, 200)
        for response in (self.client.get("/wan/zte"), self.client.post("/wan/zte")):
            self.assertEqual(response["Location"], "/oidc/authenticate/?next=/wan/zte")
        self.sign_in(age=25 * 3600)
        self.assertEqual(self.client.get("/")["Location"], "/oidc/authenticate/?next=/")
        self.assertEqual(self.client.get("/api/inventory").status_code, 401)
        snapshot.assert_not_called()
        request.assert_not_called()

    def start(self, path):
        """Follow the redirects as far as Authentik. Returns its parameters."""
        response = self.client.get(path)
        self.assertEqual(response["Location"], "/login?next=" + path)
        response = self.client.get(response["Location"])
        self.assertNotContains(response, 'role="alert"')
        response = self.client.get(response.context["login_url"])
        self.assertTrue(response["Location"].startswith(settings.OIDC_OP_AUTHORIZATION_ENDPOINT))
        return {key: value[0] for key, value in parse_qs(urlsplit(response["Location"]).query).items()}

    def callback(self, state, claims, sub="1"):
        with (patch(BACKEND + "get_token", return_value={"id_token": "i", "access_token": "a"}),
              patch(BACKEND + "verify_token", return_value={"sub": "1"}),
              patch("mozilla_django_oidc.auth.requests.get", **{
                  "return_value.headers": {"content-type": "application/json"},
                  "return_value.json.return_value": {"sub": sub, **claims}})):
            return self.client.get("/oidc/callback/", {"code": "c", "state": state})

    @patch("apps.network.wan.request", return_value=(200, {"active": "zte"}))
    def test_wan_needs_a_session(self, request):
        # Identity headers were trusted behind forward-auth. They mean nothing now.
        headers = {"X-Authentik-Username": "ana", "X-Authentik-Groups": "authentik Admins",
                   "Origin": "https://" + HOST, "X-Nexo-Confirm": "zte"}
        for path in ("/wan/status", "/wan/zte", "/wan/speed/zte"):
            self.assertEqual(self.client.get(path, headers=headers).status_code, 302)
        self.assertEqual(self.client.post("/wan/zte", headers=headers).status_code, 302)
        self.client.cookies[settings.SESSION_COOKIE_NAME] = "forgedcookievalue"
        self.assertEqual(self.client.post("/wan/zte", headers=headers).status_code, 302)
        request.assert_not_called()

    @patch("apps.network.wan.request", return_value=(200, {"active": "zte"}))
    def test_only_a_confirmed_post_acts(self, request):
        self.sign_in()
        self.assertContains(self.client.get("/wan/zte"), 'id="wanDialog"')
        self.assertContains(self.client.get("/wan/speed/zte"), 'id="testWan"')
        good = {"Origin": "https://" + HOST, "X-Nexo-Confirm": "zte"}
        for path, changes in (("zte", {"X-Nexo-Confirm": "speed/zte"}), ("zte", {"X-Nexo-Confirm": ""}),
                              ("zte", {"Origin": "https://other.invalid"}), ("zte", {"Origin": ""}),
                              ("mikrotik", {}), ("speed/zte", {}),
                              ("speed/zte", {"X-Nexo-Confirm": "speed/zte", "Origin": ""})):
            response = self.client.post("/wan/" + path, headers=good | changes)
            self.assertEqual(response.status_code, 403, (path, changes))
        self.assertEqual(self.client.post("/wan/other", headers=good).status_code, 404)
        request.assert_not_called()
        self.assertEqual(self.client.get("/wan/status").json(), {"active": "zte"})
        request.assert_called_once_with()
        self.assertEqual(self.client.post("/wan/zte", headers=good).json(), {"active": "zte"})
        request.assert_called_with("zte", "ana")
        for target in ("mikrotik", "zte"):
            action = "speed/" + target
            self.assertEqual(self.client.post(
                "/wan/" + action, headers=good | {"X-Nexo-Confirm": action}).status_code, 200)
            request.assert_called_with(target, "ana", speed=True)

    def test_sign_in_returns_to_the_dialog(self):
        params = self.start("/wan/speed/zte")
        self.assertEqual(params["redirect_uri"], f"https://{HOST}/oidc/callback/")
        self.assertEqual(params["code_challenge_method"], "S256")
        self.assertIn("nonce", params)
        claims = {"preferred_username": "ana", "email": "ana@example.org",
                  "groups": ["family", "authentik Admins"]}
        response = self.callback(params["state"], claims)
        self.assertRedirects(response, "/wan/speed/zte", fetch_redirect_response=False)
        cookie = response.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(cookie["secure"] and cookie["httponly"])
        self.assertEqual((cookie["samesite"], cookie["max-age"]), ("Lax", 7 * 24 * 3600))
        self.assertEqual(self.client.get("/wan/speed/zte").status_code, 200)
        user = User.objects.get()
        self.assertEqual((user.username, user.email, user.has_usable_password()), ("ana", "ana@example.org", False))
        # Signing in again reuses the account
        self.client.logout()
        self.callback(self.start("/wan/zte")["state"], {**claims, "email": "new@example.org"})
        self.assertEqual(User.objects.get().email, "new@example.org")
        User.objects.update(is_active=False)
        self.assertEqual(self.client.get("/wan/status").status_code, 302)

    @patch("apps.network.wan.request")
    def test_without_database(self, request):
        self.sign_in()
        with patch("django.contrib.sessions.backends.db.SessionStore.load", side_effect=OperationalError("down")):
            for response in (self.client.get("/"), self.client.get("/wan/status"), self.client.post("/wan/zte")):
                self.assertEqual(response.status_code, 503)
                self.assertIn("base de datos", response.json()["error"])
            self.assertEqual(self.client.get("/login").status_code, 200)
        request.assert_not_called()

    def test_refused_sign_ins(self):
        admin = {"preferred_username": "ana", "groups": ["authentik Admins"]}
        for claims, sub in (({**admin, "groups": ["family"]}, "1"), ({**admin, "groups": "authentik Admins"}, "1"),
                            ({"groups": admin["groups"]}, "1"), ({"preferred_username": "ana"}, "1"), (admin, "2")):
            state = self.start("/wan/zte")["state"]
            response = self.callback(state, claims, sub)
            self.assertRedirects(response, "/login?failed", status_code=302, target_status_code=403)
            self.assertEqual(self.client.get("/wan/status").status_code, 302)
        self.assertFalse(User.objects.exists())
        # A state that this browser never asked for
        self.start("/wan/zte")
        self.assertEqual(self.callback("unknown", admin).status_code, 400)

    def test_authentik_unavailable_and_foreign_next(self):
        state = self.start("/wan/zte")["state"]
        with patch(BACKEND + "get_token", side_effect=ConnectionError("down")):
            response = self.client.get("/oidc/callback/", {"code": "c", "state": state})
        self.assertEqual(response["Location"], "/login?failed")
        self.assertContains(self.client.get("/login?failed"), 'role="alert"', status_code=403)
        page = self.client.get("/login", {"next": '"><script>'})
        self.assertNotContains(page, '"><script>')
        self.client.get("/oidc/authenticate/", {"next": "https://other.invalid/"})
        self.assertNotIn("other.invalid", str(dict(self.client.session)))
