"""One fixed VLESS/TCP exchange per address family. Never opens an outbound socket."""
from contextlib import contextmanager
from ipaddress import ip_address
import json
from queue import Queue
from socketserver import BaseRequestHandler, TCPServer
from threading import Event, Thread
from uuid import UUID

PROBE = "com.ttvpn.tunnelprobe"
PORT = 38746
SECOND_PORT = 38747
# A public test identifier, shared only by this generated profile and its stub.
IDENTITY = UUID("00000000-0000-4000-8000-000000000001")
TARGETS = {4: "192.0.2.77", 6: "2001:db8::77"}
LABEL = "TT Local Path"
SECOND_LABEL = "TT Alternate Path"


def profile():
    config = {
        "log": {"disabled": True},
        "dns": {"servers": [{"type": "udp", "tag": "local", "server": "127.0.0.1",
                             "server_port": 38744}], "final": "local"},
        "inbounds": [{"type": "tun", "address": ["172.19.0.1/30", "fdfe:dcba:9876::1/126"],
                      "auto_route": True, "stack": "gvisor", "include_package": [PROBE],
                      "route_address": ["192.0.2.77/32", "2001:db8::77/128"]}],
        "outbounds": [{"type": "vless", "tag": "fixture", "server": "127.0.0.1",
                       "server_port": PORT, "uuid": str(IDENTITY)}],
        "route": {"auto_detect_interface": True, "final": "fixture"},
    }
    items = [{"label": LABEL, "config": json.dumps(config)}]
    config["outbounds"][0]["server_port"] = SECOND_PORT
    items.append({"label": SECOND_LABEL, "config": json.dumps(config)})
    return json.dumps({"format": "tt-vpn-servers", "version": 1, "items": items}).encode()


def read_exact(stream, size):
    data = bytearray()
    while len(data) < size:
        part = stream.recv(size - len(data))
        if not part:
            raise ValueError("Incomplete frame")
        data.extend(part)
    return bytes(data)


def receive(stream, *, delayed=False):
    # Version 0, fixed ID, no options, TCP, port 3080. Accept literal addresses only.
    expected = b"\0" + IDENTITY.bytes + b"\0\1" + (3080).to_bytes(2, "big")
    if read_exact(stream, len(expected)) != expected:
        raise ValueError("Unexpected frame")
    family = {b"\1": 4, b"\3": 6}.get(read_exact(stream, 1))
    if family is None:
        raise ValueError("Unsupported address")
    target = ip_address(TARGETS[family]).packed
    prefix = b"TT-LATE-" if delayed else b"TT-PATH-"
    if read_exact(stream, len(target)) != target or read_exact(stream, 9) != prefix + bytes([family]):
        raise ValueError("Unexpected destination or data")
    return family, read_exact(stream, 8)


class Reply(BaseRequestHandler):
    def handle(self):
        self.server.phase = "accepted"
        try:
            self.request.settimeout(8)
            if self.server.control:
                self.server.control = False
                if read_exact(self.request, 8) != b"TT-LOCAL":
                    raise ValueError("Invalid control")
                family = "local"
                self.request.sendall(b"Y")
            else:
                delayed = self.server.hold_next.is_set()
                family, sequence = receive(self.request, delayed=delayed)
                # Only a complete, validated request counts as a peer outage.
                # Return without a response and let TCPServer close this stream.
                if self.server.disconnect.is_set():
                    if delayed:
                        raise ValueError("Overlapping peer faults")
                    self.server.phase = "disconnected"
                    self.server.receipts.put(("disconnect", family))
                    return
                reply = b"\0\0TT-REPLY-" + bytes([family]) + sequence
                if delayed:
                    self.server.hold_next.clear()
                    self.server.waiting.set()
                    if not self.server.release.wait(24):
                        raise ValueError("Timed out waiting for handoff")
                    try:
                        self.request.sendall(reply)
                    except (ConnectionResetError, BrokenPipeError):
                        self.server.receipts.put("old stream closed")
                    else:
                        self.server.receipts.put("late send attempted")
                    return
                self.request.sendall(reply)
            self.server.phase = "sent"
            self.server.receipts.put(family)
            # Keep the reverse stream alive until the reader closes its side.
            if self.request.recv(1):
                raise ValueError("Extra payload")
        except (ValueError, OSError) as exc:
            self.server.phase = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            self.server.receipts.put(0)


@contextmanager
def responder(*, control=False):
    with TCPServer(("127.0.0.1", 0), Reply) as server:
        server.phase = "idle"
        server.control = control
        server.disconnect = Event()
        server.hold_next = Event()
        server.waiting = Event()
        server.release = Event()
        server.receipts = Queue()
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.release.set()
            server.shutdown()
            thread.join()
