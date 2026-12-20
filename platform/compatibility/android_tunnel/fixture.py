"""One fixed VLESS/TCP exchange per address family. Never opens an outbound socket."""
from contextlib import contextmanager
from ipaddress import ip_address
import json
from queue import Queue
from socketserver import BaseRequestHandler, TCPServer
from threading import Thread
from uuid import UUID

PROBE = "com.ttvpn.tunnelprobe"
PORT = 38746
# A public test identifier, shared only by this generated profile and its stub.
IDENTITY = UUID("00000000-0000-4000-8000-000000000001")
TARGETS = {4: "192.0.2.77", 6: "2001:db8::77"}
LABEL = "TT Local Path"


def profile():
    config = {
        "log": {"disabled": True},
        "dns": {"servers": [{"type": "udp", "tag": "local", "server": "127.0.0.1",
                             "server_port": 38744}], "final": "local"},
        "inbounds": [{"type": "tun", "address": ["172.19.0.1/30", "fdfe:dcba:9876::1/126"],
                      "auto_route": True, "include_package": [PROBE],
                      "route_address": ["192.0.2.77/32", "2001:db8::77/128"]}],
        "outbounds": [{"type": "vless", "tag": "fixture", "server": "127.0.0.1",
                       "server_port": PORT, "uuid": str(IDENTITY)}],
        "route": {"auto_detect_interface": True, "final": "fixture"},
    }
    return json.dumps({"format": "tt-vpn-servers", "version": 1,
                       "items": [{"label": LABEL, "config": json.dumps(config)}]}).encode()


def read_exact(stream, size):
    data = bytearray()
    while len(data) < size:
        part = stream.recv(size - len(data))
        if not part:
            raise ValueError("Incomplete frame")
        data.extend(part)
    return bytes(data)


def receive(stream):
    # Version 0, fixed ID, no options, TCP, port 3080. Accept literal addresses only.
    expected = b"\0" + IDENTITY.bytes + b"\0\1" + (3080).to_bytes(2, "big")
    if read_exact(stream, len(expected)) != expected:
        raise ValueError("Unexpected frame")
    family = {b"\1": 4, b"\3": 6}.get(read_exact(stream, 1))
    if family is None:
        raise ValueError("Unsupported address")
    target = ip_address(TARGETS[family]).packed
    if read_exact(stream, len(target)) != target or read_exact(stream, 9) != b"TT-PATH-" + bytes([family]):
        raise ValueError("Unexpected destination or data")
    return family, read_exact(stream, 8)


class Reply(BaseRequestHandler):
    def handle(self):
        try:
            self.request.settimeout(4)
            family, sequence = receive(self.request)
            self.request.sendall(b"\0\0TT-REPLY-" + bytes([family]) + sequence)
            self.server.receipts.put(family)
        except (ValueError, OSError):
            self.server.receipts.put(0)


@contextmanager
def responder():
    with TCPServer(("127.0.0.1", 0), Reply) as server:
        server.receipts = Queue()
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_address[1], server.receipts
        finally:
            server.shutdown()
            thread.join()
