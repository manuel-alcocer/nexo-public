"""PowerDNS records: what the page sees and which changes reach the server."""
import json
import time
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase

from apps.network import dns
from apps.network.auth import SIGNED_IN_AT

HOST = "nexo.example.com"


def rrset(name, kind, *contents, ttl=300, account=None):
    return {"name": name, "type": kind, "ttl": ttl,
            "records": [{"content": content, "disabled": False} for content in contents],
            "comments": [{"content": "x", "account": account}] if account else []}


OWNER = '"heritage=external-dns,external-dns/owner=home,external-dns/resource=ingress/web/site"'
ZONE = {"name": "home.test.", "kind": "Native", "rrsets": [
    rrset("site.home.test.", "A", "192.0.2.1"),
    rrset("a-site.home.test.", "TXT", OWNER),
    rrset("old.home.test.", "A", "192.0.2.2"),
    rrset("old.home.test.", "TXT", OWNER),
    rrset("tv.home.test.", "A", "192.0.2.9", account="mikrotik"),
    rrset("nas.home.test.", "A", "192.0.2.4", "192.0.2.5"),
    rrset("home.test.", "NS", "ns1.home.test."),
    rrset("home.test.", "SOA", "ns1.home.test. admin.home.test. 1 2 3 4 5"),
]}


def body(name, kind, values, previous=None, ttl=300):
    return {"name": name, "type": kind, "ttl": ttl, "previous": previous,
            "values": [{"content": value, "disabled": False} for value in values]}


def seen(name, kind):
    return next(record for record in dns.zone("home.test")["records"] if (record["name"], record["type"]) == (name, kind))


