"""Invented data with the structure that Prometheus, Kubernetes and the DNS servers give."""
import json
import math
import random
import time

from apps.network import dns, henet, inventory, metrics

MBPS = 1e6
# point: (received, sent) in bit/s
TRAFFIC = {
    "pppoe-movistar": (84 * MBPS, 21 * MBPS), "ether4": (9e3, 6e3), "ether2": (18 * MBPS, 3.1 * MBPS),
    "ether5": (61 * MBPS, 17 * MBPS), "bridge": (24 * MBPS, 88 * MBPS),
    "orangepi5pro-01": (7.2 * MBPS, 4.4 * MBPS), "orangepi5plus-01": (23 * MBPS, 12 * MBPS),
    "ultron": (46 * MBPS, 38 * MBPS), "odroid-hc4-01": (12 * MBPS, 41 * MBPS), "odroid-hc4-02": (3.3 * MBPS, 27 * MBPS),
    "nfs-odroid-hc4-01": (10 * MBPS, 36 * MBPS), "nfs-odroid-hc4-02": (1.1 * MBPS, 25 * MBPS),
    "vps1-node": (9.4 * MBPS, 8.8 * MBPS), "smtp-vps-node": (42e3, 35e3), "wg-vps1": (3.8 * MBPS, 1.9 * MBPS),
    "wg-smtp": (31e3, 26e3), "wg-home": (120e3, 940e3), "amule": (1.2 * MBPS, 0.8 * MBPS),
    "qbittorrent": (5.1 * MBPS, 6.3 * MBPS), "mail": (38e3, 29e3), "web": (4e3, 9e3), "websecure": (2.4 * MBPS, 19 * MBPS),
    "web-vps": (0, 0), "websecure-vps": (310e3, 5.2 * MBPS), "websecure-ext": (190e3, 8.6 * MBPS), "web-ext": (0, 0),
}
USAGE = {"orangepi5pro-01": (22, 61), "orangepi5plus-01": (34, 47), "ultron": (18, 58),
         "odroid-hc4-01": (12, 38), "odroid-hc4-02": (9, 44), "bridge": (15, 31)}


def wave(key, level, times, spread=0.45):
    """Smooth, and the same for the same moment."""
    seed = random.Random(key)
    phases = [(seed.uniform(300, 5000), seed.uniform(0, 6.3)) for _ in range(4)]
    return [round(level * max(0.03, 1 + spread * sum(math.sin(t / period + phase) for period, phase in phases) / 2), 3)
            for t in times]


def traffic(period):
    span, step = metrics.RANGES[period]
    end = int(time.time()) // 30 * 30
    times = range(end - span, end + 1, step)
    series = {key: {"rx": wave(key + "rx", rx, times), "tx": wave(key + "tx", tx, times)}
              for key, (rx, tx) in TRAFFIC.items()}
    for key, (cpu, ram) in USAGE.items():
        series[key] |= {"cpu": wave(key + "cpu", cpu, times), "ram": wave(key + "ram", ram, times, 0.03)}
    series["recursor"] = {"questions": wave("q", 14, times), "outgoing": wave("o", 5, times)}
    series["auth"] = {"udp": wave("u", 3, times), "tcp": wave("t", 0.2, times)}
    series["halo2"] = {"clients": [7] * len(times), "connected": [1] * len(times)}
    now = time.localtime(end)
    days = now.tm_mday - 1 + now.tm_hour / 24
    return {"start": times[0], "end": end, "step": step, "series": series,
            "checks": {"1.1.1.1": 1, "ether4": 1, "route-pppoe-movistar": int(WAN["active"] == "mikrotik"),
                       "route-ether4": int(WAN["active"] == "zte"), "route-other": 0, "vps1-node": end - 40, "smtp-vps-node": end - 65},
            "energy": {"watts": 74, "watt_hours": round(1776 * days), "euros": round(0.31 * days, 2),
                       "start_seconds": end - round(days * 86400)}}


