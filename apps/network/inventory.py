"""Read the service graph. Never return unfiltered Kubernetes objects."""
from collections import defaultdict
import json
import logging
import math
from pathlib import Path
import re
import ssl
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
RESOURCES = {
    "Service": "/api/v1/services",
    "EndpointSlice": "/apis/discovery.k8s.io/v1/endpointslices",
    "Ingress": "/apis/networking.k8s.io/v1/ingresses",
    "IngressRoute": "/apis/traefik.io/v1alpha1/ingressroutes",
    "IngressRouteTCP": "/apis/traefik.io/v1alpha1/ingressroutetcps",
    "IngressRouteUDP": "/apis/traefik.io/v1alpha1/ingressrouteudps",
}


def resources():
    ctx = ssl.create_default_context(cafile=str(ACCOUNT / "ca.crt"))
    token = (ACCOUNT / "token").read_text().strip()
    for kind, path in RESOURCES.items():
        cursor = ""
        while True:
            params = urlencode({"limit": 200, "continue": cursor})
            req = Request(f"https://kubernetes.default.svc{path}?{params}",
                          headers={"Authorization": f"Bearer {token}"})
            try:
                with urlopen(req, context=ctx, timeout=5) as response:
                    page = json.load(response)
            except HTTPError as error:
                error.close()
                if error.code == 404 and "traefik.io" in path:
                    break  # A cluster without the CRDs of Traefik
                raise
            for item in page["items"]:
                yield kind, item
            cursor = page["metadata"].get("continue")
            if not cursor:
                break


JELLYFIN = {
    "jellyfin-exporter-amd64": "jellyfin/jellyfin",
    "jellyfin-exporter-opi5": "jellyfin/jellyfin-opi5",
}


def jellyfin_query():
    # One series per session. Deduplicate inside Prometheus so only totals leave it.
    match = 'namespace="monitoring",instance=~"' + "|".join(JELLYFIN) + '"'
    sessions = f'jellyfin_user_active{{{match},user_id!=""}}'
    users = f'count by (instance) (group by (instance, user_id) ({sessions} == 1))'
    collector = f'jellyfin_scrape_collector_success{{{match},collector="users"}}'
    # Idle servers emit no session series. Only report zero after a healthy scrape.
    healthy = (f'max by (instance) ({collector} == 1 and (time() - timestamp({collector}) < 120) '
               f'and on(instance, pod) (jellyfin_up{{{match}}} == 1) '
               f'and on(instance, pod) (up{{{match}}} == 1))')
    return f'(({users} and {healthy}) or (0 * {healthy}))'


HALO_UNITS = {"Living room": "1", "Bedroom": "2", "Azotea": "3"}


def halo_query(metric="halo_node_clients"):
    # Join inside Prometheus. ArenaScope needs no hardware addresses or client records.
    match = 'job="halo-exporter",namespace="monitoring"'
    up = f'halo_up{{{match}}}'
    return (f'max by (name, parent_name, backhaul) ('
            f'{metric}{{{match}}} * on(instance, mac) group_left(name, parent_name, backhaul) '
            f'halo_node_info{{{match}}} and on(instance) '
            f'({up} == 1 and (time() - timestamp({up}) < 45)))')


def service_metrics(prometheus):
    expressions = []
    for direction, counter in (("rx", "requests"), ("tx", "responses")):
        metric = f'traefik_service_{counter}_bytes_total{{job="traefik",exported_service!=""}}'
        rate = f'sum by (exported_service) (rate({metric}[5m]) and {metric}) * 8'
        expressions.append(f'label_replace({rate},"direction","{direction}","","")')
    expressions.extend((jellyfin_query(), halo_query()))
    params = urlencode({"query": " or ".join(expressions), "timeout": "4s"})
    with urlopen(f"{prometheus}/api/v1/query?{params}", timeout=5) as response:
        rows = json.load(response)["data"]["result"]
    rates = defaultdict(dict)
    active = {}
    mesh = {}
    for row in rows:
        metric, value = row["metric"], float(row["value"][1])
        if not math.isfinite(value) or value < 0:
            continue
        if "exported_service" in metric:
            rates[metric["exported_service"]][metric["direction"]] = round(value, 3)
        elif (service := JELLYFIN.get(metric.get("instance"))) and value.is_integer():
            active[service] = int(value)
        elif (unit := HALO_UNITS.get(metric.get("name"))) and value.is_integer():
            mesh[unit] = {"clients": int(value), "parent": HALO_UNITS.get(metric.get("parent_name")),
                          "backhaul": metric.get("backhaul") if metric.get("backhaul") in ("wired", "wireless") else None}
    return rates, active, mesh


def web_url(kind, entries, tls, match, path):
    """Address of a rule that serves a whole site, or None."""
    if kind == "IngressRoute":
        host = re.fullmatch(r"Host\(`([^`]+)`\)", match)
        match = host[1] if host else ""
    # The home entry guard closes the -ext entry points to most sites.
    closed = bool(entries) and all(entry.endswith("-ext") for entry in entries)
    if (kind not in ("Ingress", "IngressRoute") or closed or path not in ("", "/")
            or not re.fullmatch(r"[A-Za-z0-9-]+([.][A-Za-z0-9-]+)+", match)):
        return None
    return ("https://" if tls else "http://") + match + "/"


