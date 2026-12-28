from io import BytesIO
import json
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from apps.network.inventory import build, resources, service_metrics


def resource(kind, name, spec, ns="home"):
    return kind, {"metadata": {"namespace": ns, "name": name, "annotations": {
        "not-for-browser": "private-data",
        "traefik.ingress.kubernetes.io/router.entrypoints": "websecure, websecure-vps",
    }}, "spec": spec}


class InventoryTests(unittest.TestCase):
    @patch("apps.network.inventory.ACCOUNT", MagicMock())
    @patch("apps.network.inventory.ssl.create_default_context")
    @patch("apps.network.inventory.urlopen")
    def test_only_the_traefik_crds_may_be_missing(self, urlopen, _):
        def answer(missing):
            def reply(request, **_):
                if missing in request.full_url:
                    raise HTTPError(request.full_url, 404, "", {}, BytesIO())
                return BytesIO(b'{"items": [{}], "metadata": {}}')
            return reply

        urlopen.side_effect = answer("traefik.io")
        self.assertEqual([kind for kind, _ in resources()], ["Service", "EndpointSlice", "Ingress"])
        urlopen.side_effect = answer("ingresses")
        with self.assertRaises(HTTPError):
            list(resources())

    @patch("apps.network.inventory.urlopen")
    def test_jellyfin_counts_are_scoped_to_services(self, urlopen):
        rows = [
            {"metric": {"instance": "jellyfin-exporter-amd64"}, "value": [60, "2"]},
            {"metric": {"instance": "jellyfin-exporter-opi5"}, "value": [60, "0"]},
            {"metric": {"exported_service": "web", "direction": "rx"}, "value": [60, "120"]},
        ]
        urlopen.return_value = BytesIO(json.dumps({"data": {"result": rows}}).encode())
        rates, active, mesh = service_metrics("http://prometheus")
        self.assertEqual(mesh, {})
        self.assertEqual(rates, {"web": {"rx": 120}})
        items = [resource("Service", name, {"type": "ClusterIP"}, "jellyfin")
                 for name in ("jellyfin", "jellyfin-opi5", "other")]
        services = build(items, rates, active)["services"]
        self.assertEqual(services["jellyfin/jellyfin"]["activeUsers"], 2)
        self.assertEqual(services["jellyfin/jellyfin-opi5"]["activeUsers"], 0)
        self.assertNotIn("activeUsers", services["jellyfin/other"])
        missing = build(items, rates)["services"]
        self.assertIsNone(missing["jellyfin/jellyfin"]["activeUsers"])

    @patch("apps.network.inventory.urlopen")
    def test_halo_unit_totals_and_backhaul(self, urlopen):
        rows = [
            {"metric": {"name": "Living room"}, "value": [60, "2"]},
            {"metric": {"name": "Bedroom", "parent_name": "Living room", "backhaul": "wired"},
             "value": [60, "7"]},
            {"metric": {"name": "Azotea", "parent_name": "Bedroom", "backhaul": "wireless"},
             "value": [60, "0"]},
            {"metric": {"name": "unknown"}, "value": [60, "1"]},
        ]
        urlopen.return_value = BytesIO(json.dumps({"data": {"result": rows}}).encode())
        rates, active, mesh = service_metrics("http://prometheus")
        self.assertFalse(rates or active)
        self.assertEqual(mesh, {
            "1": {"clients": 2, "parent": None, "backhaul": None},
            "2": {"clients": 7, "parent": "1", "backhaul": "wired"},
            "3": {"clients": 0, "parent": "2", "backhaul": "wireless"},
        })

    def test_urls_of_whole_sites(self):
        def site(kind, name, host, entries, path="/", tls=True, service="web"):
            if kind == "Ingress":
                spec = {"rules": [{"host": host, "http": {"paths": [
                    {"path": path, "backend": {"service": {"name": service, "port": {"number": 80}}}}]}}]}
            else:
                spec = {"entryPoints": entries.split(","), "routes": [
                    {"match": host, "services": [{"name": service, "port": 80}]}]}
            return kind, {"metadata": {"namespace": "home", "name": name, "annotations": {
                "traefik.ingress.kubernetes.io/router.entrypoints": entries}},
                "spec": spec | ({"tls": {}} if tls else {})}

        data = build([
            resource("Service", "web", {"type": "ClusterIP"}), resource("Service", "none", {"type": "ClusterIP"}),
            site("Ingress", "plain", "plain.example", "web", tls=False),
            site("Ingress", "main", "a.example", "websecure,websecure-ext"),
            site("Ingress", "again", "a.example", "websecure"),
            site("IngressRoute", "crd", "Host(`b.example`)", "websecure-vps"),
            site("Ingress", "api", "a.example", "websecure", path="/api", service="none"),
            site("Ingress", "guarded", "c.example", "websecure-ext", service="none"),
            site("Ingress", "wildcard", "*.example", "websecure", service="none"),
            site("IngressRoute", "negated", "!Host(`d.example`)", "websecure", service="none"),
            site("IngressRouteTCP", "tcp", "HostSNI(`e.example`)", "websecure", service="none"),
        ], {})
        self.assertEqual(data["services"]["home/web"]["urls"],
                         ["https://a.example/", "https://b.example/", "http://plain.example/"])
        self.assertEqual(data["services"]["home/none"]["urls"], [])

    def test_all_services_endpoints_named_ports_and_rate(self):
        routes = [{"host": "app.example", "http": {"paths": [
            {"path": "/x", "pathType": "Prefix", "backend": {
                "service": {"name": "backend", "port": {"name": "http"}}}}]}}]
        items = [
            resource("Ingress", "site", {"rules": routes}),
            resource("Service", "backend", {"type": "ClusterIP", "ports": [
                {"name": "http", "port": 80, "targetPort": 8000}]}),
            resource("Service", "other", {"type": "ClusterIP"}),
            resource("Service", "alias", {"type": "ExternalName",
                                          "externalName": "backend.home.svc.cluster.local"}),
            ("EndpointSlice", {"metadata": {"namespace": "home", "name": "slice",
                "labels": {"kubernetes.io/service-name": "backend"}},
                "ports": [{"name": "http", "port": 8000}],
                "endpoints": [{"addresses": ["10.0.0.2"], "conditions": {"ready": False},
                               "targetRef": {"kind": "Pod", "name": "one"}}]}),
        ]
        data = build(items, {"home-backend-http@kubernetes": {"rx": 0, "tx": 16}})
        self.assertNotIn("private-data", json.dumps(data))
        self.assertEqual(len(data["services"]), 3)
        self.assertEqual(data["services"]["home/alias"]["alias"], "home/backend")
        service = data["services"]["home/backend"]
        self.assertEqual(service["rates"], {"rx": 0, "tx": 16})
        self.assertEqual(service["endpoints"][0]["ports"]["http"], 8000)
        self.assertFalse(service["endpoints"][0]["ready"])
        self.assertEqual(data["routes"][0]["entries"], ["websecure", "websecure-vps"])
        self.assertEqual(data["routes"][0]["rules"][0]["path"], "/x")

    def test_traefik_cross_namespace_and_ambiguous_rates(self):
        resources = [
            resource("Service", "app", {"type": "ClusterIP"}, "internal"),
            resource("IngressRouteTCP", "db", {"entryPoints": ["postgres"], "routes": [
                {"match": "HostSNI(`*`)", "services": [
                    {"name": "app", "namespace": "internal", "port": 5432}]}]}),
            resource("IngressRoute", "split", {"routes": [{"match": "Host(`x`)", "services": [
                {"name": "app", "namespace": "internal"}, {"name": "second"}]}]}),
        ]
        data = build(resources, {"home-split-12345678901234567890@kubernetescrd": {"tx": 100}})
        self.assertEqual(data["routes"][0]["rules"][0]["namespace"], "internal")
        self.assertEqual(len(data["routes"][1]["rules"]), 2)
        self.assertFalse(data["services"]["internal/app"]["rates"])
