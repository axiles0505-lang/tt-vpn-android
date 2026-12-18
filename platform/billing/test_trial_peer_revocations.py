"""Gateway stand uses local socket pairs, not a tunnel or provider service."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import socket
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from device_recovery import DeviceRecovery
from store_demo import ACCOUNT, Trial
from storefront import Buyer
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
            self.assertEqual(reopened.process_next(lambda _: None, lambda _: observation), "pending")
        self.assertEqual(reopened.process_next(self.gateway.disable, timeout), "pending")
        self.assertEqual(reopened.pending(), [lost])
        self.assertEqual(reopened.process_next(self.gateway.disable, self.gateway.observe), "confirmed")

    def test_failed_replacement_rolls_back_both_session_and_revocation(self):
        lost, old = self.add_peer()
        code = self.recovery.issue_for_verified_account(ACCOUNT, lost.handle)
        with self.sessions.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER reject_fixture_session BEFORE INSERT ON sessions_v1
                          BEGIN SELECT RAISE(ABORT, 'fixture failure'); END""")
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
