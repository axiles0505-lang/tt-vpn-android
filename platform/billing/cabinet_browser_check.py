"""Exercise the stand-alone, read-only sample in a fresh Chrome context."""
from threading import Thread
from wsgiref.simple_server import make_server

from playwright.sync_api import sync_playwright

from demo_cabinet import ASSETS, make_demo_cabinet
from staging_check import QuietRequest


def exercise(browser, origin, width):
    page = browser.new_page(viewport={"width": width, "height": 780})
    errors, reads = [], []
    sample = origin + "/sample/subscription"
    allowed = {origin + path for path in ASSETS} | {sample}

    def local_only(route):
        req = route.request
        if (req.url not in allowed or req.method != "GET" or req.post_data is not None
                or "authorization" in req.headers):
            errors.append(True)
            route.abort()
            return
        if req.url == sample:
            reads.append(True)
            if len(reads) == 2:
                route.fulfill(status=503, body="{}")
                return
        route.continue_()

    page.set_default_timeout(8000)
    page.on("pageerror", lambda _: errors.append(True))
    page.route("**/*", local_only)
    page.goto(origin)
    assert page.locator("input").count() == 0
    button = page.get_by_role("button", name="Проверить подписку")
    button.focus()
    page.keyboard.press("Enter")
    page.get_by_text("Подписка закончилась").wait_for()
    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
    button.click()
    page.get_by_text("Не удалось получить статус", exact=False).wait_for()
    assert page.is_hidden("#subscription")
    button.click()
    page.get_by_text("Подписка закончилась").wait_for()
    assert page.evaluate("""() => !(localStorage.length || sessionStorage.length
        || document.cookie || location.search || location.hash)""")
    assert not errors and len(reads) == 3
    page.close()
    print("Read-only demo, keyboard, interruption and retry passed", width)


def check():
    with make_server("127.0.0.1", 0, make_demo_cabinet(), handler_class=QuietRequest) as server, \
            sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        worker.start()
        try:
            for width in (360, 1120):
                exercise(browser, f"http://127.0.0.1:{server.server_port}", width)
        finally:
            browser.close()
            server.shutdown()
            worker.join(3)


if __name__ == "__main__":
    check()
