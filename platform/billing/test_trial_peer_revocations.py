"""Gateway stand uses local socket pairs, not a tunnel or provider service."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import socket
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from device_recovery import DeviceRecovery
from device_sessions import DeviceSessions
from feed_pairing import FeedPairing
from sqlite_ledger import SQLiteLedger
from staging_restore import restored_copy
from store_demo import ACCOUNT, Trial
from storefront import Buyer
from trial_gateway_keys import TrialGatewayKeys
from trial_peer_revocations import PeerObservation, TrialPeerRevocations


class LoopbackFixture:
    def __init__(self):
        self.open_peers = set()
        self.sockets = {}

    def add(self, peer):
        self.open_peers.add(peer)
        self.sockets[peer] = []

    def connect(self, peer):
        if peer not in self.open_peers:
            raise PermissionError("Fixture peer disabled")
        client, server = socket.socketpair()
        client.settimeout(1)
        server.settimeout(1)
        self.sockets[peer].append((client, server))
        return client, server

    def disable(self, peer):
        self.open_peers.discard(peer)
        for _, server in self.sockets[peer]:
            if server.fileno() >= 0:
                server.shutdown(socket.SHUT_RDWR)
                server.close()

    def observe(self, peer):
        return PeerObservation(peer, peer in self.open_peers,
                               sum(server.fileno() >= 0 for _, server in self.sockets[peer]))

    def close(self):
        for peers in self.sockets.values():
            for client, server in peers:
                client.close()
                server.close()


class TrialPeerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = datetime(2026, 12, 17, tzinfo=timezone.utc)
        self.trial = Trial(Path(tmp.name) / "trial.db", lambda: self.now)
        self.key_path = Path(tmp.name) / "node.db"
        self.sessions = self.trial.sessions
        self.queue = TrialPeerRevocations(self.sessions)
        self.recovery = DeviceRecovery(self.sessions, self.queue)
        self.gateway = LoopbackFixture()
        self.addCleanup(self.gateway.close)

    def pay(self, req, rev):
        buyer = Buyer(ACCOUNT)
        ticket = self.trial.store.create(buyer, "d30", req*20, rev)
        self.trial.begin(ticket)
        self.assertEqual(self.trial.verify(), "confirmed")

    def add_peer(self, account=ACCOUNT):
        handle, token = self.sessions.issue(account)
        binding = self.queue.bind_for_trial(account, handle)
        self.gateway.add(binding.peer_id)
        return binding, token

    def replace_one(self, account=ACCOUNT):
        lost, _ = self.add_peer(account)
        self.recovery.redeem(self.recovery.issue_for_verified_account(account, lost.handle))
        return lost

    def test_new_login_blocked_from_loss_commit_even_when_node_is_stale(self):
        self.pay("a", 0)
        paid = self.trial.store.ledger.account_state(ACCOUNT)
        lost, _ = self.add_peer()
        kept, _ = self.add_peer()
        keys = TrialGatewayKeys.create(self.key_path)
        old, other = (keys.issue(b.peer_id, int(paid.expires_at.timestamp()),
                                 int(self.now.timestamp())) for b in (lost, kept))
        self.now += timedelta(minutes=16)
        self.assertTrue(self.queue.admit_for_trial(keys, old) == lost.peer_id)
        self.assertEqual(self.queue.revoke_for_verified_account(ACCOUNT, lost.handle), "pending")
        self.assertIsNone(self.queue.admit_for_trial(keys, old))
        self.assertTrue(self.queue.admit_for_trial(keys, other) == kept.peer_id)

        # A failed attempt, a retry delay and a later successful read-back
        # must all prevent reconnects, including through a stale node store.
        self.assertEqual(self.queue.process_next(lambda _: None, self.gateway.observe), "pending")
        self.assertIsNone(self.queue.admit_for_trial(keys, old))
        self.now += timedelta(seconds=5)
        self.assertEqual(self.queue.process_next(self.gateway.disable, self.gateway.observe), "confirmed")
        stale = TrialGatewayKeys(self.key_path)
        self.assertTrue(stale.admit(old, int(self.now.timestamp())) == lost.peer_id)
        restarted = TrialPeerRevocations(self.sessions)
        self.assertIsNone(restarted.admit_for_trial(stale, old))
        self.assertTrue(restarted.admit_for_trial(stale, other) == kept.peer_id)
        self.assertEqual(self.trial.store.ledger.account_state(ACCOUNT), paid)

    def test_new_login_requires_a_bound_peer_and_an_active_subscription(self):
        peer, _ = self.add_peer()
        keys = TrialGatewayKeys.create(self.key_path)
        now = int(self.now.timestamp())
        key = keys.issue(peer.peer_id, now + 31 * 86400, now)
        self.assertIsNone(self.queue.admit_for_trial(keys, key))
        self.trial.begin(self.trial.store.create(Buyer(ACCOUNT), "d30", "activation-fixture", 0))
        self.assertIsNone(self.queue.admit_for_trial(keys, key))
        self.assertEqual(self.trial.verify(), "confirmed")
        self.assertTrue(self.queue.admit_for_trial(keys, key) == peer.peer_id)
        unbound = keys.issue("trial-" + "x" * 32, now + 100, now)
        self.assertIsNone(self.queue.admit_for_trial(keys, unbound))
        self.now += timedelta(days=30)
        self.assertTrue(keys.admit(key, int(self.now.timestamp())) == peer.peer_id)
        self.assertIsNone(self.queue.admit_for_trial(keys, key))

    def test_renewal_and_clock_correction_cannot_revive_an_expired_node_key(self):
        self.pay("a", 0)
        old, _ = self.add_peer()
        kept, _ = self.add_peer()
        keys = TrialGatewayKeys.create(self.key_path)
        now = int(self.now.timestamp())
        short = keys.issue(old.peer_id, now + 5, now)
        other = keys.issue(kept.peer_id, now + 600, now)
        self.assertTrue(self.queue.admit_for_trial(keys, short) == old.peer_id)
        self.now += timedelta(seconds=5)
        self.assertIsNone(self.queue.admit_for_trial(keys, short))
        self.pay("b", 1)
        renewed = self.sessions.ledger.account_state(ACCOUNT)
        self.now -= timedelta(seconds=1)
        cold = TrialGatewayKeys(self.key_path)
        self.assertIsNone(self.queue.admit_for_trial(cold, short))
        self.assertTrue(self.queue.admit_for_trial(cold, other) == kept.peer_id)
        self.assertEqual(self.queue.pending(), [])
        self.assertEqual(self.sessions.ledger.account_state(ACCOUNT), renewed)

    def test_sweep_disconnects_only_due_streams_without_login_or_account_changes(self):
        self.pay("a", 0)
        old, cabinet = self.add_peer()
        kept, _ = self.add_peer()
        keys = TrialGatewayKeys.create(self.key_path)
        now = int(self.now.timestamp())
        short = keys.issue(old.peer_id, now + 5, now)
        other = keys.issue(kept.peer_id, now + 60, now)
        # A local key without an immutable ledger binding is never a job target.
        keys.issue("trial-" + "x" * 32, now + 5, now)
        client, _ = self.gateway.connect(old.peer_id)
        control, server = self.gateway.connect(kept.peer_id)
        self.now += timedelta(seconds=4)
        self.assertEqual(self.queue.sweep_expired_keys(keys), 0)
        self.assertFalse(keys.revoked(old.peer_id))
        self.now += timedelta(seconds=1)
        with ThreadPoolExecutor(max_workers=4) as pool:
            added = list(pool.map(lambda _: self.queue.sweep_expired_keys(keys), range(8)))
        self.assertEqual(sum(added), 1)
        self.assertEqual(self.queue.pending(), [old])
        self.assertTrue(keys.revoked(old.peer_id))
        self.assertEqual(self.gateway.observe(old.peer_id).active_connections, 1)
        self.pay("b", 1)
        renewed = self.sessions.ledger.account_state(ACCOUNT)
        # First attempt still runs after a clock correction. A disabled key
        # with an open connection cannot be marked confirmed.
        self.now -= timedelta(seconds=1)
        worker = TrialPeerRevocations(self.sessions)
        self.assertEqual(worker.process_next(lambda _: None, lambda p: PeerObservation(
            p, not keys.revoked(p), self.gateway.observe(p).active_connections)), "pending")
        self.assertEqual(worker.sweep_expired_keys(keys), 0)
        self.now += timedelta(seconds=4)
        self.assertEqual(worker.process_next(self.gateway.disable, self.gateway.observe), "pending")
        self.assertEqual(self.gateway.observe(old.peer_id).active_connections, 1)
        self.now += timedelta(seconds=1)
        self.assertEqual(worker.process_next(self.gateway.disable, self.gateway.observe), "confirmed")
        self.assertEqual(client.recv(1), b"")
        self.assertEqual(worker.sweep_expired_keys(keys), 0)
        self.assertEqual(worker.pending(), [])
        self.assertIsNone(worker.admit_for_trial(keys, short))
        self.assertTrue(worker.admit_for_trial(keys, other) == kept.peer_id)
        control.sendall(b"ok")
        self.assertEqual(server.recv(2), b"ok")
        self.assertEqual(self.sessions.resolve(cabinet), ACCOUNT)
        self.assertEqual(self.sessions.ledger.account_state(ACCOUNT), renewed)

    def test_sweep_repairs_missing_ledger_handoff_after_restart_and_clock_correction(self):
        peer, login = self.add_peer()
        keys = TrialGatewayKeys.create(self.key_path)
        now = int(self.now.timestamp())
        key = keys.issue(peer.peer_id, now + 5, now)
        self.now += timedelta(seconds=5)
        path = Path(self.sessions.ledger.path)
        saved = path.rename(path.with_suffix(".parked"))
        try:
            with self.assertRaises(sqlite3.OperationalError):
                self.queue.sweep_expired_keys(keys)
            self.assertFalse(path.exists())
            self.assertTrue(keys.revoked(peer.peer_id))
        finally:
            saved.replace(path)
        self.now -= timedelta(seconds=2)
        cold = TrialGatewayKeys(self.key_path)
        restarted = TrialPeerRevocations(self.sessions)
        self.assertIsNone(cold.admit(key, int(self.now.timestamp())))
        self.assertEqual(restarted.sweep_expired_keys(cold), 1)
        self.assertEqual(restarted.pending(), [peer])
        self.assertEqual(self.sessions.resolve(login), ACCOUNT)

    def test_sweep_reconciles_login_expiry_and_retries_a_skipped_queue_insert(self):
        first, _ = self.add_peer()
        second, _ = self.add_peer()
        keys = TrialGatewayKeys.create(self.key_path)
        now = int(self.now.timestamp())
        key = keys.issue(first.peer_id, now + 1, now)
        keys.issue(second.peer_id, now + 2, now)
        self.assertIsNone(keys.admit(key, now + 1))
        self.now += timedelta(seconds=2)
        with self.sessions.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER skip_second BEFORE INSERT ON trial_peer_revoke_outbox
                          WHEN EXISTS (SELECT 1 FROM trial_peer_revoke_outbox)
                          BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaisesRegex(RuntimeError, "not recorded"):
            self.queue.sweep_expired_keys(keys)
        self.assertEqual(self.queue.pending(), [])
        with self.sessions.ledger.transaction() as db:
            db.execute("DROP TRIGGER skip_second")
        self.now -= timedelta(seconds=2)
        self.assertEqual(self.queue.sweep_expired_keys(keys), 2)
        self.assertCountEqual(self.queue.pending(), [first, second])
        self.assertEqual(self.queue.sweep_expired_keys(keys), 0)

    def test_unavailable_or_incomplete_ledger_denies_without_recreation(self):
        self.pay("a", 0)
        peer, _ = self.add_peer()
        keys = TrialGatewayKeys.create(self.key_path)
        now = int(self.now.timestamp())
        key = keys.issue(peer.peer_id, now + 100, now)
        path = Path(self.sessions.ledger.path)
        saved = path.rename(path.with_suffix(".parked"))
        try:
            self.assertIsNone(self.queue.admit_for_trial(keys, key))
            self.assertFalse(path.exists())
            path.write_bytes(b"synthetic unreadable ledger")
            self.assertIsNone(self.queue.admit_for_trial(keys, key))
        finally:
            saved.replace(path)
        self.assertTrue(self.queue.admit_for_trial(keys, key) == peer.peer_id)
        with self.sessions.ledger.transaction() as db:
            db.execute("DROP TABLE trial_peer_revoke_outbox")
        self.assertIsNone(self.queue.admit_for_trial(keys, key))

    def test_key_expiring_during_admission_stays_retired_after_clock_correction(self):
        self.pay("a", 0)
        old, cabinet = self.add_peer()
        kept, _ = self.add_peer()
        keys = TrialGatewayKeys.create(self.key_path)
        now = int(self.now.timestamp())
        short = keys.issue(old.peer_id, now + 1, now)
        other = keys.issue(kept.peer_id, now + 30, now)
        # The node lookup starts before expiry. The decision falls exactly
        # on the boundary even though the paid subscription is still active.
        boundary = self.now + timedelta(seconds=1)
        times = iter((self.now, boundary))
        sessions = DeviceSessions(self.sessions.ledger, lambda: next(times, boundary),
                                  self.sessions.max_devices)
        delayed = TrialPeerRevocations(sessions)
        self.assertIsNone(delayed.admit_for_trial(keys, short))
        cold = TrialGatewayKeys(self.key_path)
        self.assertTrue(cold.revoked(old.peer_id))
        self.assertIsNone(self.queue.admit_for_trial(cold, short))
        self.assertTrue(self.queue.admit_for_trial(cold, other) == kept.peer_id)
        self.assertEqual(self.queue.sweep_expired_keys(cold), 1)
        self.assertEqual(self.queue.pending(), [old])
        self.assertEqual(self.sessions.resolve(cabinet), ACCOUNT)

    def test_retirement_between_initial_lookup_and_decision_denies_only_that_device(self):
        self.pay("a", 0)
        old, _ = self.add_peer()
        kept, _ = self.add_peer()
        keys = TrialGatewayKeys.create(self.key_path)
        now = int(self.now.timestamp())
        first = keys.issue(old.peer_id, now + 60, now)
        other = keys.issue(kept.peer_id, now + 60, now)

        class Interleaved(TrialGatewayKeys):
            def admit(self, token, now):
                result = super().admit(token, now)
                keys.revoke(old.peer_id)
                return result

        self.assertIsNone(self.queue.admit_for_trial(Interleaved(self.key_path), first))
        self.assertTrue(self.queue.admit_for_trial(keys, other) == kept.peer_id)
        self.assertEqual(self.queue.pending(), [])

    def test_ledger_changes_during_final_key_read_require_fresh_eligibility(self):
        self.pay("a", 0)
        old, _ = self.add_peer()
        kept, _ = self.add_peer()
        keys = TrialGatewayKeys.create(self.key_path)
        now = int(self.now.timestamp())
        first = keys.issue(old.peer_id, now + 60, now)
        other = keys.issue(kept.peer_id, now + 60, now)
        queue = self.queue

        class DuringCheck(TrialGatewayKeys):
            def admit(self, token, now):
                return keys.admit(token, now)

            def admit_current(self, token, clock):
                result = keys.admit_current(token, clock)
                queue.revoke_for_verified_account(ACCOUNT, old.handle)
                return result

        self.assertIsNone(queue.admit_for_trial(DuringCheck(self.key_path), first))
        self.assertTrue(queue.admit_for_trial(keys, other) == kept.peer_id)
        self.assertEqual(queue.pending(), [old])

    def test_one_unrelated_commit_retries_but_continuous_changes_deny_without_a_loop(self):
        self.pay("a", 0)
        peer, _ = self.add_peer()
        keys = TrialGatewayKeys.create(self.key_path)
        now = int(self.now.timestamp())
        key = keys.issue(peer.peer_id, now + 60, now)
        ledger = self.sessions.ledger
        with ledger.transaction() as db:
            db.execute("CREATE TABLE unrelated_events (n INTEGER)")

        class Busy(TrialGatewayKeys):
            reads = 0

            def admit(self, token, now):
                return keys.admit(token, now)

            def admit_current(self, token, clock):
                self.reads += 1
                if self.reads <= changes:
                    with ledger.transaction() as db:
                        db.execute("INSERT INTO unrelated_events VALUES (?)", (self.reads,))
                return keys.admit_current(token, clock)

        for changes in (1, 2):
            reader = Busy(self.key_path)
            result = self.queue.admit_for_trial(reader, key)
            self.assertTrue(result == (peer.peer_id if changes == 1 else None))
            self.assertEqual(reader.reads, 2)
        self.assertFalse(keys.revoked(peer.peer_id))
        self.assertTrue(self.queue.admit_for_trial(keys, key) == peer.peer_id)

    def test_ledger_check_follows_local_key_validation(self):
        self.pay("a", 0)
        lost, _ = self.add_peer()
        queue = self.queue

        class DelayedLookup:
            def admit(self, token, now):
                queue.revoke_for_verified_account(ACCOUNT, lost.handle)
                return lost.peer_id

        self.assertIsNone(queue.admit_for_trial(DelayedLookup(), None))
        self.assertEqual(queue.pending(), [lost])

    def test_lost_device_after_login_cleanup_needs_no_replacement_or_new_slot(self):
        self.pay("a", 0)
        paid = self.trial.store.ledger.account_state(ACCOUNT)
        lost, old = self.add_peer()
        stream, _ = self.gateway.connect(lost.peer_id)
        self.now += timedelta(minutes=15)
        self.sessions.max_devices = 1
        kept, other = self.add_peer()  # Removes the expired login, not its gateway binding.
        with self.assertRaises(PermissionError):
            self.recovery.issue_for_verified_account(ACCOUNT, lost.handle)
        with self.assertRaises(ValueError):
            self.sessions.issue(ACCOUNT)
        self.assertIsNone(self.sessions.resolve(old))
        self.assertEqual(self.gateway.observe(lost.peer_id).active_connections, 1)
        restarted = self.reopen_recovery().trial_peers
        self.assertEqual(restarted.revoke_for_verified_account(ACCOUNT, lost.handle), "pending")
        self.assertEqual(self.queue.pending(), [lost])
        self.assertEqual(self.queue.process_next(self.gateway.disable, self.gateway.observe),
                         "confirmed")
        self.assertEqual(stream.recv(1), b"")
        with self.assertRaises(PermissionError):
            self.gateway.connect(lost.peer_id)
        self.assertEqual(self.reopen_recovery().trial_peers.revoke_for_verified_account(
            ACCOUNT, lost.handle), "confirmed")
        self.assertEqual(self.queue.pending(), [])
        self.assertEqual(self.sessions.resolve(other), ACCOUNT)
        self.assertTrue(self.gateway.observe(kept.peer_id).enabled)
        self.assertEqual(self.trial.store.ledger.account_state(ACCOUNT), paid)

    def test_lost_device_cancels_only_its_login_pairing_and_pending_recovery(self):
        self.pay("a", 0)
        lost, old = self.add_peer()
        _, kept = self.add_peer()
        pair = FeedPairing(self.sessions)
        grant = pair.exchange(pair.issue(old)["code"])
        other = pair.issue(kept)["code"]
        recovery = self.recovery.issue_for_verified_account(ACCOUNT, lost.handle)
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(lambda _: self.queue.revoke_for_verified_account(
                ACCOUNT, lost.handle), range(8)))
        self.assertEqual(outcomes, ["pending"] * 8)
        self.assertEqual(self.queue.pending(), [lost])
        self.assertIsNone(self.sessions.resolve(old))
        self.assertIsNone(pair.resolve(grant))
        with self.assertRaises(PermissionError):
            self.recovery.redeem(recovery)
        self.assertEqual(pair.resolve(pair.exchange(other)), Buyer(ACCOUNT))
        self.assertEqual(self.sessions.resolve(kept), ACCOUNT)
        with self.sessions.ledger.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sessions_v1").fetchone()[0], 1)

    def test_lost_device_rejects_unbound_unknown_or_wrong_owner_without_side_effects(self):
        bound, old = self.add_peer()
        plain, kept = self.sessions.issue(ACCOUNT)
        for owner, handle in (("other", bound.handle), (ACCOUNT, plain),
                              (ACCOUNT, "x" * 24), (ACCOUNT, None), (None, bound.handle)):
            with self.assertRaises(PermissionError):
                self.queue.revoke_for_verified_account(owner, handle)
        self.assertEqual(self.queue.pending(), [])
        self.assertEqual(self.sessions.resolve(old), ACCOUNT)
        self.assertEqual(self.sessions.resolve(kept), ACCOUNT)

    def test_interrupted_lost_device_revocation_never_commits_half_the_change(self):
        self.pay("a", 0)
        lost, old = self.add_peer()
        pair = FeedPairing(self.sessions)
        code = pair.issue(old)["code"]
        for statement, error in (("INSERT ON trial_peer_revoke_outbox", RuntimeError),
                                 ("DELETE ON sessions_v1", sqlite3.IntegrityError)):
            with self.sessions.ledger.transaction() as db:
                db.execute(f"""CREATE TRIGGER skip_change BEFORE {statement}
                               BEGIN SELECT RAISE(IGNORE); END""")
            try:
                with self.assertRaises(error):
                    self.queue.revoke_for_verified_account(ACCOUNT, lost.handle)
            finally:
                with self.sessions.ledger.transaction() as db:
                    db.execute("DROP TRIGGER skip_change")
            self.assertEqual(self.queue.pending(), [])
            self.assertEqual(self.sessions.resolve(old), ACCOUNT)
        self.assertEqual(pair.resolve(pair.exchange(code)), Buyer(ACCOUNT))
        self.assertEqual(self.queue.revoke_for_verified_account(ACCOUNT, lost.handle), "pending")
        self.assertIsNone(self.sessions.resolve(old))
        self.assertEqual(self.queue.pending(), [lost])

    def test_lost_device_from_restored_ledger_retries_after_unconfirmed_readback(self):
        lost, token = self.add_peer()
        with restored_copy(self.sessions.ledger) as restored:
            sessions = DeviceSessions(restored, lambda: self.now, 1)
            queue = TrialPeerRevocations(sessions)
            self.assertIsNone(sessions.resolve(token))
            self.assertEqual(queue.revoke_for_verified_account(ACCOUNT, lost.handle), "pending")

            def unavailable(_):
                raise TimeoutError()

            self.assertEqual(queue.process_next(self.gateway.disable, unavailable), "pending")
            self.assertFalse(self.gateway.observe(lost.peer_id).enabled)
            self.assertEqual(queue.revoke_for_verified_account(ACCOUNT, lost.handle), "pending")
            self.assertEqual(queue.process_next(lambda _: self.fail("Retry delay was reset"),
                                                self.gateway.observe), "pending")
            self.now += timedelta(seconds=5)
            self.assertEqual(queue.process_next(self.gateway.disable, self.gateway.observe),
                             "confirmed")
            self.assertEqual(queue.revoke_for_verified_account(ACCOUNT, lost.handle), "confirmed")
        self.assertEqual(self.queue.pending(), [])
        self.assertEqual(self.sessions.resolve(token), ACCOUNT)

    def test_lost_device_rejects_conflicting_session_ownership(self):
        lost, old = self.add_peer()
        with self.sessions.ledger.transaction() as db:
            db.execute("UPDATE sessions_v1 SET account=? WHERE handle=?", ("other", lost.handle))
        for owner in (ACCOUNT, "other"):
            with self.assertRaises(PermissionError):
                self.queue.revoke_for_verified_account(owner, lost.handle)
        self.assertEqual(self.queue.pending(), [])
        self.assertEqual(self.sessions.resolve(old), "other")

    def test_expired_login_keeps_only_the_pending_recovery_target(self):
        lost, old = self.add_peer()
        self.now += timedelta(minutes=14)
        code = self.recovery.issue_for_verified_account(ACCOUNT, lost.handle)
        self.now += timedelta(minutes=1)
        self.assertIsNone(self.sessions.resolve(old))
        self.now -= timedelta(seconds=1)
        self.assertIsNone(self.sessions.resolve(old))
        self.now += timedelta(minutes=9)
        _, other = self.add_peer()
        self.assertEqual(self.queue.pending(), [])
        # One second remains on the challenge. Login cleanup by another
        # device must not cancel recovery or remove the peer binding.
        restarted = self.reopen_recovery()
        _, fresh = restarted.redeem(code)
        self.assertEqual(self.queue.pending(), [lost])
        self.assertIsNone(self.sessions.resolve(old))
        self.assertEqual(self.sessions.resolve(other), ACCOUNT)
        self.assertEqual(self.sessions.resolve(fresh), ACCOUNT)
        with self.assertRaises(PermissionError):
            restarted.redeem(code)
        self.assertEqual(self.queue.pending(), [lost])

    def test_other_login_retires_device_without_cancelling_recovery_but_revoke_cancels(self):
        lost, old = self.add_peer()
        self.now += timedelta(minutes=14)
        code = self.recovery.issue_for_verified_account(ACCOUNT, lost.handle)
        self.now += timedelta(minutes=1)
        # Another process, with no recovery worker and only one permitted login.
        sessions = DeviceSessions(SQLiteLedger(self.sessions.ledger.path), lambda: self.now, 1)
        _, other = sessions.issue(ACCOUNT)
        self.now -= timedelta(seconds=1)
        self.assertIsNone(sessions.resolve(old))
        with sessions.ledger.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM device_recovery_v1").fetchone()[0], 1)
        sessions.revoke(ACCOUNT, lost.handle)
        with self.assertRaises(PermissionError):
            self.reopen_recovery().redeem(code)
        self.assertEqual(self.queue.pending(), [])
        self.assertEqual(sessions.resolve(other), ACCOUNT)

    def test_expired_recovery_cannot_queue_revocation_after_clock_correction(self):
        lost, old = self.add_peer()
        code = self.recovery.issue_for_verified_account(ACCOUNT, lost.handle)
        self.now += timedelta(minutes=10)
        with self.assertRaises(PermissionError):
            self.recovery.redeem(code)
        self.now -= timedelta(seconds=1)
        with self.assertRaises(PermissionError):
            self.reopen_recovery().redeem(code)
        self.assertEqual(self.queue.pending(), [])
        self.assertEqual(self.sessions.resolve(old), ACCOUNT)

    def reopen_recovery(self):
        sessions = DeviceSessions(SQLiteLedger(self.sessions.ledger.path),
                                  lambda: self.now, self.sessions.max_devices)
        # A restarted account process need not also run the gateway worker.
        return DeviceRecovery(sessions)

    def test_restart_without_worker_still_queues_only_lost_peer_once(self):
        self.pay("a", 0)
        paid = self.trial.store.ledger.account_state(ACCOUNT)
        lost, old = self.add_peer()
        kept, other = self.add_peer()
        stream, _ = self.gateway.connect(lost.peer_id)
        client, server = self.gateway.connect(kept.peer_id)
        pair = FeedPairing(self.sessions)
        feed = pair.exchange(pair.issue(old)["code"])
        code = self.recovery.issue_for_verified_account(ACCOUNT, lost.handle)

        def redeem(service):
            try:
                return service.redeem(code)
            except PermissionError:
                return None

        services = [self.reopen_recovery() for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [r for r in pool.map(redeem, services) if r is not None]
        self.assertEqual(len(results), 1)
        self.assertIsNone(self.sessions.resolve(old))
        self.assertIsNone(pair.resolve(feed))
        self.assertEqual(self.sessions.resolve(results[0][1]), ACCOUNT)
        self.assertEqual(self.queue.pending(), [lost])
        self.assertEqual(self.gateway.observe(lost.peer_id).active_connections, 1)
        worker = TrialPeerRevocations(self.sessions)
        self.assertEqual(worker.process_next(self.gateway.disable, self.gateway.observe), "confirmed")
        self.assertEqual(stream.recv(1), b"")
        with self.assertRaises(PermissionError):
            self.gateway.connect(lost.peer_id)
        self.assertEqual(worker.process_next(self.gateway.disable, self.gateway.observe), "idle")
        client.sendall(b"ok")
        self.assertEqual(server.recv(2), b"ok")
        self.assertEqual(self.sessions.resolve(other), ACCOUNT)
        self.assertEqual(self.trial.store.ledger.account_state(ACCOUNT), paid)

    def test_lost_queue_write_leaves_code_session_and_feed_available_for_retry(self):
        self.pay("a", 0)
        lost, old = self.add_peer()
        pair = FeedPairing(self.sessions)
        feed = pair.exchange(pair.issue(old)["code"])
        code = self.recovery.issue_for_verified_account(ACCOUNT, lost.handle)
        restarted = self.reopen_recovery()
        with self.sessions.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER skip_job BEFORE INSERT ON trial_peer_revoke_outbox
                          BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(RuntimeError):
            restarted.redeem(code)
        self.assertEqual(self.sessions.resolve(old), ACCOUNT)
        self.assertEqual(pair.resolve(feed), Buyer(ACCOUNT))
        self.assertEqual(self.queue.pending(), [])
        with self.sessions.ledger.transaction() as db:
            db.execute("DROP TRIGGER skip_job")
        restarted.redeem(code)
        self.assertEqual(self.queue.pending(), [lost])
        self.assertIsNone(pair.resolve(feed))

    def test_inconsistent_binding_cannot_replace_or_revoke_another_device(self):
        lost, old = self.add_peer()
        code = self.recovery.issue_for_verified_account(ACCOUNT, lost.handle)
        with self.sessions.ledger.transaction() as db:
            db.execute("UPDATE trial_peer_bindings SET account=? WHERE handle=?",
                       ("other-fictional-account", lost.handle))
        with self.assertRaises(PermissionError):
            self.recovery.redeem(code)
        self.assertEqual(self.sessions.resolve(old), ACCOUNT)
        self.assertEqual(self.queue.pending(), [])
        with self.sessions.ledger.transaction() as db:
            db.execute("UPDATE trial_peer_bindings SET account=? WHERE handle=?",
                       (ACCOUNT, lost.handle))
        self.recovery.redeem(code)
        self.assertEqual(self.queue.pending(), [lost])

    def test_unavailable_peer_does_not_block_a_second_account_or_retry_early(self):
        first = self.replace_one()
        self.now += timedelta(seconds=1)
        other = self.replace_one("other-fictional-account")
        stream, _ = self.gateway.connect(other.peer_id)
        attempted = []

        def selective(peer):
            attempted.append(peer)
            if peer == first.peer_id:
                raise TimeoutError()
            self.gateway.disable(peer)

        self.assertEqual(self.queue.process_next(selective, self.gateway.observe), "pending")
        reopened = TrialPeerRevocations(self.sessions)
        self.assertEqual(reopened.process_next(selective, self.gateway.observe), "confirmed")
        self.assertEqual(stream.recv(1), b"")
        self.assertEqual(reopened.pending(), [first])
        self.now += timedelta(seconds=4)
        self.assertEqual(reopened.process_next(selective, self.gateway.observe), "pending")
        self.assertEqual(attempted, [first.peer_id, other.peer_id])
        self.now += timedelta(seconds=1)
        self.assertEqual(reopened.process_next(self.gateway.disable, self.gateway.observe), "confirmed")
        self.assertEqual(reopened.pending(), [])

    def test_two_workers_and_a_late_answer_after_reclaim(self):
        lost = self.replace_one()
        entered, release = Event(), Event()
        worker = TrialPeerRevocations(self.sessions)

        def slow_read(peer):
            seen = self.gateway.observe(peer)
            entered.set()
            if not release.wait(5):
                raise TimeoutError()
            return seen

        def unexpected(_):
            self.fail("An active attempt must not be issued twice")

        with ThreadPoolExecutor(max_workers=1) as pool:
            slow = pool.submit(self.queue.process_next, self.gateway.disable, slow_read)
            try:
                self.assertTrue(entered.wait(3))
                self.assertEqual(worker.process_next(unexpected, unexpected), "pending")
                self.now += timedelta(seconds=30)
                self.assertEqual(worker.process_next(self.gateway.disable, lambda _: None), "pending")
            finally:
                release.set()
            self.assertEqual(slow.result(timeout=3), "pending")
        self.assertEqual(worker.pending(), [lost])
        self.now += timedelta(seconds=10)
        self.assertEqual(worker.process_next(self.gateway.disable, self.gateway.observe), "confirmed")

    def test_restore_clears_an_interrupted_lease_but_keeps_failure_delay(self):
        first = self.replace_one()
        self.now += timedelta(seconds=1)
        second = self.replace_one()
        self.assertEqual(self.queue.process_next(self.gateway.disable, lambda _: None), "pending")

        def interrupted(_):
            raise RuntimeError("Simulated interruption after disable")

        with self.assertRaises(RuntimeError):
            self.queue.process_next(self.gateway.disable, interrupted)
        with restored_copy(self.sessions.ledger) as restored:
            copy = TrialPeerRevocations(DeviceSessions(restored, lambda: self.now, 20))
            self.assertEqual(copy.process_next(self.gateway.disable, self.gateway.observe), "confirmed")
            self.assertEqual(copy.pending(), [first])
            self.assertEqual(copy.process_next(self.gateway.disable, self.gateway.observe), "pending")
            self.now += timedelta(seconds=5)
            self.assertEqual(copy.process_next(self.gateway.disable, self.gateway.observe), "confirmed")
        self.assertEqual(self.queue.pending(), [first, second])

    def test_expired_reply_cannot_confirm_without_a_fresh_observation(self):
        lost = self.replace_one()

        def delayed(peer):
            self.now += timedelta(seconds=30)
            return self.gateway.observe(peer)

        self.assertEqual(self.queue.process_next(self.gateway.disable, delayed), "pending")
        self.assertEqual(self.queue.pending(), [lost])
        self.assertEqual(self.queue.process_next(self.gateway.disable, self.gateway.observe), "confirmed")

    def test_clock_rollback_requires_new_readback_and_cannot_predate_request(self):
        lost = self.replace_one()
        stream, _ = self.gateway.connect(lost.peer_id)
        requested = self.now
        self.now += timedelta(minutes=1)

        def backward(peer):
            self.now -= timedelta(minutes=2)
            return self.gateway.observe(peer)

        self.assertEqual(self.queue.process_next(self.gateway.disable, backward), "pending")
        self.assertEqual(stream.recv(1), b"")
        self.assertEqual(self.queue.pending(), [lost])
        cold = TrialPeerRevocations(self.sessions)
        self.now += timedelta(seconds=5)
        # A second, on-time answer still cannot be recorded before the request.
        self.assertEqual(cold.process_next(self.gateway.disable, self.gateway.observe), "pending")
        self.assertEqual(cold.pending(), [lost])
        self.now = requested + timedelta(minutes=1)
        self.assertEqual(cold.process_next(self.gateway.disable, self.gateway.observe), "confirmed")
        self.assertEqual(cold.pending(), [])
        with self.sessions.ledger.transaction() as db:
            self.assertEqual(db.execute("SELECT confirmed>=requested FROM trial_peer_revoke_outbox")
                             .fetchall(), [(1,)])

    def test_clock_before_claim_even_after_request_invalidates_the_reply(self):
        lost = self.replace_one()
        self.now += timedelta(seconds=20)

        def backward(peer):
            self.now -= timedelta(seconds=5)
            return self.gateway.observe(peer)

        self.assertEqual(self.queue.process_next(self.gateway.disable, backward), "pending")
        self.assertEqual(self.queue.pending(), [lost])
        self.now += timedelta(seconds=5)
        self.assertEqual(self.queue.process_next(self.gateway.disable, self.gateway.observe), "confirmed")

    def test_frozen_utc_cannot_extend_the_worker_lease(self):
        lost = self.replace_one()
        # Advance only elapsed time, exactly to the boundary. No sleep.
        with patch("trial_peer_revocations.monotonic_ns", side_effect=[100, 30_000_000_100]):
            self.assertEqual(self.queue.process_next(self.gateway.disable, self.gateway.observe), "pending")
        self.assertEqual(self.queue.pending(), [lost])
        self.now += timedelta(seconds=4)
        self.assertEqual(self.queue.process_next(lambda _: self.fail("Early retry"),
                                                self.gateway.observe), "pending")
        self.now += timedelta(seconds=1)
        with patch("trial_peer_revocations.monotonic_ns", side_effect=[100, 30_000_000_099]):
            self.assertEqual(self.queue.process_next(self.gateway.disable, self.gateway.observe), "confirmed")
        self.assertEqual(self.queue.pending(), [])

    def test_database_failure_after_disable_requires_readback_on_retry(self):
        lost = self.replace_one()
        stream, _ = self.gateway.connect(lost.peer_id)
        with self.sessions.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER reject_confirmation BEFORE UPDATE OF confirmed
                ON trial_peer_revoke_outbox BEGIN SELECT RAISE(ABORT, 'fixture failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.queue.process_next(self.gateway.disable, self.gateway.observe)
        self.assertEqual(stream.recv(1), b"")
        self.assertEqual(self.queue.pending(), [lost])
        with self.sessions.ledger.transaction() as db:
            db.execute("DROP TRIGGER reject_confirmation")
        self.now += timedelta(seconds=30)
        reopened = TrialPeerRevocations(self.sessions)
        self.assertEqual(reopened.process_next(self.gateway.disable, lambda _: None), "pending")
        self.now += timedelta(seconds=10)
        self.assertEqual(reopened.process_next(self.gateway.disable, self.gateway.observe), "confirmed")
        self.assertEqual(reopened.process_next(self.gateway.disable, self.gateway.observe), "idle")

    def test_ignored_binding_never_returns_an_untracked_device(self):
        handle, _ = self.sessions.issue(ACCOUNT)
        with self.sessions.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER skip_binding BEFORE INSERT ON trial_peer_bindings
                          BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.queue.bind_for_trial(ACCOUNT, handle)
        with self.sessions.ledger.transaction() as db:
            db.execute("DROP TRIGGER skip_binding")
        binding = self.queue.bind_for_trial(ACCOUNT, handle)
        self.recovery.redeem(self.recovery.issue_for_verified_account(ACCOUNT, handle))
        self.assertEqual(self.queue.pending(), [binding])

    def test_ignored_initial_and_reclaimed_attempt_never_touch_the_gateway(self):
        lost = self.replace_one()
        calls = []
        for operation in ("INSERT", "UPDATE"):
            with self.sessions.ledger.transaction() as db:
                db.execute(f"""CREATE TRIGGER skip_claim BEFORE {operation} ON trial_peer_attempts
                               BEGIN SELECT RAISE(IGNORE); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                self.queue.process_next(calls.append, self.gateway.observe)
            self.assertFalse(calls, "An unclaimed worker contacted the fixture")
            self.assertEqual(self.queue.pending(), [lost])
            with self.sessions.ledger.transaction() as db:
                db.execute("DROP TRIGGER skip_claim")
            if operation == "INSERT":
                self.assertEqual(self.queue.process_next(lambda _: None, lambda _: None), "pending")
                self.now += timedelta(seconds=5)
        self.assertEqual(self.queue.process_next(self.gateway.disable, self.gateway.observe), "confirmed")

    def test_skipped_backoff_or_cleanup_rolls_back_until_fresh_readback(self):
        lost = self.replace_one()
        for operation in ("UPDATE OF leased", "DELETE"):
            with self.sessions.ledger.transaction() as db:
                db.execute(f"""CREATE TRIGGER skip_finish BEFORE {operation} ON trial_peer_attempts
                               BEGIN SELECT RAISE(IGNORE); END""")
            observe = self.gateway.observe if operation == "DELETE" else lambda _: None
            with self.assertRaises(sqlite3.IntegrityError):
                self.queue.process_next(self.gateway.disable, observe)
            with self.sessions.ledger.transaction() as db:
                db.execute("DROP TRIGGER skip_finish")
                self.assertEqual(db.execute("SELECT leased FROM trial_peer_attempts").fetchall(), [(1,)])
            self.assertEqual(self.queue.pending(), [lost])
            self.assertEqual(self.queue.process_next(lambda _: self.fail("Unexpired lease"),
                                                    self.gateway.observe), "pending")
            self.now += timedelta(seconds=30)
        restarted = TrialPeerRevocations(self.sessions)
        self.assertEqual(restarted.process_next(self.gateway.disable, self.gateway.observe), "confirmed")
        self.assertEqual(restarted.pending(), [])

    def test_ignored_confirmation_never_reports_success_or_loses_attempt(self):
        lost = self.replace_one()
        with self.sessions.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER skip_ack BEFORE UPDATE OF confirmed
                          ON trial_peer_revoke_outbox BEGIN SELECT RAISE(IGNORE); END""")
        with self.assertRaises(RuntimeError):
            self.queue.process_next(self.gateway.disable, self.gateway.observe)
        self.assertEqual(self.queue.pending(), [lost])
        self.assertEqual(self.queue.process_next(self.gateway.disable, self.gateway.observe), "pending")
        with self.sessions.ledger.transaction() as db:
            db.execute("DROP TRIGGER skip_ack")
        self.now += timedelta(seconds=30)
        self.assertEqual(self.queue.process_next(self.gateway.disable, self.gateway.observe), "confirmed")
        self.assertEqual(self.queue.pending(), [])

    def test_preexisting_outbox_and_capped_retries(self):
        lost = self.replace_one()
        with self.sessions.ledger.transaction() as db:
            # Reproduce the original schema on this disposable database only.
            db.execute("DROP TABLE trial_peer_attempts")
        queue = TrialPeerRevocations(self.sessions)
        calls = []

        def offline(peer):
            calls.append(peer)
            raise TimeoutError()

        for count, seconds in enumerate((5, 10, 20, 40, 60, 60), 1):
            self.assertEqual(queue.process_next(offline, self.gateway.observe), "pending")
            self.now += timedelta(seconds=seconds - 1)
            self.assertEqual(queue.process_next(offline, self.gateway.observe), "pending")
            self.assertTrue(calls == [lost.peer_id] * count)
            self.now += timedelta(seconds=1)
        self.assertEqual(queue.process_next(self.gateway.disable, self.gateway.observe), "confirmed")

    def test_disconnects_held_stream_and_preserves_other_and_newer_paid_access(self):
        self.pay("a", 0)
        lost, old_session = self.add_peer()
        kept, kept_session = self.add_peer()
        foreign, _ = self.add_peer("other-fictional-account")
        streams = {p.peer_id: self.gateway.connect(p.peer_id) for p in (lost, kept, foreign)}
        self.now += timedelta(minutes=1)
        fresh, fresh_session = self.recovery.redeem(
            self.recovery.issue_for_verified_account(ACCOUNT, lost.handle))
        fresh_peer = self.queue.bind_for_trial(ACCOUNT, fresh)
        self.gateway.add(fresh_peer.peer_id)
        streams[fresh_peer.peer_id] = self.gateway.connect(fresh_peer.peer_id)

        self.assertIsNone(self.sessions.resolve(old_session))
        self.assertEqual(self.queue.pending(), [lost])
        self.assertEqual(self.gateway.observe(lost.peer_id).active_connections, 1)
        self.pay("b", 1)
        paid = self.trial.store.ledger.account_state(ACCOUNT)
        self.assertEqual(self.queue.process_next(self.gateway.disable, self.gateway.observe),
                         "confirmed")
        self.assertEqual(streams[lost.peer_id][0].recv(1), b"")
        with self.assertRaises(PermissionError):
            self.gateway.connect(lost.peer_id)
        for binding in (kept, foreign, fresh_peer):
            client, server = streams[binding.peer_id]
            client.sendall(b"ok")
            self.assertEqual(server.recv(2), b"ok")
        self.assertEqual(self.sessions.resolve(kept_session), ACCOUNT)
        self.assertEqual(self.sessions.resolve(fresh_session), ACCOUNT)
        self.assertGreater(paid.expires_at, self.now + timedelta(days=30))
        self.assertEqual(self.trial.store.ledger.account_state(ACCOUNT), paid)
        self.assertEqual(self.queue.process_next(self.gateway.disable, self.gateway.observe), "idle")

    def test_timeout_and_incomplete_readback_leave_pending_across_restart(self):
        lost, _ = self.add_peer()
        self.recovery.redeem(self.recovery.issue_for_verified_account(ACCOUNT, lost.handle))

        def timeout(_):
            raise TimeoutError("fixture")

        self.assertEqual(self.queue.process_next(timeout, self.gateway.observe), "pending")
        reopened = TrialPeerRevocations(self.sessions)
        self.assertEqual(reopened.pending(), [lost])
        for observation in (PeerObservation("another-peer", False, 0),
                            PeerObservation(lost.peer_id, True, 0),
                            PeerObservation(lost.peer_id, False, 1),
                            PeerObservation(lost.peer_id, False, False)):
            self.now += timedelta(seconds=60)
            self.assertEqual(reopened.process_next(lambda _: None, lambda _: observation), "pending")
        self.now += timedelta(seconds=60)
        self.assertEqual(reopened.process_next(self.gateway.disable, timeout), "pending")
        self.assertEqual(reopened.pending(), [lost])
        self.now += timedelta(seconds=60)
        self.assertEqual(reopened.process_next(self.gateway.disable, self.gateway.observe), "confirmed")

    def test_failed_replacement_rolls_back_both_session_and_revocation(self):
        lost, old = self.add_peer()
        code = self.recovery.issue_for_verified_account(ACCOUNT, lost.handle)
        for error in ("RAISE(ABORT, 'fixture failure')", "RAISE(IGNORE)"):
            with self.sessions.ledger.transaction() as db:
                db.execute(f"""CREATE TRIGGER reject_fixture_session BEFORE INSERT ON sessions_v1
                               BEGIN SELECT {error}; END""")
            with self.assertRaises(sqlite3.IntegrityError):
                self.recovery.redeem(code)
            self.assertEqual(self.queue.pending(), [])
            self.assertEqual(self.sessions.resolve(old), ACCOUNT)
            with self.sessions.ledger.transaction() as db:
                db.execute("DROP TRIGGER reject_fixture_session")
        self.recovery.redeem(code)
        self.assertEqual(self.queue.pending(), [lost])

    def test_binding_for_a_different_account_is_not_allowed(self):
        handle, _ = self.sessions.issue(ACCOUNT)
        with self.assertRaises(PermissionError):
            self.queue.bind_for_trial("other-fictional-account", handle)
        own = self.queue.bind_for_trial(ACCOUNT, handle)
        with self.assertRaises(ValueError):
            self.queue.bind_for_trial(ACCOUNT, handle)
        self.assertEqual(own.handle, handle)
