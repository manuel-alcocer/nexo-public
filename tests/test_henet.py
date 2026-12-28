"""Public zones: a simulated he.net panel, with its forms and its quirks."""
from html import escape
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.test import SimpleTestCase

from apps.network import dns
from apps.network.henet import Panel

OWNER = '"heritage=external-dns,external-dns/owner=henet"'


class FakePanel(Panel):
    """Replaces the HTTP requests. Rows: id, name, type, ttl, priority, content, dynamic."""

    def __init__(self, zone="example.net", rows=()):
        super().__init__()
        self.zone = zone
        self.log = []
        self.logins = 0
        self.reads = 0
        self.expired = False
        self.refuse = ""
        self.table = []
        self.put(zone, "SOA", "ns1.he.net. hostmaster.he.net. 1 2 3 4 5")
        self.put(zone, "NS", "ns1.he.net")
        for row in rows:
            self.put(*row)

    def put(self, name, kind, content, ttl=300, priority="-", dynamic="0"):
        self.last = getattr(self, "last", 100) + 1
        self.table.append([str(self.last), name, kind, str(ttl), priority, content, dynamic])

    def values(self, name, kind):
        return [(row[4], row[5], row[3]) for row in self.table if row[1:3] == [name, kind]]

    def page(self, error=""):
        return f'<div id="dns_err">{error}</div><table>' + "".join(
            f'<tr class="dns_tr" id="{i}"><td>77</td><td>{i}</td><td>{name}</td>'
            f'<td><span class="rrlabel {kind}" data="{kind}">{kind}</span></td><td>{ttl}</td><td>{priority}</td>'
            f'<td data="{escape(content)}">{escape(content[:20])}...</td><td>{dynamic}</td><td></td><td></td></tr>'
            for i, name, kind, ttl, priority, content, dynamic in self.table) + "</table>"

    def serial(self, zone):
        return self.table[0][5].split()[2]

    def request(self, path, form=None):
        if form and "email" in form:
            self.logins += 1
            self.expired = False
        if path == "/":
            return "" if self.expired else f'<img onclick="delete_dom(this)" name="{self.zone}" value="77">'
        if self.expired:
            return "login form"
        if form is None:
            self.reads += 1
            assert parse_qs(urlsplit(path).query)["hosted_dns_zoneid"] == ["77"]
            return self.page()
        if self.refuse:
            return self.page(self.refuse)
        row = next((row for row in self.table if row[0] == form["hosted_dns_recordid"]), None)
        if "hosted_dns_delrecord" in form:
            self.log.append("delete")
            self.table.remove(row)
            return self.page()
        content = form.get("Content") or " ".join((form["Weight"], form["Port"], form["Target"]))
        if form["hosted_dns_editrecord"] == "Update":
            self.log.append("update")
            row[3:6] = form["TTL"], form["Priority"] or "-", content
        else:
            self.log.append("add")
            self.put(form["Name"], form["Type"], content, form["TTL"], form["Priority"] or "-")
        return self.page()


ROWS = (("example.net", "MX", "smtp.example.net", 3600, "10"), ("example.net", "MX", "mail.example.net", 3600, "20"),
        ("example.net", "ALIAS", "vps.example.net"), ("example.net", "TXT", '"v=spf1 mx -all"', 3600),
        ("home.example.net", "A", "192.0.2.1", 300, "-", "1"), ("_imaps._tcp.example.net", "SRV", "1 993 mail.example.net", 3600, "0"),
        ("site.k.example.net", "CNAME", "vps.example.net"), ("_extdns-cname-site.k.example.net", "TXT", OWNER))


