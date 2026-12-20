"""Cross-channel checkout tests with a synthetic bot, bank and gateway."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from io import BytesIO
from itertools import permutations
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch
from urllib.parse import parse_qsl, urlencode
from wsgiref.simple_server import make_server

from device_sessions import DeviceSessions
from export_shop import export
from feed_pairing import FeedPairing
from gateway_catalog import Node, available, synthetic_feed
from mini_auth import MiniAuth
from sqlite_ledger import SQLiteLedger
from staging_check import QuietRequest
from staging_restore import restored_copy
from store_demo import Trial, USER, ACCOUNT, device_bridge
from storefront import Store, Buyer, stars_invoice

WEB = Buyer(ACCOUNT)
MINI = Buyer(ACCOUNT, USER)
START = datetime(2026, 12, 17, 8, 0, tzinfo=timezone.utc)


class Trials(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = START
        self.path = Path(tmp.name) / "trial.db"
        self.trial = Trial(self.path, lambda: self.now)
        self.store = self.trial.store

    def test_device_port_is_limited_to_native_feed_and_exchange(self):
        with device_bridge(self.trial):
            for path, headers in (("/sample/session", {}), ("/v1/me/checkout", {}),
                                  ("/v1/me/pair", {}), ("/v1/me/feed?x=1", {}),
                                  ("/v1/me/feed", {"Origin": "http://127.0.0.1:38740"})):
                with self.subTest(path=path):
                    conn = HTTPConnection("127.0.0.1", 38740, timeout=3)
                    try:
                        conn.request("GET", path, headers=headers)
                        self.assertEqual(conn.getresponse().status, 403)
                    finally:
                        conn.close()

    def test_trial_is_local_only_and_labeled_demo(self):
        def request(path, **extra):
            result = []
            env = {"PATH_INFO": path, "REQUEST_METHOD": "GET", "SERVER_PORT": "38800",
                   "HTTP_HOST": "127.0.0.1:38800", "REMOTE_ADDR": "127.0.0.1", **extra}
            data = b"".join(self.trial(env, lambda status, headers: result.append(
                (int(status[:3]), dict(headers)))))
            status, headers = result[0]
            self.assertEqual(headers["X-TT-VPN-Mode"], "demo")
            self.assertIn("noindex", headers["X-Robots-Tag"])
            return status, data

        for path in ("/", "/mini"):
            status, data = request(path)
            self.assertEqual(status, 200)
            self.assertIn("Тестовый заказ. Списаний нет.".encode(), data)
        for extra in ({"REMOTE_ADDR": "192.0.2.1"}, {"HTTP_FORWARDED": ""},
                      {"HTTP_X_FORWARDED_PROTO": "https"}, {"HTTP_VIA": "test"},
                      {"HTTP_X_REAL_IP": "192.0.2.1"}, {"HTTP_HOST": "shop.invalid"}):
            with self.subTest(extra=extra):
                self.assertEqual(request("/mini", **extra)[0], 403)

    def buy(self, buyer=WEB, code="d30", req="a"*20, revision=0):
        ticket = self.store.create(buyer, code, req, revision)
        self.trial.begin(ticket)
        return ticket

    def bot(self, message):
        event = {"message": {"chat": {"type": "private", "id": USER},
                             "from": {"id": USER}, **message}, "update_id": 123}
        return self.trial.bot.handle(self.trial.delivery, json.dumps(event).encode())

    def test_bot_rejects_untrusted_or_invalid_updates_and_has_private_support(self):
        for bad in [None, "bad", "х", self.trial.delivery + "x"]:
            with self.assertRaises(PermissionError):
                self.trial.bot.handle(bad, b"{}")
        self.assertIn("web_app", str(self.bot({"text": "/start"})))
        self.assertEqual(self.bot({"text": "/paysupport"})["method"], "sendMessage")
        self.assertEqual(self.bot({"chat": {"type":"group"}, "text":"/paysupport"})["state"], "ignored")
        bad = {"update_id": 7, "pre_checkout_query": {"id": "cancel"}}
        self.assertFalse(self.trial.bot.handle(self.trial.delivery, json.dumps(bad).encode())["ok"])

    def test_refund_before_charge_does_not_activate_or_duplicate_review(self):
        ticket = self.store.create(MINI, "d30", "r"*20, 0)
        data = {"currency":"XTR", "total_amount":200, "invoice_payload":ticket.id}
        self.store.approve_stars({"from":{"id":USER}, "id":"query", **data})
        pay = {**data, "telegram_payment_charge_id":"charge"}
        for event in ["refunded_payment", "refunded_payment", "successful_payment"]:
            self.assertEqual(self.bot({event: pay})["state"], "review")
        self.assertIsNone(self.store.ledger.account_state(ACCOUNT))
        with self.store.ledger.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM checkout_review").fetchone()[0], 2)

    def test_late_stars_confirmation_is_retained_and_refund_is_manual(self):
        ticket = self.buy(MINI)
        self.trial.verify()
        refund = {"currency":"XTR", "total_amount":200, "invoice_payload":ticket.id,
                  "telegram_payment_charge_id":ticket.id}
        self.assertEqual(self.bot({"refunded_payment": refund})["state"], "review")
        next_ticket = self.store.create(MINI, "d30", "r"*20, 1)
        fields = {"currency":"XTR", "total_amount":200, "invoice_payload":next_ticket.id}
        self.store.approve_stars({"from":{"id":USER}, "id":"late", **fields})
        self.now += timedelta(minutes=11)
        charge = {**fields, "telegram_payment_charge_id": "late"}
        self.assertEqual(self.bot({"successful_payment": charge})["state"], "review")
        self.assertEqual(self.store.summary(WEB)["revision"], 1)
        with self.store.ledger.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM checkout_review").fetchone()[0], 2)

    def test_channels_share_one_balance_and_retain_remaining_days(self):
        self.buy()
        self.assertEqual(self.store.summary(MINI)["state"], "pending_activation")
        with self.assertRaises(ValueError):
            self.store.create(MINI, "d30", "b"*20, 1)
        self.assertEqual(self.trial.verify(), "confirmed")
        self.now += timedelta(days=22)
        self.buy(MINI, "d90", "b"*20, 1)
        self.assertEqual(self.trial.verify(), "confirmed")
        self.assertEqual(self.store.summary(WEB)["expires_at"], (START+timedelta(days=120)).isoformat())
        self.assertEqual(self.store.summary(WEB)["revision"], 2)

    def test_expired_web_renewal_does_not_need_telegram(self):
        self.buy(MINI)
        self.trial.verify()
        self.now += timedelta(days=31)
        self.assertEqual(self.store.summary(WEB)["state"], "expired")
        with self.assertRaises(PermissionError):
            synthetic_feed(self.store, WEB, self.trial.inventory())
        self.trial.auth = None
        self.buy(WEB, "d365", "b"*20, 1)
        self.assertEqual(self.trial.verify(), "confirmed")
        self.assertEqual(self.store.summary(WEB)["expires_at"], (self.now+timedelta(days=365)).isoformat())

    def test_duplicate_after_restart_old_revision_and_conflicting_retries(self):
        ticket = self.buy()
        self.trial.verify()
        restarted = Store(SQLiteLedger(self.path), lambda: self.now)
        replay = restarted.create(WEB, "d30", "a"*20, 0)
        self.assertEqual(replay.id, ticket.id)
        self.assertTrue(replay.paid)
        for args in [(MINI, "d30", "a"*20, 0), (WEB, "d90", "a"*20, 0),
                     (WEB, "d30", "b"*20, 0), (WEB, "d30", "c"*20, True)]:
            with self.assertRaises(ValueError):
                restarted.create(*args)
        self.assertEqual(restarted.summary(WEB)["revision"], 1)

    def test_concurrent_channels_one_open_order_per_account(self):
        def place(i):
            try:
                return self.store.create((WEB, MINI)[i % 2], "d30", str(i)*18, 0).id
            except ValueError:
                return None
        with ThreadPoolExecutor(6) as pool:
            self.assertEqual(sum(bool(x) for x in pool.map(place, range(6))), 1)
        self.buy(Buyer("another"))
        self.assertEqual(self.store.summary(WEB)["state"], "none")

    def test_late_charge_requires_review(self):
        old = self.store.create(WEB, "d30", "a"*20, 0)
        self.now += timedelta(minutes=10)
        with self.assertRaises(ValueError):
            self.trial.begin(old)
        self.buy(MINI, req="b"*20)
        self.assertEqual(self.store.summary(WEB)["revision"], 1)

    def test_transaction_rolls_back_order_when_metadata_insert_fails(self):
        with self.store.ledger.transaction() as db:
            db.execute("CREATE TRIGGER broken BEFORE INSERT ON checkouts_v1 BEGIN SELECT RAISE(ABORT,'x'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.create(WEB, "d30", "a"*20, 0)
        with self.store.ledger.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 0)

    def test_stars_invoice_and_only_verified_payer(self):
        ticket = self.store.create(MINI, "d30", "a"*20, 0)
        inv = stars_invoice(ticket)
        self.assertNotIn("subscription_period", inv)
        self.assertEqual([p["amount"] for p in inv["prices"]], [200])
        query = {"invoice_payload": inv["payload"], "currency": "XTR", "total_amount": 200,
                 "id": "test", "from": {"id": USER}}
        pay = {"invoice_payload": inv["payload"], "currency": "XTR", "total_amount": 200,
               "telegram_payment_charge_id": "charge"}

        def receive(who=USER, **kwargs):
            return self.store.successful_stars({"from": {"id": who}, "successful_payment": {**pay, **kwargs}})
        with self.assertRaises(ValueError):
            receive()
        for bad in [{"from":{"id": USER+1}}, {"currency": "RUB"}, {"total_amount": 200.0},
                    {"total_amount": 201}, {"invoice_payload": "unknown"}]:
            with self.assertRaises(ValueError):
                self.store.approve_stars({**query, **bad})
        for i in range(2):
            self.assertTrue(self.store.approve_stars(query)["ok"])
        self.assertEqual(self.store.summary(MINI)["state"], "none")
        with self.assertRaises(ValueError):
            self.store.approve_stars({**query, "id": "other"})
        for bad in [{"who": USER+1}, {"currency": "RUB"}, {"total_amount": True}, {"is_recurring": True},
                    {"total_amount": 201}, {"telegram_payment_charge_id": ""}]:
            with self.assertRaises(ValueError):
                receive(**bad)
        result = receive()
        self.assertTrue(result.provisioning_pending)
        self.now += timedelta(days=1)
        self.assertEqual(receive(), result)
        with self.assertRaises(ValueError):
            receive(telegram_payment_charge_id="another")
        self.assertEqual(len(self.store.ledger.pending_jobs()), 1)

    def test_web_requires_provider_merchant_and_amount(self):
        ticket = self.store.create(WEB, "d90", "a"*20, 0)
        with self.assertRaises(ValueError):
            stars_invoice(ticket)
        record = {"id": "id", "amount_minor": 74900, "order": ticket.id,
                  "merchant": "example", "status": "succeeded", "currency": "RUB", "refunded": False}

        def accept(**kwargs):
            return self.store.web_receipt("id", lambda _: {**record, **kwargs}, "example")
        for bad in [{"id":"other"}, {"merchant":"typo"}, {"currency":"XTR"}, {"refunded":True},
                    {"amount_minor":74900.0}, {"amount_minor":74}, {"status":"pending"}, {"order":"x"}]:
            with self.assertRaises(ValueError):
                accept(**bad)
        self.assertEqual(self.store.summary(WEB)["state"], "none")
        self.assertEqual(accept(), accept())

    def test_web_refund_before_receipt_does_not_activate(self):
        ticket = self.store.create(WEB, "d30", "r"*20, 0)
        record = {"id": "early", "amount_minor": 29900, "order": ticket.id,
                  "merchant": "example", "status": "succeeded", "currency": "RUB",
                  "refunded": True, "refunded_amount_minor": 29900}
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: self.store.review_web_refund(
                "early", lambda _: record, "example"), range(6)))
        self.now += timedelta(minutes=1)
        self.store.review_web_refund("early", lambda _: record, "example")
        with self.assertRaises(ValueError):
            self.store.web_receipt("early", lambda _: {**record, "refunded": False}, "example")
        self.assertEqual(self.store.summary(WEB)["state"], "none")
        self.assertEqual(self.store.ledger.pending_jobs(), [])
        entry, = self.store.review_queue()
        self.assertEqual((entry["channel"], entry["credit"]), ("web", "not_applied"))
        self.assertEqual(entry["received_at"], START.isoformat())

    def test_cross_channel_review_preserves_later_paid_days(self):
        first = self.buy(WEB)
        self.trial.verify()
        self.now += timedelta(days=3)
        second = self.buy(MINI, "d90", "b"*20, 1)
        self.trial.verify()
        with self.store.ledger.transaction() as db:
            paid = dict(db.execute("SELECT order_id, id FROM payments").fetchall())
        web_id = paid[first.id].removeprefix("web:")
        tg_id = paid[second.id].removeprefix("mini:")
        record = {"id": web_id, "amount_minor": 29900, "order": first.id,
                  "merchant": "example", "status": "succeeded", "currency": "RUB",
                  "refunded": True, "refunded_amount_minor": 29900}
        self.store.review_web_refund(web_id, lambda _: record, "example")
        self.bot({"refunded_payment": {"currency": "XTR", "total_amount": 500,
                 "invoice_payload": second.id, "telegram_payment_charge_id": tg_id}})
        reloaded = Store(SQLiteLedger(self.path), lambda: self.now)
        web, = reloaded.review_queue(limit=1)
        mini, = reloaded.review_queue(after=web["sequence"])
        self.assertEqual([(x["channel"], x["credit"], x["account_revision"]) for x in (web, mini)],
                         [("web", "applied", 2), ("mini", "applied", 2)])
        self.assertEqual(reloaded.review_queue(after=mini["sequence"]), [])
        self.assertEqual(reloaded.summary(WEB)["state"], "active")
        self.assertEqual(reloaded.summary(WEB)["expires_at"],
                         (START+timedelta(days=120)).isoformat())
        self.assertEqual(reloaded.ledger.pending_jobs(), [])

    def test_web_refund_rejects_unconfirmed_partial_and_mismatched_data(self):
        ticket = self.store.create(WEB, "d30", "r"*20, 0)
        record = {"id": "synthetic", "amount_minor": 29900, "order": ticket.id,
                  "merchant": "example", "status": "succeeded", "currency": "RUB",
                  "refunded": True, "refunded_amount_minor": 29900}
        for change in ({"refunded_amount_minor": 100}, {"refunded": 1}, {"status": "pending"},
                       {"currency": "XTR"}, {"merchant": "other"}, {"id": "other"},
                       {"order": "unknown"}, {"amount_minor": 29900.0},
                       {"refunded_amount_minor": 29900.0}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.store.review_web_refund("synthetic", lambda _: {**record, **change}, "example")
        self.assertEqual(self.store.review_queue(), [])

    def test_telegram_init_data_replay_tamper_time_and_restore(self):
        raw = self.trial.launch()
        auth = self.trial.auth
        for invalid in [raw.replace(str(USER), str(USER+1)), raw + "&auth_date=0", "bogus",
                        self.trial.launch(USER+1), self.trial.launch(True), raw + "&x=%XX"]:
            with self.assertRaises(ValueError):
                auth.exchange(invalid)
        self.now -= timedelta(seconds=1)
        with self.assertRaises(ValueError):
            auth.exchange(raw)
        self.now = START
        token = auth.exchange(raw)
        self.assertEqual(auth.resolve(token), MINI)
        with self.assertRaises(ValueError):
            auth.exchange(urlencode(list(reversed(parse_qsl(raw)))))
        with restored_copy(self.store.ledger) as copy:
            restored = MiniAuth(copy, DeviceSessions(copy, self.trial.clock, 2), self.trial.secret)
            self.assertIsNone(restored.resolve(token))
        fresh = self.trial.launch()
        self.now += timedelta(seconds=300)
        with self.assertRaises(ValueError):
            auth.exchange(fresh)
        self.now += timedelta(minutes=10)
        self.assertIsNone(auth.resolve(token))

    def test_login_session_and_replay_nonce_commit_together(self):
        raw = self.trial.launch()
        self.trial.sessions.max_devices = 1
        handle, _ = self.trial.sessions.issue(ACCOUNT)
        with self.assertRaises(ValueError):
            self.trial.auth.exchange(raw)
        self.trial.sessions.revoke(ACCOUNT, handle)
        self.assertTrue(self.trial.auth.exchange(raw))

    def test_skipped_mini_binding_never_confirms_account_setup(self):
        with self.store.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER skip_binding BEFORE INSERT ON mini_binding
                          BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.trial.auth.bind_verified("other", USER + 1)
        with self.assertRaises(ValueError):
            self.trial.auth.exchange(self.trial.launch(USER + 1))

    def test_interrupted_mini_login_never_falls_back_to_web_and_can_retry(self):
        self.activate_pairing()
        _, web = self.trial.sessions.issue(ACCOUNT)
        pairing = FeedPairing(self.trial.sessions)
        keep = pairing.exchange(pairing.issue(web)["code"])

        def login(raw, expected):
            data = json.dumps({"initData": raw}).encode()
            env = {"REQUEST_METHOD": "POST", "PATH_INFO": "/v1/mini/session",
                   "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(data)),
                   "wsgi.input": BytesIO(data)}
            result = []
            reply = json.loads(b"".join(self.trial.api(
                env, lambda status, h: result.append((int(status[:3]), dict(h))))))
            status, headers = result[0]
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(status, expected)
            if status == 200:
                return reply["token"]
            self.assertTrue(reply == {"error": "unavailable" if status == 503 else "unauthorized"})

        def counts():
            with self.store.ledger.transaction() as db:
                return tuple(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                             for table in ("mini_nonce", "sessions_v1", "mini_sessions"))

        for table in ("mini_nonce", "sessions_v1", "mini_sessions"):
            with self.subTest(table=table):
                raw = self.trial.launch()
                before = counts()
                with self.store.ledger.transaction() as db:
                    db.execute(f"""CREATE TRIGGER skip_login BEFORE INSERT ON {table}
                                   BEGIN SELECT RAISE(IGNORE); END""")
                try:
                    login(raw, 503)
                finally:
                    with self.store.ledger.transaction() as db:
                        db.execute("DROP TRIGGER skip_login")
                self.assertEqual(counts(), before)
                self.assertEqual(pairing.resolve(keep), WEB)
                token = login(raw, 200)
                login(raw, 401)
                self.assertEqual(counts(), tuple(n + 1 for n in before))
                reopened = SQLiteLedger(self.path)
                auth = MiniAuth(reopened, DeviceSessions(reopened, self.trial.clock, 20),
                                self.trial.secret)
                self.assertEqual(auth.resolve(token), MINI)
                self.assertEqual(auth.resolve(web), WEB)
                self.assertEqual(self.store.summary(auth.resolve(token))["channel"], "mini")
                self.assertEqual(pairing.resolve(pairing.exchange(pairing.issue(token)["code"])), WEB)
                self.assertEqual(pairing.resolve(keep), WEB)

    def test_concurrent_mini_launch_after_rollback_issues_one_mini_session(self):
        raw = self.trial.launch()
        with self.store.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER skip_link BEFORE INSERT ON mini_sessions
                          BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.trial.auth.exchange(raw)
        with self.store.ledger.transaction() as db:
            db.execute("DROP TRIGGER skip_link")

        def attempt(_):
            try:
                return self.trial.auth.exchange(raw)
            except ValueError as exc:
                self.assertEqual(str(exc), "Replayed launch")
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            issued = [token for token in pool.map(attempt, range(8)) if token]
        self.assertEqual(len(issued), 1)
        self.assertEqual(self.trial.auth.resolve(issued[0]), MINI)
        with self.store.ledger.transaction() as db:
            for table in ("mini_nonce", "sessions_v1", "mini_sessions"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 1)

    def test_no_stale_saturated_or_unhealthy_region(self):
        items = [Node("ams", 40, True, START), Node("fra", 22, True, START)]
        self.assertEqual([n["id"] for n in available(items, START)], ["fra", "ams"])
        bad = [Node("ams", 80, False, START), Node("ams", 85, True, START),
               Node("fra", 0, True, START-timedelta(minutes=2)), Node("fra", 1, True, START+timedelta(seconds=1)),
               Node("unknown", 1, True, START), Node("fra", True, True, START),
               Node("ams", 12, True, START.replace(tzinfo=None))]
        self.assertFalse(available(bad, START))
        with self.assertRaises(RuntimeError):
            synthetic_feed(self.store, WEB, bad)

    def test_out_of_order_probes_never_revive_or_promote_an_unhealthy_endpoint(self):
        # The trial has exactly one synthetic address per region.
        old = Node("ams", 1, True, START - timedelta(seconds=20))
        fra = Node("fra", 22, True, START)
        for latest in [Node("ams", 10, False, START), Node("ams", 85, True, START),
                       Node("ams", True, True, START), Node("ams", -1, True, START),
                       Node("ams", 80, True, START)]:
            expected = ["fra", "ams"] if latest.load == 80 else ["fra"]
            for samples in permutations([old, fra, latest]):
                self.assertEqual([r["id"] for r in available(samples, START)], expected)

    def test_simultaneous_conflicting_checks_require_a_newer_sample(self):
        other_zone = START.astimezone(timezone(timedelta(hours=3)))
        healthy = Node("ams", 20, True, START)
        conflicting = Node("ams", 20, False, other_zone)
        newer = Node("ams", 25, True, START + timedelta(seconds=1))
        self.assertEqual(len(available([healthy, healthy], START)), 1)
        for samples in permutations([healthy, conflicting, healthy]):
            self.assertEqual(available(samples, START), [])
            for batch in ([*samples, newer], [newer, *samples]):
                self.assertEqual([r["id"] for r in available(batch, newer.checked_at)], ["ams"])

    def test_client_cannot_choose_price_account_or_confirm_payment(self):
        _, token = self.trial.sessions.issue(ACCOUNT)
        req = {"code": "d30", "request": "a"*20, "revision": 0}
        def post(data, path="/v1/me/checkout", session=token):
            raw = data if isinstance(data, bytes) else json.dumps(data).encode()
            env = {"REQUEST_METHOD":"POST", "PATH_INFO":path, "CONTENT_LENGTH":str(len(raw)),
                   "wsgi.input": BytesIO(raw), "CONTENT_TYPE":"application/json",
                   "HTTP_AUTHORIZATION":"Bearer "+session}
            results = []
            self.trial.api(env, lambda status, h: results.append(status))
            return int(results[0][:3])
        self.assertEqual(post(req, session="invalid"), 403)
        for key in ["amount_minor", "currency", "days", "account", "channel", "tg_id", "paid"]:
            self.assertEqual(post({**req, key: "value"}), 409)
        self.assertEqual(post(json.dumps(req)[:-1].encode()+b',"code":"d30"}'), 409)
        self.assertEqual(post(req, "/v1/payment/confirm"), 404)
        self.assertEqual(post(req, "/v1/me/feed"), 405)
        self.assertEqual(self.store.summary(WEB)["state"], "none")

    def activate_pairing(self):
        self.buy()
        self.assertEqual(self.trial.verify(), "confirmed")

    def test_expired_code_stays_denied_after_clock_correction_and_restart(self):
        self.activate_pairing()
        sessions = self.trial.sessions
        pair = FeedPairing(sessions)
        for channel in ("web", "mini"):
            with self.subTest(channel=channel):
                login = (sessions.issue(ACCOUNT)[1] if channel == "web"
                         else self.trial.auth.exchange(self.trial.launch()))
                other = pair.exchange(pair.issue(sessions.issue(ACCOUNT)[1])["code"])
                issued = pair.issue(login)
                self.now = datetime.fromisoformat(issued["expires_at"])
                with self.assertRaises(PermissionError):
                    pair.exchange(issued["code"])
                self.now -= timedelta(seconds=1)
                reopened = FeedPairing(DeviceSessions(SQLiteLedger(self.path), self.trial.clock, 20))
                with self.assertRaises(PermissionError):
                    reopened.exchange(issued["code"])
                self.assertEqual(reopened.resolve(other), WEB)
                replacement = reopened.exchange(reopened.issue(login)["code"])
                self.assertEqual(reopened.resolve(replacement), WEB)

    def test_expired_grant_stays_denied_after_clock_correction_and_restart(self):
        self.activate_pairing()
        end = self.store.ledger.account_state(ACCOUNT).expires_at
        self.now = end - timedelta(seconds=30)
        pair = FeedPairing(self.trial.sessions)
        logins = [self.trial.sessions.issue(ACCOUNT)[1],
                  self.trial.auth.exchange(self.trial.launch())]
        grants = [pair.exchange(pair.issue(login)["code"]) for login in logins]
        self.now = end
        for grant in grants:
            self.assertIsNone(pair.resolve(grant))
        self.buy(MINI, req="n"*20, revision=1)
        self.assertEqual(self.trial.verify(), "confirmed")
        self.now -= timedelta(seconds=1)
        reopened = FeedPairing(DeviceSessions(SQLiteLedger(self.path), self.trial.clock, 20))
        for channel, login, grant in zip(("web", "mini"), logins, grants):
            with self.subTest(channel=channel):
                self.assertIsNone(reopened.resolve(grant))
                self.assertEqual(reopened.resolve(reopened.exchange(reopened.issue(login)["code"])), WEB)
        self.assertEqual(self.store.summary(WEB)["revision"], 2)

    def test_observed_session_expiry_cannot_restore_an_old_issuer_after_clock_correction(self):
        self.activate_pairing()
        sessions = self.trial.sessions
        pair = FeedPairing(sessions)
        for channel in ("web", "mini", "device", "issue"):
            with self.subTest(channel=channel):
                login = (self.trial.auth.exchange(self.trial.launch()) if channel == "mini"
                         else sessions.issue(ACCOUNT)[1])
                grant = pair.exchange(pair.issue(login)["code"])
                self.now += timedelta(minutes=15)
                resolver = sessions.resolve if channel == "device" else self.trial.auth.resolve
                if channel == "issue":
                    with self.assertRaises(PermissionError):
                        pair.issue(login)
                else:
                    self.assertIsNone(resolver(login))
                self.now -= timedelta(seconds=1)
                reopened = DeviceSessions(SQLiteLedger(self.path), self.trial.clock, 20)
                self.assertIsNone(reopened.resolve(login))
                self.assertIsNone(self.trial.auth.resolve(login))
                self.assertIsNone(FeedPairing(reopened).resolve(grant))
                with self.assertRaises(PermissionError):
                    pair.issue(login)

    def test_expiry_cleanup_failure_never_returns_access_or_account_data(self):
        self.activate_pairing()
        sessions = self.trial.sessions
        pair = FeedPairing(sessions)

        def request(path, login, payload=None):
            env = {"REQUEST_METHOD": "GET", "PATH_INFO": path}
            if payload is not None:
                raw = json.dumps(payload).encode()
                env.update(REQUEST_METHOD="POST", CONTENT_TYPE="application/json",
                           CONTENT_LENGTH=str(len(raw)))
                env["wsgi.input"] = BytesIO(raw)
            if login:
                env["HTTP_AUTHORIZATION"] = "Bearer " + login
            api = self.trial.status if path == "/v1/me/subscription" else self.trial.api
            result = []
            body = b"".join(api(env, lambda status, h: result.append((int(status[:3]), dict(h)))))
            status, headers = result[0]
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertNotIn("Subscription-Userinfo", headers)
            self.assertTrue(json.loads(body) == {"error": {
                503: "unavailable", 403: "access_denied", 401: "unauthorized"}[status]})
            return status

        for kind in ("code", "grant", "cabinet", "subscription"):
            with self.subTest(kind=kind):
                login = self.trial.auth.exchange(self.trial.launch())
                code = pair.issue(login)["code"]
                if kind == "code":
                    args = ("/v1/device/exchange", None, {"code": code})
                else:
                    grant = pair.exchange(code)
                    args = {"grant": ("/v1/me/feed", grant),
                            "cabinet": ("/v1/me/store", login),
                            "subscription": ("/v1/me/subscription", login)}[kind]
                self.now += timedelta(minutes=1)
                other = pair.exchange(pair.issue(sessions.issue(ACCOUNT)[1])["code"])
                self.now += timedelta(minutes=1 if kind == "code" else 14)
                statement = ("DELETE ON feed_pairing" if kind in ("code", "grant")
                             else "UPDATE ON sessions_v1")
                with self.store.ledger.transaction() as db:
                    db.execute(f"""CREATE TRIGGER skip_retire BEFORE {statement}
                                   BEGIN SELECT RAISE(IGNORE); END""")
                try:
                    self.assertEqual(request(*args), 503)
                finally:
                    with self.store.ledger.transaction() as db:
                        db.execute("DROP TRIGGER skip_retire")
                forbidden = 401 if kind == "subscription" else 403
                self.assertEqual(request(*args), forbidden)
                self.now -= timedelta(seconds=1)
                self.assertEqual(request(*args), forbidden)
                self.assertEqual(pair.resolve(other), WEB)

    def test_invalid_session_format_does_not_wait_for_sqlite(self):
        with patch.object(self.store.ledger, "transaction", side_effect=AssertionError):
            for token in (None, "", "x"*44, "!"*43, 42):
                self.assertIsNone(self.trial.auth.resolve(token))
                self.assertIsNone(self.trial.sessions.resolve(token))

    def test_feed_rechecks_access_before_returning_slow_inventory(self):
        self.activate_pairing()
        sessions = self.trial.sessions
        pairing = FeedPairing(sessions)
        inventory = self.trial.inventory

        def read(token, change):
            def slow_inventory():
                change()
                return inventory()

            self.trial.inventory = slow_inventory
            response = []
            data = b"".join(self.trial.api(
                {"REQUEST_METHOD": "GET", "PATH_INFO": "/v1/me/feed",
                 "HTTP_AUTHORIZATION": "Bearer " + token},
                lambda status, headers: response.append((int(status[:3]), dict(headers)))))
            status, headers = response[0]
            self.assertEqual(headers["Cache-Control"], "no-store")
            return status, "Subscription-Userinfo" in headers, data

        for channel in ("web", "mini"):
            for change in ("rotate", "expire", "revoke", "revoke_login"):
                with self.subTest(channel=channel, change=change):
                    if channel == "web":
                        handle, login = sessions.issue(ACCOUNT)
                    else:
                        login = self.trial.auth.exchange(self.trial.launch())
                        with self.store.ledger.transaction() as db:
                            handle, = db.execute("SELECT handle FROM sessions_v1 WHERE digest=?",
                                                 (sessions._digest(login),)).fetchone()
                    token = (login if change == "revoke_login" else
                             pairing.exchange(pairing.issue(login)["code"]))
                    self.assertEqual(read(token, lambda: None)[:2], (200, True))

                    def interrupt():
                        if change == "rotate":
                            pairing.issue(login)
                        elif change == "expire":
                            self.now += timedelta(minutes=15)
                        else:
                            sessions.revoke(ACCOUNT, handle)

                    status, metadata, data = read(token, interrupt)
                    self.assertEqual(status, 403)
                    self.assertFalse(metadata)
                    self.assertTrue(json.loads(data) == {"error": "access_denied"})

    def test_skipped_pairing_rotation_and_revocation_are_reported(self):
        self.activate_pairing()
        sessions = self.trial.sessions
        pairing = FeedPairing(sessions)
        handle, login = sessions.issue(ACCOUNT)
        for step, statement in (("issue", "INSERT ON feed_pairing"),
                                ("rotate", "UPDATE ON feed_pairing"),
                                ("revoke", "DELETE ON sessions_v1")):
            with self.subTest(step=step):
                grant = None if step == "issue" else pairing.exchange(pairing.issue(login)["code"])
                with self.store.ledger.transaction() as db:
                    db.execute(f"""CREATE TRIGGER skip BEFORE {statement}
                                   BEGIN SELECT RAISE(IGNORE); END""")
                try:
                    with self.assertRaises(sqlite3.IntegrityError):
                        if step == "revoke":
                            sessions.revoke(ACCOUNT, handle)
                        else:
                            pairing.issue(login)
                    if step != "revoke":
                        statuses = []
                        body = b"".join(self.trial.api(
                            {"REQUEST_METHOD": "POST", "PATH_INFO": "/v1/me/pair",
                             "HTTP_AUTHORIZATION": "Bearer " + login,
                             "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": "2",
                             "wsgi.input": BytesIO(b"{}")},
                            lambda status, headers: statuses.append(int(status[:3]))))
                        self.assertEqual(statuses, [503])
                        self.assertTrue(json.loads(body) == {"error": "unavailable"})
                finally:
                    with self.store.ledger.transaction() as db:
                        db.execute("DROP TRIGGER skip")
                if grant is not None:
                    self.assertEqual(pairing.resolve(grant), WEB)
        sessions.revoke(ACCOUNT, handle)
        sessions.revoke(ACCOUNT, handle)
        self.assertIsNone(pairing.resolve(grant))

    def test_pairing_rechecks_activation_inside_each_operation(self):
        pair = FeedPairing(self.trial.sessions)
        _, login = self.trial.sessions.issue(ACCOUNT)
        with self.assertRaises(PermissionError):
            pair.issue(login)
        self.buy()
        with self.assertRaises(PermissionError):
            pair.issue(login)
        self.assertEqual(self.trial.verify(), "confirmed")
        code = pair.issue(login)["code"]
        grant = pair.exchange(pair.issue(self.trial.sessions.issue(ACCOUNT)[1])["code"])
        self.buy(MINI, req="b"*20, revision=1)
        with self.assertRaises(PermissionError):
            pair.exchange(code)
        self.assertIsNone(pair.resolve(grant))
        self.assertEqual(self.trial.verify(), "confirmed")
        # A continuous subscription can still use the remaining original window.
        self.assertEqual(pair.resolve(pair.exchange(code)), WEB)
        self.assertEqual(pair.resolve(grant), WEB)

    def test_late_renewal_reply_cannot_reopen_pairing_in_either_cabinet(self):
        self.activate_pairing()
        pair = FeedPairing(self.trial.sessions)
        web = self.trial.sessions.issue(ACCOUNT)[1]
        mini = self.trial.auth.exchange(self.trial.launch())
        code = pair.issue(web)["code"]
        grant = pair.exchange(pair.issue(mini)["code"])
        self.now += timedelta(seconds=45)
        self.buy(MINI, req="n"*20, revision=1)
        pending = self.store.ledger.account_state(ACCOUNT)
        with patch("activation_queue.monotonic_ns", return_value=0) as tick:
            def slow_reply(_):
                tick.return_value = 90_000_000_000
                return {"response": {"username": "demo", "id": 1, "status": "ACTIVE",
                                     "expireAt": pending.expires_at.isoformat()}}

            self.assertEqual(self.trial.queue.verify_next(slow_reply, self.trial.clock),
                             "superseded")
        for buyer, session in ((WEB, web), (MINI, mini)):
            self.assertEqual(self.store.summary(buyer)["state"], "pending_activation")
            with self.assertRaises(PermissionError):
                pair.issue(session)
        with self.assertRaises(PermissionError):
            pair.exchange(code)
        self.assertIsNone(pair.resolve(grant))

        # UTC catches up. A fresh read may confirm the renewal, but the
        # original two-minute exchange window has already closed.
        self.now += timedelta(seconds=90)
        self.assertEqual(self.trial.verify(), "confirmed")
        self.assertEqual(self.store.summary(WEB)["revision"], 2)
        with self.assertRaises(PermissionError):
            pair.exchange(code)
        self.assertEqual(pair.resolve(grant), WEB)
        for session in (web, mini):
            self.assertEqual(pair.resolve(pair.exchange(pair.issue(session)["code"])), WEB)

    def test_expired_code_and_grant_do_not_revive_after_renewal_on_either_channel(self):
        self.activate_pairing()
        end = self.store.ledger.account_state(ACCOUNT).expires_at
        self.now = end - timedelta(seconds=30)
        pair = FeedPairing(self.trial.sessions)
        pending, grants, logins = [], [], []
        for login in (lambda: self.trial.sessions.issue(ACCOUNT)[1],
                      lambda: self.trial.auth.exchange(self.trial.launch())):
            session = login()
            logins.append(session)
            pending.append(pair.issue(session))
            grants.append(pair.exchange(pair.issue(login())["code"]))
        for grant in grants:
            self.assertEqual(pair.resolve(grant), WEB)
        self.now = end
        self.buy(MINI, req="r"*20, revision=1)
        self.assertEqual(self.trial.verify(), "confirmed")
        reopened = FeedPairing(DeviceSessions(SQLiteLedger(self.path), self.trial.clock, 20))
        for item, grant, session in zip(pending, grants, logins):
            with self.assertRaises(PermissionError):
                reopened.exchange(item["code"])
            self.assertIsNone(reopened.resolve(grant))
            self.assertEqual(item["expires_at"], end.isoformat())
            fresh = reopened.exchange(reopened.issue(session)["code"])
            self.assertEqual(reopened.resolve(fresh), WEB)

    def test_grant_outlives_code_but_not_the_paid_period(self):
        self.activate_pairing()
        end = self.store.ledger.account_state(ACCOUNT).expires_at
        self.now = end - timedelta(minutes=5)
        pair = FeedPairing(self.trial.sessions)
        _, login = self.trial.sessions.issue(ACCOUNT)
        grant = pair.exchange(pair.issue(login)["code"])
        self.now += timedelta(minutes=3)
        self.assertEqual(pair.resolve(grant), WEB)
        unused = pair.issue(self.trial.sessions.issue(ACCOUNT)[1])["code"]
        self.now = end
        self.assertIsNone(pair.resolve(grant))
        with self.assertRaises(PermissionError):
            pair.exchange(unused)
        self.buy(req="z"*20, revision=1)
        self.assertEqual(self.trial.verify(), "confirmed")
        self.assertIsNone(pair.resolve(grant))

    def test_pairing_deadlines_while_waiting_for_a_sqlite_writer(self):
        self.activate_pairing()
        sessions = self.trial.sessions
        pair = FeedPairing(sessions)
        transaction = sessions.ledger.transaction
        session_lifetime = timedelta(minutes=15)
        last_second = timedelta(seconds=1)

        def at_deadline(operation, value):
            # Keep a real second writer out until the synthetic clock crosses
            # the boundary. Do not rely on sleep or trace any bound statements.
            entered = Event()

            @contextmanager
            def waiting():
                entered.set()
                with transaction() as db:
                    yield db

            with ThreadPoolExecutor(max_workers=1) as pool, patch.object(
                    sessions.ledger, "transaction", waiting):
                with transaction():
                    result = pool.submit(operation, value)
                    self.assertTrue(entered.wait(5))
                    self.now += last_second
                return result.result(timeout=5)

        for channel in ("web", "mini"):
            with self.subTest(channel=channel):
                def login():
                    if channel == "web":
                        return sessions.issue(ACCOUNT)[1]
                    return self.trial.auth.exchange(self.trial.launch())

                original = login()
                self.now += session_lifetime - last_second
                with self.assertRaises(PermissionError):
                    at_deadline(pair.issue, original)

                current = login()
                session_end = self.now + session_lifetime
                issued = pair.issue(current)
                self.now = datetime.fromisoformat(issued["expires_at"]) - last_second
                with self.assertRaises(PermissionError):
                    at_deadline(pair.exchange, issued["code"])
                grant = pair.exchange(pair.issue(current)["code"])
                self.now = session_end - last_second
                self.assertEqual(pair.resolve(grant), WEB)
                self.assertIsNone(at_deadline(pair.resolve, grant))

    def test_lost_exchange_reply_then_reopen_and_rotate_only_the_issuing_session(self):
        self.activate_pairing()
        sessions = self.trial.sessions
        pair = FeedPairing(sessions)
        web = sessions.issue(ACCOUNT)[1]
        mini = self.trial.auth.exchange(self.trial.launch())
        for channel, login, other in (("web", web, mini), ("mini", mini, web)):
            with self.subTest(channel=channel):
                independent = pair.exchange(pair.issue(other)["code"])
                code = pair.issue(login)["code"]
                payload = json.dumps({"code": code}).encode()
                statuses = []
                reply = self.trial.api(
                    {"PATH_INFO": "/v1/device/exchange", "REQUEST_METHOD": "POST",
                     "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(payload)),
                     "wsgi.input": BytesIO(payload)},
                    lambda status, headers: statuses.append(int(status[:3])))
                self.assertEqual(statuses, [200])
                # Keep the old response only on the test side. Recovery uses
                # neither that response nor any information from the app.
                undelivered = json.loads(b"".join(reply))["token"]
                reopened = FeedPairing(DeviceSessions(SQLiteLedger(self.path), self.trial.clock, 20))
                with self.assertRaises(PermissionError):
                    reopened.exchange(code)
                self.assertEqual(reopened.resolve(undelivered), WEB)
                fresh = reopened.issue(login)["code"]
                self.assertIsNone(pair.resolve(undelivered))
                self.assertEqual(pair.resolve(independent), WEB)
                received = pair.exchange(fresh)
                self.assertEqual(reopened.resolve(received), WEB)
                self.assertIsNone(self.trial.auth.resolve(received))
                with self.assertRaises(PermissionError):
                    pair.exchange(fresh)

    def test_pairing_single_use_rotation_expiry_and_restore(self):
        self.activate_pairing()
        sessions = self.trial.sessions
        handle, web = sessions.issue(ACCOUNT)
        pair = FeedPairing(sessions)
        first = pair.issue(web)["code"]
        second = pair.issue(web)["code"]
        with self.assertRaises(PermissionError):
            pair.exchange(first)

        def claim(_):
            try:
                return pair.exchange(second)
            except PermissionError:
                return None

        with ThreadPoolExecutor(max_workers=6) as pool:
            token, = filter(None, pool.map(claim, range(6)))
        self.assertEqual(pair.resolve(token), WEB)
        self.assertIsNone(sessions.resolve(token))
        with restored_copy(self.store.ledger) as copy:
            restored = FeedPairing(DeviceSessions(copy, lambda: self.now, 20))
            self.assertIsNone(restored.resolve(token))
        third = pair.issue(web)["code"]
        self.assertIsNone(pair.resolve(token))
        self.now += timedelta(minutes=2)
        with self.assertRaises(PermissionError):
            pair.exchange(third)
        fourth = pair.issue(web)["code"]
        sessions.revoke(ACCOUNT, handle)
        with self.assertRaises(PermissionError):
            pair.exchange(fourth)
        handle, web = sessions.issue(ACCOUNT)
        token = pair.exchange(pair.issue(web)["code"])
        sessions.revoke(ACCOUNT, handle)
        self.assertIsNone(pair.resolve(token))
        _, web = sessions.issue(ACCOUNT)
        self.now += timedelta(minutes=14)
        token = pair.exchange(pair.issue(web)["code"])
        self.now += timedelta(minutes=1)
        self.assertIsNone(pair.resolve(token))

    def test_restore_discards_unused_codes_and_active_grants_from_both_channels(self):
        self.activate_pairing()
        sessions = self.trial.sessions
        pair = FeedPairing(sessions)
        codes, grants, private = [], [], []
        # Leave one unused code and one active delegation per channel.
        for login in (lambda: sessions.issue(ACCOUNT)[1],
                      lambda: self.trial.auth.exchange(self.trial.launch())):
            first, second = login(), login()
            unused = pair.issue(first)["code"]
            used = pair.issue(second)["code"]
            grant = pair.exchange(used)
            self.assertEqual(pair.resolve(grant), WEB)
            codes.append(unused)
            grants.append(grant)
            private.extend((first, second, unused, used, grant))

        def check_files(path):
            # Never include either operand in an assertion failure or CI log.
            files = [p for p in path.parent.glob(path.name + "*") if p.is_file()]
            self.assertIn(path, files)
            for file in files:
                data = file.read_bytes()
                self.assertFalse(any(value.encode("ascii") in data for value in private),
                                 "Raw pairing material found in a database file")

        check_files(self.path)
        with restored_copy(self.store.ledger) as copy:
            check_files(Path(copy.path))
            fresh = DeviceSessions(copy, self.trial.clock, 20)
            restored = FeedPairing(fresh)
            with copy.transaction() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM feed_pairing").fetchone(), (0,))
            # Signing in again as the same account must not revive old grants.
            _, new_login = fresh.issue(ACCOUNT)
            new_grant = restored.exchange(restored.issue(new_login)["code"])
            self.assertEqual(restored.resolve(new_grant), WEB)
            for code in codes:
                with self.assertRaises(PermissionError):
                    restored.exchange(code)
            for grant in grants:
                self.assertIsNone(restored.resolve(grant))
            self.assertIsNone(pair.resolve(new_grant))
        for code, grant in zip(codes, grants):
            self.assertEqual(pair.resolve(pair.exchange(code)), WEB)
            self.assertEqual(pair.resolve(grant), WEB)

    def test_failed_pairing_write_preserves_previous_grant_or_unused_code(self):
        self.activate_pairing()
        sessions = self.trial.sessions
        pair = FeedPairing(sessions)
        _, login = sessions.issue(ACCOUNT)
        grant = pair.exchange(pair.issue(login)["code"])
        _, another = sessions.issue(ACCOUNT)
        unused = pair.issue(another)["code"]
        with self.store.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER reject_pairing AFTER UPDATE ON feed_pairing
                          BEGIN SELECT RAISE(FAIL, 'fixture write failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            pair.issue(login)
        with self.assertRaises(sqlite3.IntegrityError):
            pair.exchange(unused)
        with self.store.ledger.transaction() as db:
            db.execute("DROP TRIGGER reject_pairing")
        reopened = FeedPairing(DeviceSessions(SQLiteLedger(self.path), self.trial.clock, 20))
        self.assertEqual(reopened.resolve(grant), WEB)
        self.assertEqual(reopened.resolve(reopened.exchange(unused)), WEB)
        with self.assertRaises(PermissionError):
            pair.exchange(unused)
        reopened.issue(login)
        self.assertIsNone(pair.resolve(grant))

    def test_loopback_shop_to_mini_and_back(self):
        with make_server("127.0.0.1", 0, self.trial, handler_class=QuietRequest) as server:
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .025}, daemon=True)
            thread.start()
            try:
                def send(path, data=None, token="", status=200, **extra):
                    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=4)
                    try:
                        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + token, **extra}
                        conn.request("GET" if data is None else "POST", path,
                                     None if data is None else json.dumps(data), headers)
                        reply = conn.getresponse()
                        raw = reply.read()
                        self.assertEqual(reply.status, status)
                        self.assertEqual(reply.getheader("Cache-Control"), "no-store")
                        if reply.getheader("Content-Type").startswith("application/json"):
                            return json.loads(raw)
                        return raw, dict(reply.getheaders())
                    finally:
                        conn.close()

                for path in ["/", "/mini", "/store.css", "/shop.js", "/store.js", "/brand.webp"]:
                    contents, meta = send(path)
                    self.assertTrue(contents)
                    self.assertIn("Content-Security-Policy", meta)
                send("/", status=403, Host="other.invalid")
                send("/sample/session", {"channel":"web"}, status=403, Origin="https://other.invalid")
                web = send("/sample/session", {"channel":"web"})["token"]
                launch = send("/sample/session", {"channel":"mini"})
                mini = send("/v1/mini/session", launch)["token"]
                send("/v1/mini/session", launch, status=401)
                self.assertEqual(send("/v1/me/store", token=mini)["plans"][0]["currency"], "XTR")
                self.assertEqual(send("/v1/me/store", token=web)["plans"][0]["currency"], "RUB")
                send("/v1/me/feed", token=web, status=403)
                send("/v1/me/pair", {}, web, 403)
                for i, token in enumerate([web, mini]):
                    item = {"code":"d30", "request":str(i)*20, "revision":i}
                    order = send("/v1/me/checkout", item, token)
                    self.assertEqual(order, send("/v1/me/checkout", item, token))
                    send("/v1/me/feed", token=web, status=403)
                    self.assertEqual(send("/v1/me/subscription", token=mini)["state"], "pending_activation")
                    self.assertEqual(self.trial.verify(), "confirmed")
                    self.assertEqual(send("/v1/me/store", token=web)["revision"], i+1)
                    self.assertEqual(send("/v1/me/subscription", token=web)["state"], "active")
                    raw, headers = send("/v1/me/feed", token=web)
                    self.assertEqual(raw.count(b".invalid:443"), 2)
                    send("/v1/me/pair", {"account": ACCOUNT}, token, 400)
                    code = send("/v1/me/pair", {}, token)["code"]
                    payload = {"code": code}
                    device = send("/v1/device/exchange", payload)["token"]
                    send("/v1/device/exchange", payload, status=403)
                    self.assertEqual(send("/v1/me/feed", token=device)[0], raw)
                    send("/v1/me/checkout", item, device, 403)
                    send("/v1/me/pair", {}, device, 403)
                    send("/v1/me/store", token=device, status=403)
                    self.assertEqual(headers["Subscription-Userinfo"],
                                     f"expire={int(START.timestamp())+86400*30*(i+1)}")
                original = self.trial.inventory
                self.trial.inventory = lambda: [
                    Node("ams", 5, True, START-timedelta(seconds=5)), Node("ams", 8, False, START)]
                for cabinet in (web, mini):
                    self.assertEqual(send("/v1/me/store", token=cabinet)["regions"], [])
                    send("/v1/me/pair", {}, cabinet, 503)
                send("/v1/me/feed", token=device, status=503)
                send("/v1/me/feed", token=mini, status=503)
                send("/v1/me/checkout", {"code":"d30", "request":"z"*20, "revision":2}, web, 503)
                self.assertEqual(self.store.summary(WEB)["revision"], 2)
                self.trial.inventory = original
                # Refusing to issue a useless replacement must not rotate the current grant.
                self.assertEqual(send("/v1/me/feed", token=device)[0], raw)
            finally:
                server.shutdown()
                thread.join(3)

    def test_export_and_bridge(self):
        html = export()
        self.assertIn("connect-src 'none'", html)
        self.assertIn("data:image/webp;base64,", html)
        self.assertNotIn('<script src=', html)
        self.assertNotIn('src="/', html)
        if not shutil.which("node"):
            self.skipTest("Node required for bridge test")
        root = Path(__file__).parent
        subprocess.run(["node", "--check", "web/store.js"], cwd=root, check=True)
        subprocess.run(["node", "test_shop.cjs"], cwd=root, check=True)