# namespace/name: (port, host, entry points)
SITES = {
    "nextcloud/nextcloud": (8080, "cloud", "websecure,websecure-vps"), "mail/roundcube": (80, "webmail", "websecure"),
    "jellyfin/jellyfin": (8096, "jellyfin", "websecure,websecure-ext"),
    "jellyfin/jellyfin-opi5": (8096, "jellyfin-2", "websecure,websecure-ext"),
    "amule/amule": (4711, "amule", "websecure"), "arr-stack/qbittorrent": (8080, "torrents", "websecure"),
    "arr-stack/sonarr": (8989, "sonarr", "websecure"), "arr-stack/radarr": (7878, "radarr", "websecure"),
    "arr-stack/jellyseerr-jopi5": (5055, "requests", "websecure,websecure-vps"),
    "home-assistant/home-assistant": (8123, "home", "websecure"),
    "music-assistant/music-assistant": (8095, "music", "websecure"), "monitoring/grafana": (3000, "grafana", "websecure"),
    "monitoring/nexo": (8080, "nexo", "websecure"), "blog/ghost": (2368, "blog", "websecure,websecure-vps"),
    "mail/stalwart-mail": (25, None, ""), "mail/clamav": (3310, None, ""), "databases/postgresql": (5432, None, ""),
}


def objects():
    for number, (key, (port, host, entries)) in enumerate(SITES.items(), 10):
        namespace, name = key.split("/")
        meta = {"namespace": namespace, "name": name}
        yield "Service", {"metadata": meta, "spec": {
            "type": "ClusterIP", "clusterIP": f"10.96.0.{number}",
            "ports": [{"name": "main", "port": port, "targetPort": "main", "protocol": "TCP"}]}}
        yield "EndpointSlice", {"metadata": meta | {"labels": {"kubernetes.io/service-name": name}},
                                "ports": [{"name": "main", "port": port}],
                                "endpoints": [{"addresses": [f"10.244.0.{number}"], "nodeName": "ultron",
                                               "conditions": {"ready": True},
                                               "targetRef": {"kind": "Pod", "name": f"{name}-6d5f8c7b9-x{number}demo"}}]}
        if host:
            yield "Ingress", {"metadata": meta | {"annotations": {
                "traefik.ingress.kubernetes.io/router.entrypoints": entries}}, "spec": {
                "ingressClassName": "traefik", "tls": [{}], "rules": [{"host": f"{host}.example.com", "http": {"paths": [{
                    "path": "/", "pathType": "Prefix",
                    "backend": {"service": {"name": name, "port": {"name": "main"}}}}]}}]}}


def cluster():
    now = [int(time.time())]
    rates = {f"{key.replace('/', '-')}-main@kubernetes": {
        "rx": wave(key + "rx", 80e3, now)[0], "tx": wave(key + "tx", 1.4 * MBPS, now)[0]}
        for key, (_, host, _) in SITES.items() if host}
    return {**inventory.build(objects(), rates, {"jellyfin/jellyfin": 2, "jellyfin/jellyfin-opi5": 1}), "mesh": {
        "1": {"clients": 11, "parent": None, "backhaul": None}, "2": {"clients": 7, "parent": "1", "backhaul": "wired"},
        "3": {"clients": 4, "parent": "2", "backhaul": "wireless"}}}


def snapshot(key):
    return 200, json.dumps(cluster() if key == "inventory" else traffic(key)).encode()


WAN = {"active": "mikrotik"}


def wan(target=None, user="", *, speed=False):
    if speed:
        time.sleep(2)
        return 200, {"target": target, **({"down_mbps": 912.4, "latency_ms": 4} if target == "mikrotik"
                                          else {"down_mbps": 143.7, "latency_ms": 31})}
    if target:
        WAN["active"] = target
    return 200, {"active": WAN["active"], "preferred": WAN["active"], "available": ["mikrotik", "zte"]}


def record_set(zone, name, kind, ttl, *values, account=None):
    return {"name": f"{name}.{zone}." if name else f"{zone}.", "type": kind, "ttl": ttl,
            "records": [{"content": value, "disabled": False} for value in values],
            "comments": [{"content": "", "account": account}] if account else []}