class RecordTests(SimpleTestCase):
    def setUp(self):
        patcher = patch("apps.network.dns.call", side_effect=lambda path, method="GET", body=None: ZONE)
        self.call = patcher.start()
        self.addCleanup(patcher.stop)

    def sent(self):
        path, method, payload = self.call.call_args.args
        self.assertEqual((path, method), ("/zones/home.test.", "PATCH"))
        return payload["rrsets"]

    def test_sources_and_editable_records(self):
        records = dns.zone("home.test")["records"]
        self.assertEqual({(r["name"].removesuffix(".home.test"), r["type"]): (r["source"], r["editable"]) for r in records}, {
            ("home.test", "NS"): ("manual", False), ("home.test", "SOA"): ("manual", False),
            ("site", "A"): ("kubernetes", True), ("a-site", "TXT"): ("registry", False),
            ("old", "A"): ("kubernetes", True), ("old", "TXT"): ("registry", False),
            ("tv", "A"): ("dhcp", True), ("nas", "A"): ("manual", True)})
        self.assertEqual(records[0]["name"], "home.test")
        self.assertEqual(seen("site.home.test", "A")["detail"], "ingress/web/site")
        with patch.dict(ZONE, kind="Slave"):
            self.assertFalse(any(record["editable"] for record in dns.zone("home.test")["records"]))
            with self.assertRaises(dns.Refused):
                dns.change("home.test", body("new", "A", ["192.0.2.7"]), "ana")

    def test_without_a_blocklist_nothing_is_searched(self):
        self.call.side_effect = lambda path: [{"name": "home.test.", "kind": "Native"}]
        with patch("apps.network.dns.SINKHOLE", ""):
            self.assertEqual(dns.zones()["blocked"], [])
        self.call.assert_called_once_with("/zones")

    @patch("apps.network.dns.SINKHOLE", "blocked.test")
    def test_blocked_domains_are_apart_and_read_only(self):
        sinkhole = dns.SINKHOLE + "."
        def row(name, zone, kind="CNAME", content=sinkhole):
            return {"name": name, "type": kind, "content": content, "zone": zone}
        answers = {"/zones": [{"name": name, "kind": "Native"} for name in ("home.test.", "ads.test.")],
                   "/search-data": [row("*.ads.test.", "ads.test."), row("x.home.test.", "home.test."),
                                    row(sinkhole, "home.test.", "A", "192.0.2.1")]}
        self.call.side_effect = lambda path: answers[path.split("?")[0]]
        found = dns.zones()
        self.assertEqual((found["zones"], found["blocked"]), ([{"name": "home.test", "editable": True}], ["ads.test"]))
        self.call.side_effect = lambda path, *_: {"name": "ads.test.", "kind": "Native", "rrsets": [
            rrset("*.ads.test.", "CNAME", sinkhole), rrset("ads.test.", "A", "192.0.2.1")]}
        self.assertFalse(any(record["editable"] for record in dns.zone("ads.test")["records"]))
        with self.assertRaises(dns.Refused):
            dns.change("ads.test", body("new", "A", ["192.0.2.7"]), "ana")

    def test_create_edit_and_delete(self):
        dns.change("home.test", body("new", "A", ["192.0.2.7", "192.0.2.7"]), "ana")
        self.assertEqual(self.sent(), [{"name": "new.home.test.", "type": "A", "changetype": "REPLACE", "ttl": 300,
                                        "records": [{"content": "192.0.2.7", "disabled": False}]}])
        previous = seen("nas.home.test", "A")
        dns.change("home.test", body("nas.home.test", "A", ["192.0.2.4"], previous, 60), "ana")
        self.assertEqual((self.sent()[0]["ttl"], len(self.sent()[0]["records"])), (60, 1))
        dns.change("home.test", body("nas.home.test", "A", [], previous), "ana")
        self.assertEqual(self.sent(), [{"name": "nas.home.test.", "type": "A", "changetype": "DELETE"}])
        # The ownership record goes with it, in both naming formats
        for name, kind, owner in (("site", "A", "a-site"), ("old", "A", "old")):
            dns.change("home.test", body(name, kind, [], seen(name + ".home.test", kind)), "ana")
            self.assertEqual([(r["name"], r["type"], r["changetype"]) for r in self.sent()], [
                (name + ".home.test.", kind, "DELETE"), (owner + ".home.test.", "TXT", "DELETE")])

    def test_refused_changes(self):
        nas = seen("nas.home.test", "A")
        stale = {**nas, "values": nas["values"][:1]}
        self.call.reset_mock()
        for change in (body("nas", "A", ["192.0.2.7"]), body("nas", "A", ["192.0.2.7"], stale),
                       body("gone", "A", [], nas), body("new", "A", []), body("new", "A", ["300.1.1.1"]),
                       body("new", "A", ["192.0.2.7"], ttl=0), body("new", "A", ["192.0.2.7"], ttl=True),
                       body("bad name", "A", ["192.0.2.7"]), body("a.*", "A", ["192.0.2.7"]),
                       body("new", "SOA", ["x"]), body("@", "NS", ["other.test."]), body("a-site", "TXT", ["x"]),
                       body("new", "CNAME", ["a.test", "b.test"]), body("new", "MX", ["mail.test"]),
                       body("new", "TXT", ["a\nb"]), {"type": "A"}, [], None):
            with self.assertRaises(dns.Refused, msg=change):
                dns.change("home.test", change, "ana")
        self.assertFalse([call for call in self.call.call_args_list if "PATCH" in call.args])

    def test_canonical_values(self):
        for kind, typed, stored in (
                ("AAAA", "2001:DB8:0::1", "2001:db8::1"), ("CNAME", "NAS", "nas.home.test."), ("CNAME", "@", "home.test."),
                ("PTR", "tv.other.test", "tv.other.test."), ("MX", "10 mail.other.test", "10 mail.other.test."),
                ("SRV", "0 1 443 .", "0 1 443 ."), ("CAA", '0 issue "ca.test"', '0 issue "ca.test"'),
                ("TXT", 'v=spf1 "a" -all', '"v=spf1 \\"a\\" -all"'), ("TXT", '"one" "two"', '"one" "two"'),
                ("TXT", "ñ", '"\\195\\177"'), ("TXT", "a" * 256, '"' + "a" * 255 + '" "a"')):
            self.assertEqual(dns.canonical(kind, typed, "home.test."), stored)
        self.assertEqual(dns.full_name("*.Site.home.test.", "home.test."), "*.site.home.test.")
        self.assertEqual(dns.full_name("nothome.test", "home.test."), "nothome.test.home.test.")


