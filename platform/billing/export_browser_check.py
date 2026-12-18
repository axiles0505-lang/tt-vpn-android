"""Verify the exact downloadable store without the trial, an SDK or a network."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from export_shop import export


def check():
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        path = Path(tmp) / "demo.html"
        contents = export().encode("utf-8")
        path.write_bytes(contents)
        browser = pw.chromium.launch(channel="chrome")
        try:
            for width in (360, 1120):
                page = browser.new_page(viewport={"width": width, "height": 780}, offline=True)
                page.set_default_timeout(8000)
                attempts, errors = [], []
                page.on("pageerror", lambda _: errors.append(True))
                page.on("request", lambda r: attempts.append(True)
                        if not r.url.startswith(("file:", "data:")) else None)
                page.goto(path.as_uri())
                page.wait_for_selector("#pay")
                assert "₽" in page.inner_text("#total")
                assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
                page.click("#pay")
                page.click("#cancel")
                assert page.is_visible("#pay") and not page.is_visible("#check")
                page.click("#pay")
                page.click("#confirm")
                page.click("#check")
                page.wait_for_selector("#how")
                first = page.inner_text("#subtitle")
                page.click("#mini")
                page.get_by_text("Демо · Telegram Mini App").wait_for()
                assert page.inner_text("#subtitle") == first
                page.check('input[value="d90"]')
                assert "★" in page.inner_text("#total")
                page.click("#pay")
                page.click("#confirm")
                page.click("#check")
                page.wait_for_selector("#how")
                renewed = page.inner_text("#subtitle")
                assert renewed != first
                page.click("#how")
                page.get_by_text("Демо не выдаёт действующую ссылку").wait_for()
                assert not page.locator("#content code").count()
                page.click("#close")
                page.click("#web")
                page.get_by_text("Демо · Android").wait_for()
                assert page.inner_text("#subtitle") == renewed
                page.reload()
                page.wait_for_selector("#pay")
                assert not page.is_visible("#how")
                assert not attempts and not errors
                page.close()
                print("Offline checkout, cancellation, renewal and reset passed", width)
        finally:
            browser.close()
        print("Offline HTML SHA-256", sha256(contents).hexdigest())


if __name__ == "__main__":
    check()
