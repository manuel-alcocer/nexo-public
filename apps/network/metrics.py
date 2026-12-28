"""Traffic history and current state, read from Prometheus."""
import json
import logging
import math
import os
import threading
import time
from urllib.parse import urlencode
from urllib.request import urlopen

from . import inventory

PROMETHEUS = os.environ.get(
    "PROMETHEUS_URL", "http://kube-prometheus-stack-prometheus.monitoring.svc:9090"
).rstrip("/")
# Span and sample spacing in seconds. All spans share the same rate window.
RANGES = {"15m": (900, 15), "1h": (3600, 30), "6h": (21600, 180), "24h": (86400, 720)}

KUBE_HOSTS = ("orangepi5pro-01", "orangepi5plus-01", "ultron")
SYSTEM_HOSTS = (*KUBE_HOSTS, "odroid-hc4-01", "odroid-hc4-02")


def host_query(expression, field, hosts=SYSTEM_HOSTS):
    # Resolve exporter targets by hostname so a change of IP keeps the history.
    names = "|".join(hosts)
    info = (f'max by (instance, nodename) (node_uname_info{{job="node-exporter",'
            f'nodename=~"({names})([.].*)?"}})')
    joined = f'({expression}) * on(instance) group_left(nodename) {info}'
    return f'label_replace({joined}, "field", "{field}", "", "")'


def system_queries():
    idle = 'node_cpu_seconds_total{job="node-exporter",mode="idle"}'
    available = 'node_memory_MemAvailable_bytes{job="node-exporter"}'
    total = 'node_memory_MemTotal_bytes{job="node-exporter"}'
    router = '{job="mktxp",routerboard_name="mikrotik"}'
    return [
        host_query(f'100 * (1 - avg by (instance) (rate({idle}[5m]) and {idle}))', 'cpu'),
        host_query(f'100 * (1 - {available} / {total})', 'ram'),
        f'label_replace(max(mktxp_system_cpu_load{router}), "router_field", "cpu", "", "")',
        f'label_replace(max(100 * (1 - mktxp_system_free_memory{router} / mktxp_system_total_memory{router})), '
        '"router_field", "ram", "", "")',
    ]


DNS_COUNTERS = {
    "recursor": {"questions": "pdns_recursor_questions", "outgoing": "pdns_recursor_all_outqueries"},
    "auth": {"udp": "pdns_auth_udp_queries", "tcp": "pdns_auth_tcp_queries"},
}


def query():
    expressions = system_queries()
    for direction, network, router, http in (
        ("rx", "receive", "rx", "requests"),
        ("tx", "transmit", "tx", "responses"),
    ):
        sources = {
            "job": f'node_network_{network}_bytes_total{{job=~"vps1-node|smtp-vps-node",device="eth0"}}',
            "instance": f'node_network_{network}_bytes_total{{job="node-exporter",instance=~"odroid-hc4-0[12]",device="eth0"}}',
            "name": f'mktxp_interface_{router}_byte_total{{job="mktxp",routerboard_name="mikrotik",'
                    'name=~"wg-vps1|wg-smtp|wg-home|pppoe-movistar|ether2|ether4|ether5|bridge"}',
            "entrypoint": f'traefik_entrypoint_{http}_bytes_total{{job="traefik",'
                          'entrypoint=~"web(-vps|-ext)?|websecure(-vps|-ext)?"}',
            "namespace": f'container_network_{network}_bytes_total{{job="kubelet",namespace="mail",'
                         'pod="stalwart-0",interface="eth0"}',
            "pod": f'container_network_{network}_bytes_total{{job="kubelet",namespace=~"amule|arr-stack",'
                   'pod=~"(amule|qbittorrent)-.+",interface="tun0"}',
        }
        for label, selector in sources.items():
            # Exclude old series after a pod restart or a failed scrape.
            rates = f"sum by ({label}) (rate({selector}[5m]) and {selector}) * 8"
            expressions.append(f'label_replace({rates}, "direction", "{direction}", "", "")')
        # Physical ports only. In particular, Ultron also exposes the br1 bridge.
        ports = (f'node_network_{network}_bytes_total{{job="node-exporter",'
                 'device=~"eth0|enp2s0|enP4p65s0|enP3p49s0"}')
        traffic = f'sum by (instance) (rate({ports}[5m]) and {ports}) * 8'
        expressions.append(host_query(traffic, direction, KUBE_HOSTS))
        # On the NAS, an NFS write is inbound and a read is outbound.
        operation = "written" if direction == "rx" else "read"
        counter = f'node_nfsd_disk_bytes_{operation}_total{{job="node-exporter",instance=~"odroid-hc4-0[12]"}}'
        nfs = f'sum by (instance) (rate({counter}[5m]) and {counter}) * 8'
        expressions.append(f'label_replace({nfs}, "direction", "nfs-{direction}", "", "")')
    # Queries per second for each service, not bytes on the link between them.
    for service, counters in DNS_COUNTERS.items():
        for field, metric in counters.items():
            selector = f'{metric}{{job="powerdns-{service}",instance="odroid-hc4-02"}}'
            rate = f'sum by (job) (rate({selector}[5m]) and {selector})'
            expressions.append(f'label_replace({rate}, "dns", "{field}", "", "")')
    # Keep unit gauges separate from byte counters. Only totals leave Prometheus.
    for field, metric in (("clients", "halo_node_clients"), ("connected", "halo_node_mesh_up")):
        expressions.append(f'label_replace({inventory.halo_query(metric)}, "halo", "{field}", "", "")')
    # The upstream Tapo measures input to the UPS, including its own losses.
    power = 'home_kubernetes_input_watts{namespace="homelab-notify"}'
    expressions.append(f'label_replace(max({power} and (time() - timestamp({power}) < 90)), "meter", "watts", "", "")')
    # Home Assistant already applies the hourly tariff and the monthly reset.
    expressions.append(
        'max by (meter) (label_replace({namespace="homelab-notify",'
        '__name__=~"home_kubernetes_month_(watt_hours|euros|start_seconds)"}, '
        '"meter", "$1", "__name__", "home_kubernetes_month_(.*)"))'
    )
    # Do not keep showing the old WAN if the exporter stops reporting.
    expressions += [
        'max by (wan) (mikrotik_default_route_active and (time() - timestamp(mikrotik_default_route_active) < 75))',
        'max by (job) (wireguard_peer_latest_handshake_seconds{job=~"vps1-node|smtp-vps-node",peer="home-router"})',
        'max by (name) (mktxp_netwatch_status{job="mktxp",name="1.1.1.1"})',
        'max by (name) (mktxp_interface_status{job="mktxp",name="ether4"})',
    ]
    return " or ".join(expressions)


