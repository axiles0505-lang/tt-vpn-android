"""Exit a disposable SQLite worker without unwinding its transaction.

All events and gateway responses are synthetic. No external transport runs.
"""
from datetime import datetime, timedelta, timezone
import multiprocessing
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from activation_queue import ActivationQueue
from remnawave_adapter import GatewayBinding
from renewal import Renewal
from sqlite_ledger import SQLiteLedger
from staging_restore import restored_copy
from storefront import Buyer, Store


START = datetime(2026, 12, 19, tzinfo=timezone.utc)
WEB, MINI = Buyer("sample"), Buyer("sample", 12345)
FIRST = START + timedelta(days=30)
SECOND = FIRST + timedelta(days=30)
BEFORE_COMMIT, AFTER_COMMIT = 71, 72


def _checkout(store, buyer, revision):
    ticket = store.create(buyer, "d30", f"fixture-request-{revision}", revision)
    if buyer.channel == "mini":
        store.approve_stars({"id": "test_query", "from": {"id": buyer.tg_id},
                             "invoice_payload": ticket.id, "currency": "XTR",
                             "total_amount": ticket.plan.amount_minor})
    return ticket


def _deliver(store, ticket):
    charge = f"synthetic-{ticket.revision}"
    if ticket.buyer.channel == "mini":
        return store.successful_stars({
            "from": {"id": ticket.buyer.tg_id},
            "successful_payment": {"telegram_payment_charge_id": charge,
                                   "invoice_payload": ticket.id, "currency": "XTR",
                                   "total_amount": ticket.plan.amount_minor}})

    def provider(_):
        return {"id": charge, "order": ticket.id, "amount_minor": ticket.plan.amount_minor,
                "currency": "RUB", "status": "succeeded", "refunded": False,
                "merchant": "example"}

    return store.web_receipt(charge, provider, "example")


def _panel(expiry):
    def read(path):
        if path != "/api/users/by-username/example":
            raise AssertionError("Unexpected gateway read")
        return {"response": {"username": "example", "id": 101, "status": "ACTIVE",
                             "expireAt": expiry.isoformat()}}
    return read


def _worker(path, ticket, activation, stop):
    if multiprocessing.parent_process() is None:
        raise RuntimeError("Only a disposable child may stop abruptly")
    ledger = SQLiteLedger(path)
    method = "_confirm_locked" if activation else "_apply_locked"
    write = getattr(ledger, method)

    def interrupt(*args):
        write(*args)
        # All rows changed, but SQLiteLedger.transaction has not committed.
        os._exit(BEFORE_COMMIT)

    if stop == BEFORE_COMMIT:
        setattr(ledger, method, interrupt)
    if activation:
        if ActivationQueue(ledger).verify_next(_panel(SECOND), lambda: START) != "confirmed":
            raise AssertionError("Worker never confirmed the renewal")
    else:
        _deliver(Store(ledger, lambda: START), ticket)
    # Commit completed. No acknowledgement reaches the event source.
    os._exit(AFTER_COMMIT)


class CrashRecoveryTest(unittest.TestCase):
    def exercise(self, path, buyer, activation, stop):
        ledger = SQLiteLedger(path)
        queue = ActivationQueue(ledger)
        queue.bind(GatewayBinding(WEB.account, 101, "example"))
        store = Store(ledger, lambda: START)
        other = MINI if buyer == WEB else WEB
        _deliver(store, _checkout(store, other, 0))
        self.assertEqual(queue.verify_next(_panel(FIRST), lambda: START), "confirmed")
        ticket = _checkout(store, buyer, 1)
        if activation:
            _deliver(store, ticket)

        child = multiprocessing.get_context("spawn").Process(
            target=_worker, args=(path, ticket, activation, stop))
        child.start()
        try:
            child.join(15)
            self.assertEqual(child.exitcode, stop)
        finally:
            if child.is_alive():
                child.kill()
                child.join()
            child.close()

        reopened = SQLiteLedger(path)
        credited = activation or stop == AFTER_COMMIT
        confirmed = activation and stop == AFTER_COMMIT
        pending = credited and not confirmed
        expected = Renewal(SECOND, pending, 2) if credited else Renewal(FIRST, False, 1)
        with restored_copy(reopened) as restored:
            for db in (reopened, restored):
                with self.subTest(restored=db is restored):
                    self.assertEqual(db.account_state(WEB.account), expected)
                    job = [(WEB.account, 2, SECOND)]
                    self.assertEqual(db.pending_jobs(), job if pending else [])
                    retry_store = Store(db, lambda: START)
                    self.assertEqual(_deliver(retry_store, ticket),
                                     Renewal(SECOND, not confirmed, 2))
                    self.assertEqual(db.pending_jobs(), [] if confirmed else job)
                    worker = ActivationQueue(db)
                    boundary = START + timedelta(seconds=90)
                    if activation and not confirmed and db is reopened:
                        # The original must honor the interrupted worker's lease.
                        self.assertIsNone(worker.claim(boundary - timedelta(microseconds=1)))
                    else:
                        # Recovery revokes outstanding leases on the copy only.
                        boundary = START
                    self.assertEqual(worker.verify_next(_panel(SECOND), lambda: boundary),
                                     "idle" if confirmed else "confirmed")
                    # A committed event may be redelivered after checkout expiry.
                    late = Store(db, lambda: ticket.until)
                    self.assertEqual(_deliver(late, ticket), Renewal(SECOND, False, 2))
                    self.assertEqual(retry_store.review_queue(), [])
                    self.assertEqual(db.pending_jobs(), [])
                    self.assertEqual(worker.verify_next(_panel(SECOND), lambda: ticket.until), "idle")
                    with db.transaction() as conn:
                        self.assertEqual(conn.execute("SELECT COUNT(*) FROM payments").fetchone(), (2,))
                        self.assertIsNone(conn.execute("SELECT 1 FROM activation_claims").fetchone())

    def test_interrupted_renewal_and_activation(self):
        for buyer in (WEB, MINI):
            for activation in (False, True):
                for stop in (BEFORE_COMMIT, AFTER_COMMIT):
                    with self.subTest(channel=buyer.channel, activation=activation, stop=stop):
                        with TemporaryDirectory() as folder:
                            self.exercise(Path(folder) / "sample.db", buyer, activation, stop)