class HeNetTests(SimpleTestCase):
    def setUp(self):
        self.panel = FakePanel(rows=ROWS)

    def seen(self, name, kind):
        return next(record for record in dns.zone("example.net", self.panel)["records"]
                    if (record["name"], record["type"]) == (name, kind))

    def change(self, name, kind, values, previous=None, ttl=300):
        self.panel.log.clear()
        dns.change("example.net", {"name": name, "type": kind, "ttl": ttl, "previous": previous,
                                   "values": [{"content": value, "disabled": False} for value in values]},
                   "ana", self.panel)
        return self.panel.log

    def test_reads_zones_and_records(self):
        self.assertEqual(self.panel.zones()["zones"], [{"name": "example.net", "editable": True}])
        records = {(r["name"], r["type"]): r for r in dns.zone("example.net", self.panel)["records"]}
        self.assertEqual([v["content"] for v in records["example.net", "MX"]["values"]],
                         ["10 smtp.example.net.", "20 mail.example.net."])
        self.assertEqual(records["_imaps._tcp.example.net", "SRV"]["values"][0]["content"], "0 1 993 mail.example.net.")
        self.assertEqual({key[0]: (r["source"], r["editable"]) for key, r in records.items() if "." in key[0][11:]}, {
            "home.example.net": ("dynamic", False), "_imaps._tcp.example.net": ("manual", True),
            "site.k.example.net": ("kubernetes", True), "_extdns-cname-site.k.example.net": ("registry", False)})
        self.assertFalse(records["example.net", "NS"]["editable"])
        with self.assertRaises(dns.Refused):
            self.panel.load("other.net")

    def test_changes_in_place_and_deletes_last(self):
        self.assertEqual(self.change("new", "TXT", ["hola"]), ["add"])
        self.assertEqual(self.panel.values("new.example.net", "TXT"), [("-", '"hola"', "300")])
        mx = self.seen("example.net", "MX")
        self.assertEqual(self.change("@", "MX", ["10 smtp.example.net.", "30 mail.example.net"], mx, 3600), ["update"])
        self.assertEqual(self.panel.values("example.net", "MX"),
                         [("10", "smtp.example.net", "3600"), ("30", "mail.example.net", "3600")])
        mx = self.seen("example.net", "MX")
        self.assertEqual(self.change("@", "MX", ["5 one.test"], mx, 3600), ["update", "delete"])
        srv = self.seen("_imaps._tcp.example.net", "SRV")
        self.assertEqual(self.change("_imaps._tcp", "SRV", ["0 1 993 mail.example.net."], srv, 900), ["update"])
        self.assertEqual(self.panel.values("_imaps._tcp.example.net", "SRV"), [("0", "1 993 mail.example.net", "900")])
        self.assertEqual(self.change("site.k", "CNAME", [], self.seen("site.k.example.net", "CNAME")), ["delete"] * 2)
        self.assertEqual(self.change("@", "ALIAS", ["b.test"], self.seen("example.net", "ALIAS")), ["update"])

    def test_refused_changes(self):
        for arguments in (("new", "A", ["192.0.2.7"], None, 301), ("home", "A", ["192.0.2.7"], {"ttl": 300, "values": [
                {"content": "192.0.2.1", "disabled": False}]}), ("new", "PTR", ["a.test"]), ("@", "ALIAS", ["a.test", "b.test"]),
                ("@", "NS", ["a.test"])):
            with self.assertRaises(dns.Refused, msg=arguments):
                self.change(*arguments)
            self.assertEqual(self.panel.log, [])
        self.panel.refuse = "Bad\n record"
        with self.assertRaisesMessage(dns.Refused, "he.net ha rechazado el cambio: Bad record"):
            self.change("new", "A", ["192.0.2.7"])
        self.panel.refuse = ""
        with patch.object(self.panel, "submit"), self.assertRaisesMessage(dns.Refused, "no muestra"):
            self.change("new", "A", ["192.0.2.7"])

    def test_expired_session_and_unknown_page(self):
        self.panel.zones()
        self.panel.expired = True
        self.panel.load("example.net", fresh=True)
        self.assertEqual(self.panel.logins, 2)
        self.panel.table.pop(0)  # Without the SOA the page may be incomplete
        with self.assertRaisesMessage(dns.Refused, "ha cambiado"):
            self.panel.load("example.net", fresh=True)

    def test_reads_again_only_when_the_serial_changes(self):
        def reads(action):
            before = self.panel.reads
            action()
            return self.panel.reads - before

        def load():
            self.panel.load("example.net")

        self.assertEqual([reads(load), reads(load)], [1, 0])
        self.panel.table[0][5] = "ns1.he.net. hostmaster.he.net. 2 2 3 4 5"
        self.assertEqual([reads(load), reads(load)], [1, 0])
        with patch.object(self.panel, "serial", return_value=None):
            self.assertEqual(reads(load), 1)
        with patch("apps.network.henet.MAX_AGE", -1):
            self.assertEqual(reads(load), 1)
        self.assertEqual(reads(lambda: self.panel.load("example.net", fresh=True)), 1)
        # A change reads before and after, and leaves the result
        self.assertEqual(reads(lambda: self.change("new", "A", ["192.0.2.7"])), 2)
        self.assertEqual(reads(load), 0)
        # After a failure nothing is known
        self.panel.refuse = "Bad record"
        with self.assertRaises(dns.Refused):
            self.change("other", "A", ["192.0.2.7"])
        self.panel.refuse = ""
        self.assertEqual(reads(load), 1)
