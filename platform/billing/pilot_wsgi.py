"""Managed loopback-only HTTPS worker process for the private pilot, not the demo."""
import argparse
import os
from pathlib import Path
import ssl
import stat

from gunicorn.app.base import BaseApplication
from private_pilot import make_pilot, origin_parts, Pilot, private_dir


def private_file(path):
    if path.is_symlink():
        raise ValueError("private files may not be symlinks")
    details = path.stat()
    if not stat.S_ISREG(details.st_mode) or details.st_uid != os.geteuid() or details.st_mode & 0o077:
        raise ValueError("private files must be regular files readable only by the service user")


def application(state, origin, bot_token_file):
    origin_parts(origin)
    private_dir(state)
    db = state / "private-pilot.sqlite"
    if db.exists() or db.is_symlink():
        private_file(db)
    token = None
    if bot_token_file:
        private_file(bot_token_file)
        if bot_token_file.stat().st_size > 512:
            raise ValueError("invalid private bot token file")
        token = bot_token_file.read_bytes().strip()
        if not 16 <= len(token) <= 256:
            raise ValueError("invalid private bot token file")
    return make_pilot(Pilot(db), origin, token)


def tls_context(conf, make_default):
    context = make_default()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


class ManagedPilot(BaseApplication):
    def __init__(self, app, cert, key, port):
        self._app = app
        self._settings = {
            "bind": [f"127.0.0.1:{port}"],
            "certfile": str(cert), "keyfile": str(key), "ssl_context": tls_context,
            "preload_app": True, "workers": 2, "worker_class": "gthread", "threads": 4,
            "timeout": 25, "graceful_timeout": 15, "keepalive": 2,
            "forwarded_allow_ips": "", "secure_scheme_headers": {}, "proxy_protocol": False,
            "accesslog": None, "errorlog": "-", "loglevel": "warning",
        }
        # The site has no separate Gunicorn config file or custom env options.
        super().__init__("TT VPN private pilot WSGI")

    def load_config(self):
        for name,value in self._settings.items():
            self.cfg.set(name,value)

    def load(self):
        return self._app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("state-dir", "cert", "key"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--bot-token-file", type=Path)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be 1–65535")
    os.umask(0o077)
    private_file(args.key)
    app = application(args.state_dir, args.origin, args.bot_token_file)
    ManagedPilot(app,args.cert,args.key,args.port).run()


if __name__=="__main__":
    main()
