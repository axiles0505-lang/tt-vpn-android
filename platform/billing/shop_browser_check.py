"""Loopback-only mobile viewport check with the runner's Chrome."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from wsgiref.simple_server import make_server

from playwright.sync_api import sync_playwright
from staging_check import QuietRequest
from store_demo import Trial


def check():
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        trial = Trial(Path(tmp) / "demo.db")
        with make_server("127.0.0.1", 0, trial, handler_class=QuietRequest) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            origin = f"http://127.0.0.1:{server.server_port}"
            browser = pw.chromium.launch(channel="chrome")
            try:
                page = browser.new_page(viewport={"width": 360, "height": 780})
                page.route("**/*", lambda route: route.continue_()
                           if route.request.url.startswith(origin + "/") else route.abort())
                page.set_default_timeout(10000)
                page.goto(origin)
                page.click("#pay")
                page.click("#confirm")
                page.wait_for_selector("#check")
                assert trial.verify() == "confirmed"
                page.click("#check")
                for mode in ("web", "mini"):
                    page.click("#" + mode)
                    page.click("#how")
                    page.get_by_text("Проверить передачу серверов").click()
                    page.get_by_text("Получено профилей — 2").wait_for()
                    page.click("#close")
                    print(mode, "received two synthetic profiles")
            finally:
                browser.close()
                server.shutdown()


if __name__ == "__main__":
    check()
