"""Public zones at he.net. It has no API: this reads and submits the pages of its panel."""
import http.cookiejar
import logging
import os
import re
import threading
import time
from collections import namedtuple
from html.parser import HTMLParser
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, build_opener

import dns.exception
import dns.message
import dns.query

from .dns import Refused

logger = logging.getLogger(__name__)
PANEL = os.environ.get("HENET_URL", "https://dns.he.net").rstrip("/")
NAMESERVER = "216.218.130.2"  # ns1.he.net
MAX_AGE = 600  # Of a zone whose serial has not changed, and of the list of zones
HOST_TYPES = ("CNAME", "ALIAS", "NS", "PTR", "MX", "SRV")
Row = namedtuple("Row", "id name type ttl content dynamic")


class ZonePage(HTMLParser):
    """The rows of the record table (class dns_tr*) and the error box."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.error = ""
        self.row = self.cell = None
        self.in_error = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "tr":
            self.row = None
            if (attrs.get("class") or "").startswith("dns_tr"):
                self.row = {"cells": [], "type": ""}
                self.rows.append(self.row)
        elif tag == "td" and self.row is not None:
            self.cell = {"text": "", "data": attrs.get("data")}
            self.row["cells"].append(self.cell)
        elif tag == "span" and self.row is not None and "rrlabel" in (attrs.get("class") or ""):
            self.row["type"] = attrs.get("data") or ""
        elif tag == "div" and attrs.get("id") == "dns_err":
            self.in_error = True

    def handle_endtag(self, tag):
        if tag == "td":
            self.cell = None
        elif tag == "tr":
            self.row = None
        elif tag == "div":
            self.in_error = False

    def handle_data(self, data):
        if self.cell is not None:
            self.cell["text"] += data
        elif self.in_error:
            self.error += data


def parse(html, zone):
    """The rows of a zone, or None unless the page is surely complete."""
    page = ZonePage()
    page.feed(html)
    rows = []
    for row in page.rows:
        # zone id, record id, name, type, ttl, priority, content, dynamic, ...
        text = [cell["text"].strip() for cell in row["cells"]]
        if len(text) < 8 or not row["type"] or not text[4].isdigit():
            return None
        content = row["cells"][6]["data"]  # The visible text is cut
        content = (text[6] if content is None else content).strip()
        if row["type"] in ("MX", "SRV"):
            content = f"{text[5]} {content}"
        if row["type"] in HOST_TYPES and not content.endswith("."):
            content += "."
        rows.append(Row(text[1], text[2].lower(), row["type"], int(text[4]), content, text[7] == "1"))
    return rows if any(row.type == "SOA" and row.name == zone for row in rows) else None


def same(kind, content):
    """To compare values: he.net may split a long TXT at other places."""
    return re.sub(r'"\s+"', "", content) if kind == "TXT" else content.lower()


class Panel:
    types = ("A", "AAAA", "CNAME", "ALIAS", "TXT", "MX", "SRV", "NS", "CAA")
    ttls = (300, 900, 1800, 3600, 7200, 14400, 28800, 43200, 86400, 172800)

    def __init__(self):
        self.opener = None
        self.ids = {}
        self.ids_time = 0
        self.cache = {}  # zone: (rows, time)
        # One session, and he.net keeps no order between two changes
        self.lock = threading.RLock()

    def request(self, path, form=None):
        try:
            with self.opener.open(PANEL + path, data=form and urlencode(form).encode(), timeout=20) as reply:
                return reply.read().decode("utf-8", "replace")
        except OSError as error:
            logger.warning("he.net unavailable: %s", error)
            if form and "hosted_dns_zoneid" in form:
                raise Refused("he.net no ha confirmado el cambio. Actualiza la zona para ver su estado.", 503) from error
            raise Refused("Sin comunicación con he.net.", 503) from error

    def read_ids(self, html):
        self.ids = {}
        for tag in re.findall(r"<img[^>]*delete_dom\(this\)[^>]*>", html):
            name, value = re.search(r'\bname="([^"]+)"', tag), re.search(r'\bvalue="(\d+)"', tag)
            if name and value:
                self.ids[name[1].lower()] = value[1]
        self.ids_time = time.monotonic()
        return self.ids

    def login(self):
        self.opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.request("/")  # Sets the cookie, without which the login is not kept
        home = self.request("/", {"email": os.environ.get("HENET_USERNAME", ""),
                                  "pass": os.environ.get("HENET_PASSWORD", ""), "submit": "Login!"})
        if not self.read_ids(home):
            self.opener = None
            logger.warning("he.net: sign-in refused, or an account without zones")
            raise Refused("he.net no ha aceptado el acceso o la cuenta no tiene zonas.", 503)

    def zones(self):
        with self.lock:
            recent = self.ids and time.monotonic() - self.ids_time < MAX_AGE
            if not self.opener or not (recent or self.read_ids(self.request("/"))):
                self.login()
            return {"zones": [{"name": name, "editable": True} for name in sorted(self.ids)],
                    "blocked": [], "types": self.types, "ttls": self.ttls}

    def rows(self, zone):
        for attempt in range(2):
            if not self.opener or attempt:  # The second time, the session had expired
                self.login()
            if zone not in self.ids:
                raise Refused("La zona no existe en he.net.", 404)
            rows = parse(self.request(
                f"/?hosted_dns_zoneid={self.ids[zone]}&menu=edit_zone&hosted_dns_editzone"), zone)
            if rows is not None:
                self.cache[zone] = rows, time.monotonic()
                return rows
        logger.error("he.net: the page of %s has an unknown layout", zone)
        raise Refused("La página de he.net ha cambiado y ArenaScope no puede leerla.", 503)

    def serial(self, zone):
        """The serial number that he.net publishes, or None."""
        try:
            reply = dns.query.udp(dns.message.make_query(zone, "SOA"), NAMESERVER, timeout=2)
            return str(reply.answer[0][0].serial)
        except (OSError, dns.exception.DNSException, IndexError, AttributeError) as error:
            logger.warning("he.net: no serial number for %s: %r", zone, error)
            return None

    def cached(self, zone):
        """The rows already read, while he.net publishes the serial number they came with."""
        rows, read = self.cache.get(zone, (None, 0))
        if rows is None or time.monotonic() - read > MAX_AGE:
            return None
        serial = next(row.content.split()[2] for row in rows if row.type == "SOA")
        return rows if self.serial(zone) == serial else None

    def load(self, zone, fresh=False):
        """The same structure as a PowerDNS zone. A change needs it fresh."""
        zone = zone.lower()
        rows = None if fresh else self.cached(zone)
        if rows is None:
            with self.lock:
                rows = self.rows(zone)
        rrsets = {}
        for row in rows:
            rrset = rrsets.setdefault((row.name, row.type), {
                "name": row.name + ".", "type": row.type, "ttl": row.ttl, "records": [], "dynamic": False})
            rrset["ttl"] = min(rrset["ttl"], row.ttl)
            rrset["dynamic"] |= row.dynamic
            rrset["records"].append({"content": row.content, "disabled": False})
        return {"name": zone + ".", "kind": "Native", "rrsets": list(rrsets.values())}

    def submit(self, form):
        page = ZonePage()
        page.feed(self.request("/index.cgi", form))
        if page.error.strip():
            raise Refused(f"he.net ha rechazado el cambio: {' '.join(page.error.split())}", 409)

    def write(self, zone, name, kind, ttl, content, record_id=""):
        """Add a record, or update the one with that id."""
        form = {"account": "", "menu": "edit_zone", "Type": kind, "hosted_dns_zoneid": self.ids[zone],
                "hosted_dns_recordid": record_id, "hosted_dns_editzone": "1", "Priority": "", "Name": name,
                "TTL": str(ttl),
                # With "Submit" it ignores the id and adds another record
                "hosted_dns_editrecord": "Update" if record_id else "Submit"}
        if kind in HOST_TYPES:
            content = content.rstrip(".")
        if kind in ("MX", "SRV"):
            form["Priority"], content = content.split(" ", 1)
        if kind == "SRV":
            form["Weight"], form["Port"], form["Target"] = content.split(" ")
        else:
            form["Content"] = content
        self.submit(form)

    def delete(self, zone, record_id):
        self.submit({"hosted_dns_zoneid": self.ids[zone], "hosted_dns_recordid": record_id, "menu": "edit_zone",
                     "hosted_dns_delconfirm": "delete", "hosted_dns_editzone": "1", "hosted_dns_delrecord": "1"})

    def save(self, zone, changes):
        """Every record is one request. Deletions go last, so that a failure in
        between leaves records too many rather than too few."""
        zone = zone.rstrip(".")
        with self.lock:
            # change() has just read it. A failure from here on leaves no cache
            rows, read = self.cache.pop(zone, (None, 0))
            if rows is None or time.monotonic() - read > 5:
                rows = self.rows(zone)
                del self.cache[zone]
            for change in changes:
                self.save_set(zone, rows, change)
            rows = self.rows(zone)
            for change in changes:
                self.verify(zone, rows, change)

    @staticmethod
    def split(rows, change):
        """Rows that stay, rows left over and values still missing."""
        kind = change["type"]
        missing = {same(kind, record["content"]): record["content"] for record in change.get("records", [])}
        extra = []
        for row in rows:
            if (row.name + ".", row.type) == (change["name"], kind) and not (
                    row.ttl == change.get("ttl") and missing.pop(same(kind, row.content), None)):
                extra.append(row)
        # A record that only changes its TTL is updated with its own value
        extra.sort(key=lambda row: same(kind, row.content) not in missing)
        first = [missing.pop(same(kind, row.content)) for row in extra if same(kind, row.content) in missing]
        return extra, first + list(missing.values())

    def save_set(self, zone, rows, change):
        extra, missing = self.split(rows, change)
        name, kind = change["name"].rstrip("."), change["type"]
        for index, content in enumerate(missing):
            self.write(zone, name, kind, change["ttl"], content, extra[index].id if index < len(extra) else "")
        for row in extra[len(missing):]:
            self.delete(zone, row.id)

    def verify(self, zone, rows, change):
        extra, missing = self.split(rows, change)
        if missing or extra:
            logger.error("he.net: %s %s has %d records missing and %d left over",
                         change["name"], change["type"], len(missing), len(extra))
            raise Refused("he.net no muestra el registro como se ha pedido. Actualiza la zona para ver su estado.", 502)


PUBLIC = Panel()
