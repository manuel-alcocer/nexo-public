"""DNS records: the rules for any server, and the internal PowerDNS. The public zones
are in henet.py. It can edit records, never create or delete zones."""
import ipaddress
import json
import logging
import os
import re
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)
URL = os.environ.get("PDNS_URL", "").rstrip("/")  # Empty: no internal DNS
SERVER = URL + "/api/v1/servers/localhost"
KEY = os.environ.get("PDNS_API_KEY", "")
TYPES = ("A", "AAAA", "CNAME", "TXT", "MX", "SRV", "PTR", "NS", "CAA")
ADDRESSES = ("A", "AAAA", "CNAME")
EDITABLE_KINDS = ("Native", "Master", "Primary", "Producer")
# Zones whose wildcard is a CNAME to this name are blocked domains: listed apart
# and read-only. Empty: none.
SINKHOLE = os.environ.get("DNS_SINKHOLE", "")
MAX_TTL = 7 * 24 * 3600
# external-dns keeps an ownership TXT record for each of its own
HERITAGE = "heritage=external-dns"
REGISTRY_PREFIX = re.compile(r"^(?:_extdns-)?(a|aaaa|cname|ns|mx|srv|txt|ptr)-")


class Refused(Exception):
    """A change that must not reach PowerDNS, or that it did not accept."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def call(path, method="GET", body=None):
    request = Request(SERVER + path, method=method,
                      data=None if body is None else json.dumps(body).encode(),
                      headers={"X-API-Key": KEY, "Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=8) as reply:
            content = reply.read()
            return json.loads(content) if content else None
    except HTTPError as error:
        with error:
            try:
                detail = json.load(error).get("error", "")
            except (ValueError, AttributeError):
                detail = ""
        if error.code == 404:
            raise Refused("La zona no existe en PowerDNS.", 404) from error
        if error.code in (400, 409, 422) and method != "GET":
            raise Refused(f"PowerDNS ha rechazado el cambio: {detail}", 409) from error
        logger.warning("PowerDNS answered %d: %s", error.code, detail)
    except (OSError, ValueError) as error:
        logger.warning("PowerDNS unavailable: %s", error)
    if method == "GET":
        raise Refused("Sin comunicación con PowerDNS.", 503)
    raise Refused("PowerDNS no ha confirmado el cambio. Actualiza la zona para ver su estado.", 503)


def blocks(name, kind, content, apex):
    return bool(SINKHOLE) and kind == "CNAME" and name == "*." + apex and content == SINKHOLE + "."


def zones():
    # One search instead of reading every zone
    matches = call(f"/search-data?q={quote(SINKHOLE)}*&max=10000&object_type=record") if SINKHOLE else []
    blocked = {row["zone"] for row in matches if blocks(row["name"], row["type"], row["content"], row["zone"])}
    found = sorted(call("/zones"), key=lambda zone: zone["name"])
    return {"zones": [{"name": zone["name"].rstrip("."), "editable": zone["kind"] in EDITABLE_KINDS}
                      for zone in found if zone["name"] not in blocked],
            "blocked": [zone["name"].rstrip(".") for zone in found if zone["name"] in blocked],
            "types": TYPES, "ttls": []}


def can_edit(data):
    return data["kind"] in EDITABLE_KINDS and not any(
        blocks(rrset["name"], rrset["type"], record["content"], data["name"])
        for rrset in data["rrsets"] for record in rrset["records"])


class PowerDNS:
    types = TYPES
    ttls = ()
    zones = staticmethod(zones)

    @staticmethod
    def load(name, fresh=False):  # Always fresh
        return call("/zones/" + quote(name + ".", safe=""))

    @staticmethod
    def save(apex, changes):
        call("/zones/" + quote(apex, safe=""), "PATCH", {"rrsets": changes})


INTERNAL = PowerDNS()


def registry_target(rrset, present):
    """The (name, type) that an ownership TXT record describes. The old format has no
    type: one record covers every address of that name."""
    label = REGISTRY_PREFIX.match(rrset["name"])
    if label and (target := (rrset["name"][label.end():], label[1].upper())) in present:
        return target
    return rrset["name"], None


def zone(name, server=INTERNAL, fresh=False):
    data = server.load(name, fresh)
    apex = data["name"]
    editable = can_edit(data)
    present = {(rrset["name"], rrset["type"]) for rrset in data["rrsets"]}
    owners = {}
    for rrset in data["rrsets"]:
        content = rrset["records"][0]["content"] if rrset["records"] else ""
        if rrset["type"] == "TXT" and HERITAGE in content:
            resource = re.search(r"external-dns/resource=([^,\"]+)", content)
            owners[registry_target(rrset, present)] = resource[1] if resource else ""
    records = []
    for rrset in data["rrsets"]:
        key = rrset["name"], rrset["type"]
        values = [{"content": record["content"], "disabled": record["disabled"]} for record in rrset["records"]]
        source, detail = "manual", ""
        if rrset["type"] == "TXT" and any(HERITAGE in value["content"] for value in values):
            source = "registry"
        elif rrset["type"] in ADDRESSES and (key in owners or (rrset["name"], None) in owners):
            source, detail = "kubernetes", owners.get(key, owners.get((rrset["name"], None), ""))
        elif any(comment.get("account") == "mikrotik" for comment in rrset.get("comments", [])):
            source = "dhcp"
        elif rrset.get("dynamic"):
            source = "dynamic"
        records.append({
            "name": rrset["name"].rstrip("."), "type": rrset["type"], "ttl": rrset["ttl"], "values": values,
            "source": source, "detail": detail,
            "editable": editable and source not in ("registry", "dynamic") and rrset["type"] in server.types
            and not (rrset["type"] == "NS" and rrset["name"] == apex)})
    # The apex first, then by the labels closest to it
    records.sort(key=lambda r: (r["name"] != apex.rstrip("."), r["name"].split(".")[::-1], r["type"]))
    return {"name": apex.rstrip("."), "editable": editable, "records": records}


def full_name(text, apex):
    """`text` as typed: @, a label relative to the zone, or a name that includes it."""
    name = str(text).strip().lower().rstrip(".")
    if name in ("", "@"):
        return apex
    if name + "." != apex and not (name + ".").endswith("." + apex):
        name += "." + apex.rstrip(".")
    labels = name.split(".")
    if len(name) > 253 or not all(re.fullmatch(r"\*|[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?", label) for label in labels) \
            or "*" in labels[1:]:
        raise Refused("El nombre no es válido.")
    return name + "."


def host(text, apex):
    # A name with dots is complete. A single label belongs to the zone.
    text = text.lower()
    if text.endswith(".") and len(text) > 1 and not re.search(r"\s|\.\.", text):
        return text
    if not re.fullmatch(r"@|[a-z0-9_-]+(\.[a-z0-9_-]+)*", text):
        raise Refused(f"«{text}» no es un nombre válido.")
    return text + "." if "." in text else full_name(text, apex)


def numbers(parts, limits):
    return all(part.isascii() and part.isdigit() and int(part) <= limit
               for part, limit in zip(parts, limits, strict=True))


def canonical(kind, text, apex):
    """The value the way PowerDNS stores it."""
    text = str(text).strip()
    if not text or re.search(r"[\x00-\x1f]", text):
        raise Refused("Falta un valor o contiene caracteres no válidos.")
    if kind in ("A", "AAAA"):
        try:
            return str((ipaddress.IPv4Address if kind == "A" else ipaddress.IPv6Address)(text))
        except ValueError:
            raise Refused(f"«{text}» no es una dirección IPv{4 if kind == 'A' else 6}.") from None
    if kind in ("CNAME", "ALIAS", "PTR", "NS"):
        return host(text, apex)
    parts = text.split()
    if kind == "MX":
        if len(parts) != 2 or not numbers(parts[:1], [65535]):
            raise Refused("Un MX se escribe como «10 correo.ejemplo.net».")
        return f"{int(parts[0])} {host(parts[1], apex)}"
    if kind == "SRV":
        if len(parts) != 4 or not numbers(parts[:3], [65535] * 3):
            raise Refused("Un SRV se escribe como «prioridad peso puerto destino».")
        return " ".join([str(int(part)) for part in parts[:3]] + ["." if parts[3] == "." else host(parts[3], apex)])
    if kind == "CAA":
        if not re.fullmatch(r'\d{1,3} [a-z0-9]+ "[^"]*"', text):
            raise Refused("Un CAA se escribe como «0 issue \"letsencrypt.org\"».")
        return text
    if re.fullmatch(r'"(?:[^"\\]|\\.)*"(?:\s+"(?:[^"\\]|\\.)*")*', text):
        return text
    # Each string of a TXT holds up to 255 bytes. Escapes would count as one.
    raw = text.encode()
    chunks = [raw[i:i + 255] for i in range(0, len(raw), 255)]
    return " ".join('"' + "".join(
        "\\" + chr(byte) if byte in b'"\\' else chr(byte) if 32 <= byte < 127 else f"\\{byte:03d}"
        for byte in chunk) + '"' for chunk in chunks)


def snapshot(rrset):
    return rrset["ttl"], sorted((record["content"], bool(record["disabled"])) for record in rrset["records"])


def change(zone_name, body, user, server=INTERNAL):
    """Create, replace or, without values, delete one record set. Returns the zone."""
    try:
        kind, previous, values = body["type"], body["previous"], body["values"]
        values = [(value["content"], value["disabled"] is True) for value in values]
        ttl = body["ttl"]
        expected = previous and (previous["ttl"], sorted(
            (value["content"], bool(value["disabled"])) for value in previous["values"]))
        typed = str(body["name"])
    except (KeyError, TypeError):
        raise Refused("La petición no es válida.") from None
    if kind not in server.types:
        raise Refused("ArenaScope no puede cambiar este tipo de registro.")
    if type(ttl) is not int or not 1 <= ttl <= MAX_TTL:
        raise Refused(f"El TTL debe estar entre 1 y {MAX_TTL} segundos.")
    if server.ttls and values and ttl not in server.ttls:
        raise Refused(f"he.net solo admite estos TTL: {', '.join(map(str, server.ttls))}.")
    data = server.load(zone_name, fresh=True)
    apex = data["name"]
    name = full_name(typed, apex)
    if not can_edit(data):
        raise Refused("Esta zona es una copia o un bloqueo y no se puede cambiar aquí.", 403)
    if kind == "NS" and name == apex:
        raise Refused("Los servidores de nombres de la zona no se cambian desde ArenaScope.", 403)
    rrsets = {(rrset["name"], rrset["type"]): rrset for rrset in data["rrsets"]}
    current = rrsets.get((name, kind))
    if current and any(HERITAGE in record["content"] for record in current["records"]):
        raise Refused("Este registro lo gestiona ExternalDNS.", 403)
    if current and current.get("dynamic"):
        raise Refused("Este registro es dinámico. Cámbialo en el panel de he.net.", 403)
    if current and not expected:
        raise Refused(f"Ya existe un registro {kind} con ese nombre. Edítalo para añadir valores.", 409)
    if expected and (not current or snapshot(current) != expected):
        raise Refused("El registro ha cambiado mientras lo editabas. Actualiza la zona.", 409)
    rrset = {"name": name, "type": kind, "changetype": "REPLACE", "ttl": ttl}
    changes = [rrset]
    if values:
        contents = {}
        for content, disabled in values:
            contents.setdefault(canonical(kind, content, apex), disabled)
        if kind in ("CNAME", "ALIAS") and len(contents) > 1:
            raise Refused(f"Un {kind} solo puede tener un destino.")
        rrset["records"] = [{"content": content, "disabled": disabled} for content, disabled in contents.items()]
    elif not current:
        raise Refused("Falta un valor.")
    else:
        changes[0] = {"name": name, "type": kind, "changetype": "DELETE"}
        # external-dns only adds and updates, so its ownership record would stay forever
        owned = [(name, kind)]
        if not any((name, other) in rrsets for other in ADDRESSES if other != kind):
            owned.append((name, None))
        for (other, other_type), item in rrsets.items():
            if (other_type == "TXT" and any(HERITAGE in record["content"] for record in item["records"])
                    and registry_target(item, set(rrsets)) in owned):
                changes.append({"name": other, "type": "TXT", "changetype": "DELETE"})
    logger.info("DNS %s %s %s %s by %r: %s -> %s", type(server).__name__, changes[0]["changetype"], name, kind, user,
                current and snapshot(current), rrset.get("records"))
    server.save(apex, changes)
