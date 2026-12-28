import json
import threading
import unittest
from unittest.mock import patch
from urllib.error import URLError
from urllib.request import urlopen

from apps.network import metrics


class TrafficTests(unittest.TestCase):
    def test_merge_rolling_pods_keep_missing_and_idle_distinct(self):
        rows = [
            {"metric": {"pod": "amule-old", "direction": "rx"}, "values": [[0, "0"], [30, "8"]]},
            {"metric": {"pod": "amule-new", "direction": "rx"}, "values": [[30, "4"], [60, "NaN"]]},
            {"metric": {"pod": "amule-new", "direction": "tx"}, "values": [[30, "+Inf"], [60, "1"]]},
            {"metric": {"name": "wg-home", "direction": "tx"}, "values": [[30, "0"]]},
        ]
        data = metrics.normalize(rows, 0, 60, 30)
        self.assertEqual(data["series"]["amule"], {"rx": [0, 12, None], "tx": [None, None, 1]})
        self.assertEqual(data["series"]["wg-home"]["tx"], [None, 0, None])
        json.dumps(data, allow_nan=False)

    def test_nas_interface_and_nfs_counters_are_separate(self):
        rows = [
            {"metric": {"instance": "odroid-hc4-01", "direction": direction}, "values": [[60, value]]}
            for direction, value in [("rx", "18"), ("nfs-rx", "4"), ("nfs-tx", "11")]
        ]
        series = metrics.normalize(rows, 60, 60, 30)["series"]
        self.assertEqual(series["odroid-hc4-01"], {"rx": [18], "tx": [None]})
        self.assertEqual(series["nfs-odroid-hc4-01"], {"rx": [4], "tx": [11]})

    def test_node_metrics_by_hostname_keep_gaps_and_bound_percentages(self):
        rows = [
            {"metric": {"nodename": "ultron.home", "field": "cpu"},
             "values": [[0, "0"], [30, "NaN"], [60, "100.01"]]},
            {"metric": {"nodename": "ultron", "field": "ram"},
             "values": [[0, "61.5"], [30, "+Inf"], [60, "-1"]]},
            {"metric": {"nodename": "ultron", "field": "rx"}, "values": [[60, "123456"]]},
            {"metric": {"nodename": "unknown", "field": "ram"}, "values": [[60, "30"]]},
        ]
        self.assertEqual(metrics.normalize(rows, 0, 60, 30)["series"], {
            "ultron": {"cpu": [0, None, 100], "ram": [61.5, None, None], "rx": [None, None, 123456]}
        })

    def test_nas_and_router_usage_share_their_network_history(self):
        rows = [
            {"metric": {"router_field": "cpu"}, "values": [[30, "2"]]},
            {"metric": {"nodename": "odroid-hc4-02", "field": "ram"}, "values": [[30, "41"]]},
            {"metric": {"name": "bridge", "direction": "rx"}, "values": [[30, "2700"]]},
            {"metric": {"instance": "odroid-hc4-02", "direction": "tx"}, "values": [[30, "800"]]},
        ]
        for order in (rows, reversed(rows)):
            series = metrics.normalize(order, 30, 30, 30)["series"]
            self.assertEqual(series["bridge"], {"cpu": [2], "rx": [2700], "tx": [None]})
            self.assertEqual(series["odroid-hc4-02"], {"ram": [41], "rx": [None], "tx": [800]})

    def test_halo_and_switch_use_the_lan_perspective(self):
        rows = [
            {"metric": {"name": name, "direction": direction}, "values": [[60, value]]}
            for name, direction, value in [("ether2", "rx", "20"), ("ether2", "tx", "30"),
                                          ("ether5", "tx", "40"), ("ether4", "rx", "50")]
        ]
        series = metrics.normalize(rows, 60, 60, 30)["series"]
        self.assertEqual(series["ether2"], {"rx": [30], "tx": [20]})
        self.assertEqual(series["ether5"], {"rx": [40], "tx": [None]})
        self.assertEqual(series["ether4"], {"rx": [50], "tx": [None]})

    def test_mesh_history_does_not_copy_the_switch_counters(self):
        rows = [
            {"metric": {"name": "Bedroom", "halo": "clients"}, "values": [[0, "0"], [60, "7"]]},
            {"metric": {"name": "Bedroom", "halo": "connected"}, "values": [[0, "0"], [30, "NaN"], [60, "1"]]},
            {"metric": {"name": "unknown", "halo": "clients"}, "values": [[60, "8"]]},
            {"metric": {"name": "ether5", "direction": "tx"}, "values": [[60, "4000"]]},
        ]
        series = metrics.normalize(rows, 0, 60, 30)["series"]
        self.assertEqual(series["halo2"], {"clients": [0, None, 7], "connected": [0, None, 1]})
        self.assertEqual(series["ether5"]["rx"][-1], 4000)
        self.assertEqual(set(series), {"halo2", "ether5"})

    def test_live_link_is_independent_of_active_route(self):
        rows = [
            {"metric": {"name": "ether4"}, "values": [[60, "1"]]},
            {"metric": {"wan": "ether4"}, "values": [[60, "0"]]},
            {"metric": {"wan": "pppoe-movistar"}, "values": [[30, "1"]]},
        ]
        checks = metrics.normalize(rows, 0, 60, 30)["checks"]
        self.assertEqual(checks, {"ether4": 1, "route-ether4": 0})

    def test_monthly_energy_keeps_euros_and_ignores_stale_data(self):
        rows = [
            {"metric": {"meter": "watt_hours"}, "values": [[30, "8"], [60, "26556"]]},
            {"metric": {"meter": "euros"}, "values": [[60, "7.1807"]]},
            {"metric": {"meter": "start_seconds"}, "values": [[30, "1234"]]},
        ]
        data = metrics.normalize(rows, 0, 60, 30)
        self.assertEqual(data["energy"], {"watt_hours": 26556, "euros": 7.1807})
        self.assertEqual(data["series"], {})

    def test_ups_power_does_not_depend_on_the_monthly_readings(self):
        for value in (0, 76.319):
            rows = [{"metric": {"meter": "watts"}, "values": [[60, str(value)]]}]
            self.assertEqual(metrics.normalize(rows, 0, 60, 30)["energy"], {"watts": value})
        rows = [
            {"metric": {"meter": "watts"}, "values": [[30, "61.2"]]},
            {"metric": {"meter": "watt_hours"}, "values": [[60, "26590"]]},
        ]
        self.assertEqual(metrics.normalize(rows, 0, 60, 30)["energy"], {"watt_hours": 26590})

    def test_powerdns_rates_are_separate_from_nas_traffic(self):
        rows = [
            {"metric": {"job": "powerdns-recursor", "dns": "questions"}, "values": [[0, "0.531"]]},
            {"metric": {"job": "powerdns-recursor", "dns": "outgoing"}, "values": [[30, "150"]]},
            {"metric": {"job": "powerdns-auth", "dns": "udp"}, "values": [[30, "0.115"]]},
            {"metric": {"job": "powerdns-auth", "dns": "tcp"}, "values": [[0, "NaN"], [30, "0"]]},
        ]
        self.assertEqual(metrics.normalize(rows, 0, 30, 30)["series"], {
            "recursor": {"questions": [0.531, None], "outgoing": [None, 150]},
            "auth": {"udp": [None, 0.115], "tcp": [None, 0]},
        })

    def test_only_latest_checks(self):
        rows = [
            {"metric": {"name": "ether4"}, "values": [[30, "1"]]},
            {"metric": {"name": "1.1.1.1"}, "values": [[60, "0"]]},
            {"metric": {"job": "smtp-vps-node"}, "values": [[60, "44"]]},
        ]
        self.assertEqual(metrics.normalize(rows, 0, 60, 30)["checks"],
                         {"1.1.1.1": 0, "smtp-vps-node": 44})

    @patch("apps.network.metrics.fetch")
    @patch("apps.network.metrics.time.time")
    def test_cache_scoped_by_period_and_expired_data_not_served(self, clock, fetch):
        self.addCleanup(metrics.cache.clear)
        clock.return_value = 120
        fetch.return_value = {"end": 120}
        self.assertEqual(metrics.snapshot("1h")[0], 200)
        clock.return_value = 145
        self.assertEqual(metrics.snapshot("1h")[0], 200)
        fetch.assert_called_once_with("1h", 120)
        metrics.snapshot("6h")
        self.assertEqual(fetch.call_count, 2)
        clock.return_value = 151
        fetch.side_effect = URLError("unavailable")
        with self.assertLogs(level="WARNING"):
            self.assertEqual(metrics.snapshot("1h")[0], 503)
        self.assertEqual(metrics.snapshot("1h")[0], 503)
        self.assertEqual(fetch.call_count, 3)