class CallTests(SimpleTestCase):
    def test_errors_never_carry_the_key(self):
        def refuse(code, detail):
            return HTTPError("u", code, "m", {}, BytesIO(json.dumps({"error": detail}).encode()))
        with (patch("apps.network.dns.KEY", "private-key"), patch("apps.network.dns.SERVER", "http://pdns"),
              patch("apps.network.dns.urlopen") as urlopen):
            for error, method, status, text in (
                    (refuse(422, "conflicts with CNAME"), "PATCH", 409, "conflicts with CNAME"),
                    (refuse(404, "Not Found"), "GET", 404, "no existe"), (refuse(401, "no"), "GET", 503, "Sin comunicación"),
                    (URLError("down"), "GET", 503, "Sin comunicación"), (TimeoutError(), "PATCH", 503, "no ha confirmado")):
                urlopen.side_effect = error
                with self.assertRaises(dns.Refused) as raised:
                    dns.call("/zones", method, {} if method == "PATCH" else None)
                self.assertEqual(raised.exception.status, status)
                self.assertIn(text, str(raised.exception))
                self.assertNotIn("private-key", str(raised.exception))
            self.assertEqual(urlopen.call_args.args[0].get_header("X-api-key"), "private-key")


@patch("apps.network.dns.change")
@patch("apps.network.dns.zone", return_value={"name": "home.test"})
@patch.object(dns.INTERNAL, "zones", return_value={"zones": []}, create=True)
class AccessTests(TestCase):
    headers = {"Origin": "https://" + HOST, "X-Nexo-Confirm": "dns"}

    def setUp(self):
        self.client.defaults.update(HTTP_HOST=HOST, HTTP_X_FORWARDED_PROTO="https")

    def sign_in(self, age=0):
        self.client.force_login(User.objects.get_or_create(username="ana")[0])
        session = self.client.session
        session[SIGNED_IN_AT] = int(time.time()) - age
        session.save()

    def post(self, **headers):
        return self.client.post("/api/dns/home.test", {"type": "A"}, content_type="application/json",
                                headers=self.headers | headers).status_code

    def test_only_administrators(self, zones, zone, change):
        for guest in (False, True):
            if guest:
                self.client.post("/guest")
                self.assertNotContains(self.client.get("/"), "dns.js")
                self.assertNotContains(self.client.get("/"), "recordDialog")
            for path in ("/api/dns", "/api/dns/home.test", "/api/public-dns", "/api/public-dns/home.test",
                         "/dns.js", "/dns.css"):
                self.assertEqual(self.client.get(path).status_code, 401, path)
            self.assertEqual(self.post(), 401)
        self.sign_in(age=2 * 3600)
        self.assertEqual(self.client.get("/api/dns").json(), {"zones": []})
        self.assertEqual(self.client.get("/api/dns/home.test").json(), {"name": "home.test"})
        self.assertContains(self.client.get("/"), "dns.js")
        self.assertEqual(self.post(), 401)
        change.assert_not_called()

    def test_only_a_confirmed_post_changes(self, zones, zone, change):
        self.sign_in()
        self.assertEqual([self.post(Origin="https://other.invalid"), self.post(**{"X-Nexo-Confirm": "zte"})], [403] * 2)
        self.assertEqual(self.client.post("/api/dns", headers=self.headers).status_code, 403)
        self.assertEqual(self.client.post("/api/dns/home.test", "{", content_type="application/json",
                                          headers=self.headers).status_code, 400)
        change.assert_not_called()
        self.assertEqual(self.post(), 200)
        change.assert_called_once_with("home.test", {"type": "A"}, "ana", dns.INTERNAL)
        change.side_effect = dns.Refused("no", 409)
        self.assertEqual(self.post(), 409)
