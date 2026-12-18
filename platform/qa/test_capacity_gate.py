import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import capacity_gate as gate


def csv_rows(rows):
    return ",".join(gate.COLUMNS) + "\n" + "\n".join(",".join(map(str, row)) for row in rows)


def fixture():
    return [[node, "observed_joint_window", 1000, 300, 7143, 7143] for node in gate.NODES]


def run_cli(*args):
    return subprocess.run([sys.executable, str(Path(gate.__file__)), *args],
                          capture_output=True, text=True, check=False)


class CapacityGateTests(unittest.TestCase):
    def compute(self, rows, **policy):
        return gate.evaluate(gate.read_windows(io.StringIO(csv_rows(rows))), **policy)

    def test_plan_is_not_evidence(self):
        result = run_cli()
        self.assertEqual(result.returncode, 1)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["minimum_measured_mbps"], {"up": 7143, "down": 7143})
        self.assertEqual(payload["model_only"]["after_any_single_loss_mbps_each_direction"], 7500)
        self.assertTrue(payload["model_only"]["meets_arithmetic"])
        self.assertEqual(payload["verdict"], "INCOMPLETE")

    def test_observed_all_nodes_cli_at_threshold(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "sample.csv"
            path.write_text(csv_rows(fixture()), encoding="utf-8")
            result = run_cli(str(path))
        self.assertEqual(result.returncode, 0)
        r = json.loads(result.stdout)
        self.assertEqual(r["verdict"], "OBSERVED_AGGREGATE_FLOOR_MET")
        self.assertFalse(r["production_approved"])
        self.assertFalse(r["functional_failover_verified"])

    def test_one_missing_node(self):
        self.assertEqual(self.compute(fixture()[1:])["verdict"], "INCOMPLETE")

    def test_one_synthetic_row_disqualifies(self):
        rows = fixture()
        rows[0][1] = "synthetic"
        self.assertEqual(self.compute(rows)["outages"]["A"]["result"], "SYNTHETIC_NOT_EVIDENCE")
        self.assertEqual(self.compute(rows)["verdict"], "INCOMPLETE")

    def test_worst_case_differs_by_direction_and_handles_ties(self):
        rows = fixture()
        rows[0][4] = 7142
        rows[1][5] = rows[3][5] = 7000
        r = self.compute(rows)
        self.assertEqual(r["verdict"], "BELOW_REQUIREMENTS")
        self.assertEqual(r["worst_observed_margin_mbps"], {
            "down": {"margin": -1, "lost_nodes": ["A"]},
            "up": {"margin": -143, "lost_nodes": ["B", "D"]}})

    def test_duration_and_clients_required(self):
        rows = fixture()
        rows[2][2:4] = [999, 299]
        r = self.compute(rows)
        self.assertEqual(r["outages"]["C"]["reasons"], [
            "too_few_active_clients", "window_too_short"])
        self.assertEqual(r["verdict"], "BELOW_REQUIREMENTS")

    def test_asymmetric_targets_and_no_reserve(self):
        r = self.compute(fixture(), up_per_client=1, reserve=0)
        self.assertEqual(r["minimum_measured_mbps"], {"down": 5000, "up": 1000})

    def test_reject_quote_and_malformed_input(self):
        with self.assertRaises(ValueError):
            gate.read_windows(io.StringIO("port_mbps,transfer_tb\n2500,100\n"))
        for row in [["E", "observed_joint_window", 1000, 300, 7500, 7500],
                    ["B", "observed_joint_window", 1000, 300, "inf", 7500],
                    ["B", "observed_joint_window", 1000, 300, -10, 7500],
                    ["B", "provider_quote", 1000, 300, 7500, 7500],
                    ["B", "observed_joint_window", 1000, 300, 7500, 7500, "extra"],
                    ["B", "observed_joint_window", 1000, 300, 7500]]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.compute([row])
        with self.assertRaises(ValueError):
            self.compute(fixture() * 2)

    def test_bad_path_and_invalid_policy_cli(self):
        self.assertEqual(run_cli("/no-such-file/qa-evidence.csv").returncode, 2)
        self.assertEqual(run_cli("--reserve", "100").returncode, 2)
        self.assertEqual(run_cli("--clients", "0").returncode, 2)
