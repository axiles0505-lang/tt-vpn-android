"""Reconcile synthetic repeat deliveries without calling a payment provider."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from sqlite_ledger import SQLiteLedger
from staging_restore import restored_copy
from store_demo import ACCOUNT, USER, Trial
from storefront import Buyer, Store


class ReceiptReview(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "review.db"
        self.now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        self.trial = Trial(self.path, lambda: self.now)
        self.store = self.trial.store
        self.web, self.mini = Buyer(ACCOUNT), Buyer(ACCOUNT, USER)

    def deliver(self, ticket, charge, store=None, **changes):
        def fixture(_):
            return {"id": charge, "order": ticket.id, "amount_minor": ticket.plan.amount_minor,
                    "currency": "RUB", "status": "succeeded", "refunded": False,
                    "merchant": "example", **changes}
        return (store or self.store).web_receipt(charge, fixture, "example")

    def test_late_web_charge_survives_restart_restore_and_clock_rollback(self):
        ticket = self.store.create(self.web, "d30", "a"*20, 0)
        self.now = ticket.until
        with self.assertRaises(ValueError):
            self.deliver(ticket, "late")
        entry, = self.store.review_queue()
        self.assertEqual((entry["channel"], entry["kind"], entry["credit"]),
                         ("web", "charge", "not_applied"))
        self.assertEqual(entry["received_at"], self.now.isoformat())
        self.now -= timedelta(seconds=1)
        with restored_copy(self.store.ledger) as copy:
            for db in (SQLiteLedger(self.path), copy):
                reopened = Store(db, lambda: self.now)
                with self.assertRaises(ValueError):
                    self.deliver(ticket, "late", reopened)
                self.assertEqual(reopened.review_queue(), [entry])
                self.assertEqual(reopened.summary(self.web)["state"], "none")
                self.assertEqual(db.pending_jobs(), [])

    def test_second_charge_concurrent_delivery_only_one_credit_and_one_review(self):
        ticket = self.store.create(self.web, "d30", "b"*20, 0)

        def result(charge):
            try:
                self.deliver(ticket, charge)
                return "recorded"
            except ValueError:
                return "review"

        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(result, ["first", "second"] * 4))
        self.assertEqual(results.count("recorded"), 4)
        self.assertEqual(results.count("review"), 4)
        self.assertEqual(len(self.store.ledger.pending_jobs()), 1)
        row, = self.store.review_queue()
        self.assertEqual(row["credit"], "other_charge_applied")
        self.assertEqual(self.trial.verify(), "confirmed")
        self.assertEqual(self.store.summary(self.mini)["revision"], 1)
        later = self.store.create(self.mini, "d90", "c"*20, 1)
        self.trial.begin(later)
        self.assertEqual(self.trial.verify(), "confirmed")
        after = self.store.summary(self.web)
        self.assertEqual(after["expires_at"], (self.now + timedelta(days=120)).isoformat())
        self.now += timedelta(minutes=5)
        self.assertEqual(sorted(map(result, ["first", "second"])), ["recorded", "review"])
        self.assertEqual(len(self.store.review_queue()), 1)
        self.assertEqual(self.store.review_queue()[0]["received_at"], row["received_at"])
        self.assertEqual(self.store.summary(self.web)["expires_at"], after["expires_at"])
        self.assertEqual(self.store.ledger.pending_jobs(), [])

    def test_inconsistent_refunded_amount_never_credits_or_enters_review(self):
        ticket = self.store.create(self.web, "d30", "d"*20, 0)
        for value in (1, -1, 29900, True, 0.0, False, None, "0"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.deliver(ticket, "conflict", refunded_amount_minor=value)
        self.assertEqual(self.store.review_queue(), [])
        self.assertEqual(self.store.summary(self.web)["state"], "none")
        self.assertEqual(self.deliver(ticket, "clean", refunded_amount_minor=0).revision, 1)

    def test_refused_review_write_can_be_replayed_without_access(self):
        ticket = self.store.create(self.web, "d30", "e"*20, 0)
        self.now = ticket.until
        with self.store.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER reject_review AFTER INSERT ON checkout_review
                          BEGIN SELECT RAISE(FAIL, 'fixture write failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.deliver(ticket, "delayed")
        self.assertEqual(self.store.review_queue(), [])
        with self.store.ledger.transaction() as db:
            db.execute("DROP TRIGGER reject_review")
        with self.assertRaises(ValueError):
            self.deliver(ticket, "delayed")
        self.assertEqual(len(self.store.review_queue()), 1)
        self.assertEqual(self.store.summary(self.web)["state"], "none")
        self.assertEqual(self.store.ledger.pending_jobs(), [])

    def test_mismatched_or_reused_identifiers_cannot_create_a_second_review(self):
        first = self.store.create(self.web, "d30", "f"*20, 0)
        self.now = first.until
        with self.assertRaises(ValueError):
            self.deliver(first, "late", amount_minor=1)
        self.assertEqual(self.store.review_queue(), [])
        with self.assertRaises(ValueError):
            self.deliver(first, "late")
        other = self.store.create(Buyer("synthetic-other"), "d30", "g"*20, 0)
        with self.assertRaises(ValueError):
            self.deliver(other, "late")
        self.assertIsNone(self.store.ledger.account_state(other.buyer.account))
        item, = self.store.review_queue()
        self.assertEqual(item["order"], first.id)

    def test_late_precheckout_cannot_auto_apply_an_already_held_stars_charge(self):
        ticket = self.store.create(self.mini, "d30", "h"*20, 0)
        fields = {"currency": "XTR", "total_amount": ticket.plan.amount_minor,
                  "invoice_payload": ticket.id}
        message = {"chat": {"type": "private", "id": USER}, "from": {"id": USER},
                   "successful_payment": {**fields, "telegram_payment_charge_id": "unapproved"}}
        raw = json.dumps({"update_id": 1, "message": message}).encode()
        self.assertEqual(self.trial.bot.handle(self.trial.delivery, raw)["state"], "review")
        self.store.approve_stars({"id": "later", "from": {"id": USER}, **fields})
        self.assertEqual(self.trial.bot.handle(self.trial.delivery, raw)["state"], "review")
        self.assertEqual(len(self.store.review_queue()), 1)
        self.assertEqual(self.store.summary(self.web)["state"], "none")
        self.assertEqual(self.store.ledger.pending_jobs(), [])

    def test_replaying_credited_stars_after_refund_does_not_add_charge_review(self):
        ticket = self.store.create(self.mini, "d30", "r"*20, 0)
        self.trial.begin(ticket)
        self.assertEqual(self.trial.verify(), "confirmed")
        payload = {"currency": "XTR", "total_amount": ticket.plan.amount_minor,
                   "invoice_payload": ticket.id, "telegram_payment_charge_id": ticket.id}

        def deliver(kind, update_id, charge=ticket.id):
            message = {"chat": {"type": "private", "id": USER}, "from": {"id": USER},
                       kind: {**payload, "telegram_payment_charge_id": charge}}
            raw = json.dumps({"update_id": update_id, "message": message}).encode()
            return self.trial.bot.handle(self.trial.delivery, raw)["state"]

        self.assertEqual(deliver("refunded_payment", 18), "review")
        refund, = self.store.review_queue()
        self.assertEqual((refund["kind"], refund["credit"]), ("refund", "applied"))
        later = self.store.create(self.web, "d90", "s"*20, 1)
        self.trial.begin(later)
        self.assertEqual(self.trial.verify(), "confirmed")
        before = self.store.summary(self.web)
        self.now += timedelta(minutes=15)
        with ThreadPoolExecutor(4) as pool:
            outcomes = list(pool.map(lambda i: deliver("successful_payment", i), range(19, 25)))
        self.assertEqual(outcomes, ["recorded"] * 6)
        self.assertEqual(deliver("refunded_payment", 25), "review")
        item, = self.store.review_queue()
        self.assertEqual((item["kind"], item["sequence"], item["received_at"],
                          item["credit"], item["account_revision"]),
                         ("refund", refund["sequence"], refund["received_at"], "applied", 2))
        self.assertEqual(self.store.summary(self.web)["expires_at"], before["expires_at"])
        self.assertEqual(self.store.summary(self.web)["revision"], 2)
        self.assertEqual(self.store.ledger.pending_jobs(), [])
        self.assertEqual(deliver("successful_payment", 26, "second-charge"), "review")
        self.assertEqual([r["credit"] for r in self.store.review_queue()],
                         ["applied", "other_charge_applied"])

    def test_credited_web_replay_leaves_refund_and_later_term_intact(self):
        ticket = self.store.create(self.web, "d30", "t"*20, 0)
        self.deliver(ticket, "credited")
        self.assertEqual(self.trial.verify(), "confirmed")
        refunded = {"id": "credited", "order": ticket.id, "amount_minor": ticket.plan.amount_minor,
                    "currency": "RUB", "status": "succeeded", "refunded": True,
                    "refunded_amount_minor": ticket.plan.amount_minor, "merchant": "example"}
        self.store.review_web_refund("credited", lambda _: refunded, "example")
        later = self.store.create(self.mini, "d90", "u"*20, 1)
        self.trial.begin(later)
        self.assertEqual(self.trial.verify(), "confirmed")
        before = self.store.summary(self.web)
        # A current refunded status still cannot be used as a receipt.
        with self.assertRaises(ValueError):
            self.store.web_receipt("credited", lambda _: refunded, "example")
        # A stale provider read of the original success is a no-op, not another credit.
        self.assertEqual(self.deliver(ticket, "credited").revision, 2)
        refund, = self.store.review_queue()
        self.assertEqual((refund["kind"], refund["credit"]), ("refund", "applied"))
        self.assertEqual(self.store.summary(self.web), before)
        self.assertEqual(self.store.ledger.pending_jobs(), [])

    def test_silent_hold_failure_cannot_report_a_completed_review(self):
        order = self.store.create(self.web, "d30", "j"*20, 0)
        self.now = order.until
        with self.store.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER skip_review BEFORE INSERT ON checkout_review
                          BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.deliver(order, "late")
        self.assertEqual(self.store.review_queue(), [])
        with self.store.ledger.transaction() as db:
            db.execute("DROP TRIGGER skip_review")
        for _ in range(2):
            with self.assertRaises(ValueError):
                self.deliver(order, "late")
        self.assertEqual(len(self.store.review_queue()), 1)
        self.assertEqual(self.store.ledger.pending_jobs(), [])

    def test_stars_approval_requires_persistent_precheckout(self):
        ticket = self.store.create(self.mini, "d30", "k"*20, 0)
        query = {"from": {"id": USER}, "id": "test", "currency": "XTR",
                 "total_amount": ticket.plan.amount_minor, "invoice_payload": ticket.id}
        raw = json.dumps({"update_id": 1, "pre_checkout_query": query}).encode()
        with self.store.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER skip_approval BEFORE UPDATE ON checkouts_v1
                          BEGIN SELECT RAISE(IGNORE); END""")
        self.assertFalse(self.trial.bot.handle(self.trial.delivery, raw)["ok"])
        with self.store.ledger.transaction() as db:
            db.execute("DROP TRIGGER skip_approval")
        self.assertTrue(self.trial.bot.handle(self.trial.delivery, raw)["ok"])
        self.assertEqual(self.store.summary(self.mini)["state"], "none")

    def test_restore_consistency_across_checkout_channels_and_review_queue(self):
        first = self.store.create(self.web, "d30", "l"*20, 0)
        self.deliver(first, "accepted")
        self.assertEqual(self.trial.verify(), "confirmed")
        with self.assertRaises(ValueError):
            self.deliver(first, "second")
        refund = {"merchant": "example", "status": "succeeded", "currency": "RUB",
                  "id": "accepted", "order": first.id, "amount_minor": first.plan.amount_minor,
                  "refunded": True, "refunded_amount_minor": first.plan.amount_minor}
        self.store.review_web_refund("accepted", lambda _: refund, "example")
        mini = self.store.create(self.mini, "d90", "m"*20, 1)
        self.trial.begin(mini)
        self.assertEqual(self.trial.verify(), "confirmed")
        other = self.store.create(Buyer("other-fixture"), "d30", "n"*20, 0)
        self.now = other.until
        with self.assertRaises(ValueError):
            self.deliver(other, "unapplied")
        before = self.store.summary(self.web)
        reviews = self.store.review_queue()
        self.assertEqual(len(reviews), 3)
        with restored_copy(self.store.ledger) as valid:
            reopened = Store(valid, lambda: self.now)
            self.assertEqual(reopened.summary(self.mini)["expires_at"], before["expires_at"])
            self.assertEqual(reopened.review_queue(), reviews)
            self.assertEqual(valid.pending_jobs(), [])

        # All of these mutations still satisfy SQLite's foreign keys.
        mutations = (
            "UPDATE checkouts_v1 SET account='swapped' WHERE tg_id IS NOT NULL",
            "UPDATE checkouts_v1 SET approval=NULL WHERE tg_id IS NOT NULL",
            "UPDATE checkouts_v1 SET approval='invalid id' WHERE tg_id IS NOT NULL",
            "UPDATE checkouts_v1 SET approval='wrong' WHERE account='other-fixture'",
            "UPDATE checkouts_v1 SET tg_id=NULL WHERE tg_id IS NOT NULL",
            "UPDATE checkouts_v1 SET revision=7 WHERE tg_id IS NOT NULL",
            "UPDATE checkouts_v1 SET revision=0 WHERE tg_id IS NOT NULL",
            "UPDATE checkouts_v1 SET until='invalid'",
            "UPDATE orders SET days=365 WHERE currency='XTR'",
            "UPDATE payments SET id='web:unexpected' WHERE currency='XTR'",
            "UPDATE payments SET id='web:unapplied' WHERE currency='RUB'",
            "UPDATE checkout_review SET kind='unknown'",
            "UPDATE checkout_review SET received='invalid'",
            "UPDATE checkout_review SET charge='mini:unapplied' WHERE charge='web:unapplied'",
            "UPDATE checkout_review SET charge='web:second' WHERE charge='web:unapplied'",
            "UPDATE checkout_review SET charge='web:accepted' WHERE charge='web:unapplied'",
            "DROP TABLE checkout_review",
        )
        for sql in mutations:
            with self.subTest(sql=sql), restored_copy(self.store.ledger) as broken:
                with broken.transaction() as db:
                    db.execute(sql)
                    self.assertIsNone(db.execute("PRAGMA foreign_key_check").fetchone())
                with self.assertRaises(ValueError):
                    with restored_copy(broken):
                        self.fail("An inconsistent checkout was exposed")
        self.assertEqual(self.store.summary(self.web), before)
        self.assertEqual(self.store.review_queue(), reviews)

    def test_restore_keeps_historical_prices_and_open_mini_checkout(self):
        order = self.store.create(self.web, "d30", "p"*20, 0)
        self.trial.begin(order)
        self.assertEqual(self.trial.verify(), "confirmed")
        opened = self.store.create(self.mini, "d90", "q"*20, 1)
        with self.store.ledger.transaction() as db:
            db.execute("UPDATE orders SET amount=19900 WHERE id=?", (order.id,))
            db.execute("UPDATE payments SET amount=19900 WHERE order_id=?", (order.id,))
        with restored_copy(self.store.ledger) as valid:
            reopened = Store(valid, lambda: self.now)
            self.assertEqual(reopened.create(self.mini, "d90", "q"*20, 1), opened)
            self.assertEqual(reopened.summary(self.web)["revision"], 1)
            self.assertEqual(valid.pending_jobs(), [])
            with valid.transaction() as db:
                self.assertEqual(db.execute("SELECT amount FROM payments").fetchone(), (19900,))
