"""Exercise the revocation fixture without external network access."""
from contextlib import ExitStack
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import hy2_local_smoke as trial


class TestGatewayIsolation(unittest.TestCase):
    def test_requires_an_unprivileged_loopback_only_network(self):
        for uid, devices, accepted in (
            (2020, [(1, "lo")], True),
            (0, [(1, "lo")], False),
            (2020, [], False),
            (2020, [(1, "lo"), (2, "eth0")], False),
        ):
            with self.subTest(uid=uid, devices=devices), \
                    patch("os.geteuid", return_value=uid), \
                    patch("socket.if_nameindex", return_value=devices):
                if accepted:
                    trial.require_isolation()
                else:
                    with self.assertRaises(RuntimeError):
                        trial.require_isolation()

    def test_different_binary_rejected_before_starting_any_fixture(self):
        with TemporaryDirectory() as root, patch.object(trial, "Trial") as store, \
                patch("subprocess.Popen") as launch:
            fixture = Path(root) / "not-the-pinned-release"
            fixture.write_bytes(b"synthetic fixture")
            with self.assertRaisesRegex(RuntimeError, "pinned"):
                trial.smoke(fixture)
            launch.assert_not_called()
            store.assert_not_called()

    def test_server_first_requires_an_explicit_observation_window(self):
        with self.assertRaisesRegex(RuntimeError, "idle window"):
            trial.smoke(None, server_first=True)

    def test_sweep_first_requires_the_short_lived_key_scenario(self):
        with self.assertRaisesRegex(RuntimeError, "expired-login"):
            trial.smoke(None, sweep_first=True)


class TestServerFirst(unittest.TestCase):
    def test_two_destinations_can_push_to_their_own_client_without_an_echo(self):
        with ExitStack() as stack:
            server = trial.EchoServer((trial.HOST, 0), trial.Echo)
            port = stack.enter_context(trial.serve(server))
            with self.assertRaisesRegex(RuntimeError, "no destination"):
                server.source_after_echo()
            pairs = []
            for _ in range(2):
                client = stack.enter_context(socket.create_connection((trial.HOST, port), timeout=1))
                trial.probe(client)
                pairs.append((server.source_after_echo(), client))
            self.assertIsNot(pairs[0][0], pairs[1][0])
            before = server.bytes_seen()
            for source, client in pairs:
                trial.transfer(source, client)
            self.assertEqual(server.bytes_seen(), before)

    def test_inbound_byte_is_a_failure_even_if_the_source_has_closed(self):
        for closed in [False, True]:
            with self.subTest(closed=closed):
                server, client = socket.socketpair()
                with server, client:
                    server.sendall(b"x")
                    if closed:
                        server.close()
                    client.settimeout(1)
                    with self.assertRaisesRegex(RuntimeError, "application data"):
                        trial.check_revoked_stream(server, client)

    def test_sender_failure_alone_does_not_confirm_revocation(self):
        sender, client = Mock(), Mock()
        sender.fileno.return_value = 1
        sender.sendall.side_effect = BrokenPipeError
        client.recv.side_effect = [TimeoutError, ConnectionResetError, b""]
        with self.assertRaises(TimeoutError):
            trial.check_revoked_stream(sender, client)
        self.assertFalse(trial.check_revoked_stream(sender, client))
        self.assertFalse(trial.check_revoked_stream(sender, client))
        client.sendall.assert_not_called()

    def test_local_send_is_distinct_from_client_delivery(self):
        sender, client = Mock(), Mock()
        sender.fileno.return_value = 1
        client.recv.return_value = b""
        self.assertTrue(trial.check_revoked_stream(sender, client))
        sender.sendall.assert_called_once()
        client.recv.assert_called_once_with(1)
        client.sendall.assert_not_called()