def owned(zone, name, kind, value):
    """A record of ExternalDNS and the TXT that says so."""
    owner = f'"heritage=external-dns,external-dns/owner=home,external-dns/resource=ingress/demo/{name}"'
    return [record_set(zone, name, kind, 300, value), record_set(zone, f"{kind.lower()}-{name}", "TXT", 300, owner)]


class MemoryDNS:
    """Replaces a DNS server. The changes last until the demo stops."""

    def __init__(self, server, zones, blocked=()):
        self.types, self.ttls = server.types, server.ttls
        self.data = {name: {"name": name + ".", "kind": "Native", "rrsets": rrsets} for name, rrsets in zones.items()}
        self.blocked = list(blocked)

    def zones(self):
        return {"zones": [{"name": name, "editable": True} for name in sorted(self.data)],
                "blocked": self.blocked, "types": self.types, "ttls": self.ttls}

    def load(self, name, fresh=False):
        if name not in self.data:
            raise dns.Refused("La zona no existe.", 404)
        return self.data[name]

    def save(self, apex, changes):
        zone = self.data[apex.rstrip(".")]
        for change in changes:
            zone["rrsets"] = [rrset for rrset in zone["rrsets"]
                              if (rrset["name"], rrset["type"]) != (change["name"], change["type"])]
            if change.get("records"):
                zone["rrsets"].append(change)


HOME, LAN, REVERSE = "home.example.net", "lan.example.net", "2.0.192.in-addr.arpa"
INTERNAL = MemoryDNS(dns.INTERNAL, {
    HOME: [record_set(HOME, "", "NS", 3600, "ns1.example.net."), record_set(HOME, "nas-01", "A", 3600, "192.0.2.12"),
           record_set(HOME, "nas-02", "A", 3600, "192.0.2.13"), record_set(HOME, "nas-02", "AAAA", 3600, "2001:db8::13"),
           record_set(HOME, "files", "CNAME", 300, "nas-02.home.example.net."),
           record_set(HOME, "printer", "A", 3600, "192.0.2.40"),
           *owned(HOME, "cloud", "A", "192.0.2.210"), *owned(HOME, "grafana", "A", "192.0.2.210"),
           *owned(HOME, "jellyfin", "A", "192.0.2.210")],
    LAN: [record_set(LAN, "", "NS", 3600, "ns1.example.net."),
          *(record_set(LAN, name, "A", 60, f"192.0.2.{number}", account="mikrotik")
            for number, name in enumerate(("phone", "tv", "laptop", "vacuum"), 80))],
    REVERSE: [record_set(REVERSE, "", "NS", 3600, "ns1.example.net."),
              record_set(REVERSE, "12", "PTR", 3600, "nas-01.home.example.net.")],
}, [f"{name}.example" for name in ("ads", "analytics", "banners", "metrics", "pixel", "popups", "telemetry", "tracker")])

SITE, BLOG = "example.com", "example.org"
PUBLIC = MemoryDNS(henet.PUBLIC, {
    SITE: [record_set(SITE, "", "NS", 86400, *(f"ns{number}.he.net." for number in range(1, 6))),
           record_set(SITE, "", "ALIAS", 300, "vps.example.com."),
           record_set(SITE, "", "MX", 3600, "10 smtp.example.com.", "20 mail.example.com."),
           record_set(SITE, "", "TXT", 3600, '"v=spf1 mx ip4:198.51.100.25 -all"'),
           record_set(SITE, "_dmarc", "TXT", 3600, '"v=DMARC1; p=quarantine; rua=mailto:postmaster@example.com"'),
           record_set(SITE, "_imaps._tcp", "SRV", 3600, "0 1 993 mail.example.com."),
           record_set(SITE, "vps", "A", 3600, "198.51.100.10"), record_set(SITE, "smtp", "A", 3600, "198.51.100.25"),
           *owned(SITE, "cloud", "CNAME", "vps.example.com."), *owned(SITE, "requests", "CNAME", "vps.example.com.")],
    BLOG: [record_set(BLOG, "", "NS", 86400, "ns1.he.net."), record_set(BLOG, "", "ALIAS", 300, "vps.example.com."),
           record_set(BLOG, "www", "CNAME", 300, "example.org.")],
})