def ingress(kind, meta, spec):
    ns = meta["namespace"]
    annotations = meta.get("annotations", {})
    prefix = "traefik.ingress.kubernetes.io/router."
    entries = spec.get("entryPoints") or []
    rules = []

    def add(match, service, middleware, path="", path_type=""):
        port = service.get("port")
        if isinstance(port, dict):
            port = port.get("name") or port.get("number")
        rules.append({"match": match, "path": path, "pathType": path_type,
                      "middleware": middleware, "port": port,
                      "kind": service.get("kind") or "Service", "name": service["name"],
                      "namespace": service.get("namespace") or ns})

    if kind == "Ingress":
        entries = [e.strip() for e in annotations.get(prefix + "entrypoints", "").split(",") if e.strip()]
        middleware = annotations.get(prefix + "middlewares", "")

        def backend(match, item, path="", path_type=""):
            add(match, item.get("service") or item["resource"], middleware, path, path_type)

        if "defaultBackend" in spec:
            backend("Por defecto", spec["defaultBackend"])
        for rule in spec.get("rules", []):
            for path in rule.get("http", {}).get("paths", []):
                backend(rule.get("host", "*"), path["backend"], path.get("path", "/"), path.get("pathType", ""))
    else:
        for route in spec.get("routes", []):
            middleware = ", ".join(m["name"] for m in route.get("middlewares", []))
            for svc in route.get("services", []) or [{"kind": "Traefik", "name": "Sin backend"}]:
                add(route.get("match", "*"), svc, middleware)
    tls = "tls" in spec or annotations.get(prefix + "tls") == "true"
    for rule in rules:
        rule["url"] = web_url(kind, entries, tls, rule["match"], rule["path"])
    return {"name": meta["name"], "namespace": ns, "kind": kind, "entries": entries,
            "tls": tls,
            "class": spec.get("ingressClassName") or annotations.get("kubernetes.io/ingress.class", "traefik"),
            "rules": rules}


def build(items, rates, active=None):
    services, routes = {}, []
    endpoints = defaultdict(list)
    for kind, item in items:
        meta = item["metadata"]
        ns = meta["namespace"]
        key = ns + "/" + meta["name"]
        if kind == "Service":
            spec = item["spec"]
            addresses = [a.get("ip") or a.get("hostname") for a in
                         item.get("status", {}).get("loadBalancer", {}).get("ingress", [])]
            services[key] = {"name": meta["name"], "namespace": ns, "type": spec["type"],
                             "address": spec.get("externalName") or spec.get("clusterIP", ""),
                             "external": addresses + spec.get("externalIPs", []),
                             "ports": [{k: p[k] for k in ("name", "port", "targetPort", "protocol", "nodePort") if k in p}
                                       for p in spec.get("ports", [])]}
        elif kind == "EndpointSlice":
            svc = meta.get("labels", {}).get("kubernetes.io/service-name")
            if not svc:
                continue
            ports = {p.get("name") or "": p.get("port") for p in item.get("ports") or []}
            for ep in item.get("endpoints") or []:
                ref = ep.get("targetRef", {})
                endpoints[ns + "/" + svc].append({
                    "pod": ref.get("name") if ref.get("kind") == "Pod" else None,
                    "addresses": ep.get("addresses", []), "node": ep.get("nodeName"),
                    "ready": ep.get("conditions", {}).get("ready"), "ports": ports})
        else:
            routes.append(ingress(kind, meta, item["spec"]))

    # Kubernetes labels use the backend port; CRD labels use the route and a hash.
    # Only associate unambiguous metrics. Never split one counter across paths.
    targets = defaultdict(set)
    urls = defaultdict(list)
    for route in routes:
        for rule in route["rules"]:
            key = rule["namespace"] + "/" + rule["name"]
            if rule["kind"] != "Service":
                continue
            if rule["url"] and rule["url"] not in urls[key]:
                urls[key].append(rule["url"])
            if route["kind"] == "Ingress":
                label = key.replace("/", "-") + "-" + str(rule["port"]) + "@kubernetes"
            else:
                label = route["namespace"] + "-" + route["name"] + "@kubernetescrd"
            targets[label].add(key)
    for key, svc in services.items():
        svc["endpoints"] = sorted(endpoints[key], key=lambda ep: ep["addresses"])
        svc["rates"] = {}
        # The map opens the first one. The sort is stable, so HTTPS only goes first.
        svc["urls"] = sorted(urls[key], key=lambda url: not url.startswith("https:"))
        if key in JELLYFIN.values():
            svc["activeUsers"] = (active or {}).get(key)
        if svc["type"] == "ExternalName":
            alias = re.fullmatch(r"([^.]+)\.([^.]+)\.svc(?:\.cluster\.local)?\.?", svc["address"])
            if alias:
                svc["alias"] = alias[2] + "/" + alias[1]
    for label, sample in rates.items():
        keyset = targets.get(re.sub(r"-[0-9a-f]{20}(?=@kubernetescrd$)", "", label), set())
        if len(keyset) == 1 and (key := next(iter(keyset))) in services:
            dest = services[key]["rates"]
            for direction, value in sample.items():
                dest[direction] = dest.get(direction, 0) + value
    return {"services": services, "routes": routes, "time": int(time.time())}


def for_guest(data, keys):
    """Only what the map draws: the mesh, and the state and link of the services on it."""
    services = {}
    for key in keys:
        if svc := data["services"].get(key):
            services[key] = {"endpoints": [{"ready": ep["ready"]} for ep in svc["endpoints"]],
                             "urls": svc["urls"][:1]}
            if "activeUsers" in svc:
                services[key]["activeUsers"] = svc["activeUsers"]
    return {"services": services, "mesh": data["mesh"], "time": data["time"]}


def fetch(prometheus):
    try:
        rates, active, mesh = service_metrics(prometheus)
    except (OSError, ValueError, KeyError) as error:
        logging.warning("Service metrics unavailable: %s", error)
        rates, active, mesh = {}, {}, {}
    return {**build(resources(), rates, active), "mesh": mesh}
