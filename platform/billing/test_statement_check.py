"""Exercise the actual operator command on synthetic provider and store snapshots."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from store_demo import Trial, USER
from storefront import Buyer


class StatementCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "trial.db"
        self.trial = Trial(self.db, lambda: datetime(2026, 12, 18, tzinfo=timezone.utc))
        self.document = {"format": "tt-vpn-synthetic-statement-v1", "complete_channels": ["web", "mini"],
                         "events": []}
        # Deliberately use the same raw charge ID in two different currencies.
        self.ref = "synthetic-cross-channel-charge"
        web = self.trial.store.create(Buyer("private_web"), "d30", "a" * 20, 0)
        record = {"id": self.ref, "order": web.id, "amount_minor": web.plan.amount_minor,
                  "currency": "RUB", "status": "succeeded", "merchant": "trial", "refunded": False}
        self.trial.store.web_receipt(self.ref, lambda _: record, "trial")
        self.trial.store.review_web_refund(self.ref, lambda _: {
            **record, "refunded": True, "refunded_amount_minor": web.plan.amount_minor}, "trial")
        mini = self.trial.store.create(Buyer("private_mini", USER), "d30", "b" * 20, 0)
        fields = {"invoice_payload": mini.id, "total_amount": mini.plan.amount_minor, "currency": "XTR"}
        self.trial.store.approve_stars({"id": "test", "from": {"id": USER}, **fields})
        self.trial.store.successful_stars({"from": {"id": USER}, "successful_payment": {
            **fields, "telegram_payment_charge_id": self.ref}})
        for t, kind in ((web, "charge"), (web, "refund"), (mini, "charge")):
            self.document["events"].append({"channel": t.buyer.channel, "kind": kind, "charge_id": self.ref,
                "order": t.id, "amount_minor": t.plan.amount_minor, "currency": t.plan.currency})

    def run_cli(self, code, *, raw=None, db=None):
        statement = self.root / "statement.json"
        statement.write_text(json.dumps(self.document) if raw is None else raw)
        before = hashlib.sha256(self.db.read_bytes()).digest()
        result = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("statement_check.py")),
                                 "--snapshot", str(db or self.db), "--statement", str(statement)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(before, hashlib.sha256(self.db.read_bytes()).digest())
        self.assertNotIn(self.ref, result.stdout + result.stderr)
        self.assertNotIn("private_", result.stdout + result.stderr)
        return json.loads(result.stdout) if result.stdout else None

    def test_exact_capture_and_refund_reported_separately_and_never_resolved(self):
        report = self.run_cli(0)
        self.assertTrue(report["consistent"])
        self.assertEqual(report["channels"]["mini"]["matched"], 1)
        self.assertEqual(report["channels"]["web"]["matched"], 2)
        self.assertEqual(report["manual_review_records"], 1)
        self.assertEqual(len(self.trial.store.review_queue()), 1)

    def test_missing_extra_and_mismatched_on_same_snapshot(self):
        rows = self.document["events"]
        del rows[1]  # The provider list omits a locally known refund.
        rows[0]["amount_minor"] += 1
        rows.append({**rows[1], "kind": "refund"})  # Simulate lost Stars refund notification.
        report = self.run_cli(1)
        self.assertFalse(report["consistent"])
        self.assertEqual(report["channels"]["web"]["different"], 1)
        self.assertEqual(report["channels"]["web"]["local_only"], 1)
        self.assertEqual(report["channels"]["mini"]["missing_local"], 1)
        self.assertEqual(report["statement_rows_to_check"], [1, 3])
        rows[0]["amount_minor"] -= 1
        rows[0]["order"] = "x" * 32
        self.assertEqual(self.run_cli(1)["channels"]["web"]["different"], 1)

    def test_bad_scope_duplicate_wrong_type_wrong_currency_and_missing_database(self):
        original = self.document["events"]
        for invalid in ([*original, original[0]], [{**original[0], "currency": "XTR"}],
                        [{**original[0], "amount_minor": True}], [{**original[0], "kind":"pending"}]):
            self.document["events"] = invalid
            self.run_cli(2)
        self.document["events"] = original
        self.document["complete_channels"] = ["web"]
        self.run_cli(2)
        self.document["complete_channels"] = ["web", "mini"]
        self.run_cli(2, raw='{"events":[],"events":[]}')
        missing = self.root / "missing.db"
        self.run_cli(2, db=missing)
        self.assertFalse(missing.exists())