def normalize(rows, start, end, step):
    size = (end - start) // step + 1
    series = {}
    checks = {}
    energy = {}
    for row in rows:
        labels = row["metric"]
        if "meter" in labels:
            timestamp, sample = row["values"][-1]
            if timestamp == end and math.isfinite(float(sample)):
                energy[labels["meter"]] = float(sample)
            continue
        if "dns" in labels:
            key = labels["job"].removeprefix("powerdns-")
            field = labels["dns"]
            if field not in DNS_COUNTERS.get(key, {}):
                continue
        elif "nodename" in labels or "router_field" in labels:
            key = "bridge" if "router_field" in labels else labels["nodename"].split(".")[0]
            field = labels.get("router_field", labels.get("field"))
            if key not in (*SYSTEM_HOSTS, "bridge") or field not in ("rx", "tx", "cpu", "ram"):
                continue
        else:
            field = None
        if field is not None:
            values = series.setdefault(key, {}).setdefault(field, [None] * size)
            for timestamp, sample in row["values"]:
                index = int(timestamp - start) // step
                value = float(sample)
                if 0 <= index < size and math.isfinite(value) and value >= 0:
                    values[index] = round(min(value, 100) if field in ("cpu", "ram") else value, 3)
            continue
        if "halo" in labels:
            unit = inventory.HALO_UNITS.get(labels.get("name"))
            field = labels["halo"]
            if not unit or field not in ("clients", "connected"):
                continue
            values = series.setdefault("halo" + unit, {}).setdefault(field, [None] * size)
            for timestamp, sample in row["values"]:
                index = int(timestamp - start) // step
                value = float(sample)
                if (0 <= index < size and value.is_integer() and value >= 0
                        and (field != "connected" or value <= 1)):
                    values[index] = int(value)
            continue
        if "wan" in labels:
            key = "route-" + labels["wan"]
        else:
            key = next(labels[k] for k in ("job", "name", "entrypoint", "namespace", "pod", "instance") if k in labels)
        if "direction" not in labels:
            timestamp, sample = row["values"][-1]
            if timestamp == end and math.isfinite(float(sample)):
                checks[key] = int(float(sample))
            continue
        if "pod" in labels:
            key = key.split("-")[0]
        direction = labels["direction"]
        # Router TX is received by the ground-floor Halo or the LAN switch.
        if key in ("ether2", "ether5"):
            direction = "rx" if direction == "tx" else "tx"
        if direction.startswith("nfs-"):
            key = "nfs-" + key
            direction = direction[4:]
        data = series.setdefault(key, {})
        for lane in ("rx", "tx"):
            data.setdefault(lane, [None] * size)
        values = data[direction]
        for timestamp, sample in row["values"]:
            index = int(timestamp - start) // step
            value = float(sample)
            if 0 <= index < size and math.isfinite(value) and value >= 0:
                values[index] = (values[index] or 0) + round(value, 3)
    return {"start": start, "end": end, "step": step, "series": series, "checks": checks, "energy": energy}


def fetch(period, end):
    span, step = RANGES[period]
    start = end - span
    params = urlencode(dict(query=query(), start=start, end=end, step=step, timeout="8s"))
    with urlopen(f"{PROMETHEUS}/api/v1/query_range", data=params.encode(), timeout=10) as response:
        payload = json.load(response)
    if payload["status"] != "success":
        raise ValueError("Prometheus query failed")
    return normalize(payload["data"]["result"], start, end, step)


cache = {}
locks = {period: threading.Lock() for period in (*RANGES, "inventory")}


def snapshot(period):
    with locks[period]:
        end = int(time.time()) // 30 * 30
        if cache.get(period, (None,))[0] != end:
            try:
                payload = inventory.fetch(PROMETHEUS) if period == "inventory" else fetch(period, end)
                result = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()
                cache[period] = end, (200, result)
            except (OSError, ValueError, KeyError) as error:
                logging.warning("%s unavailable: %s", period, error)
                cache[period] = end, (503, b'{"error":"unavailable"}')
        return cache[period][1]
