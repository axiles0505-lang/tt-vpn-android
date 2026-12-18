"""Loopback-only mobile viewport check with the runner's Chrome."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from wsgiref.simple_server import make_server

from playwright.sync_api import sync_playwright
from staging_check import QuietRequest
from store_demo import Trial


def check(on_phone=None):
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

                def issue():
                    page.get_by_text("Получить код для Android").click()
                    # The storefront intentionally forbids string evaluation. Wait
                    # on a public status, never a selector containing the code.
                    page.get_by_text("Введите код на тестовом устройстве").wait_for()
                    value = page.locator("#content code").text_content()
                    if not value or len(value) != 35 or not value.startswith("TT-"):
                        raise RuntimeError("Missing or incomplete demo code")
                    return value

                for mode in ("web", "mini"):
                    page.click("#" + mode)
                    page.click("#how")
                    page.get_by_text("Проверить передачу серверов").click()
                    page.get_by_text("Получено профилей — 2").wait_for()
                    if on_phone:
                        on_phone(trial, mode, issue)
                    else:
                        issue()
                    page.click("#close")
                    page.locator("#content code:empty").wait_for(state="attached")
                    print(mode, "received two synthetic profiles")

                inventory = trial.inventory
                try:
                    # Lose capacity between opening the sheet and requesting a code.
                    page.click("#how")
                    trial.inventory = lambda: []
                    page.get_by_text("Получить код для Android").click()
                    page.get_by_text("Список серверов временно недоступен").wait_for()
                    page.locator("#content code:empty").wait_for(state="attached")
                    page.click("#close")
                    for mode in ("web", "mini"):
                        page.click("#" + mode)
                        page.get_by_text("Подписка сохранена").wait_for()
                        page.locator("#how").wait_for(state="hidden")
                        page.locator("#pay").wait_for(state="hidden")
                finally:
                    trial.inventory = inventory
                page.click("#reload")
                page.wait_for_selector("#how")
                page.get_by_text("Подписка активна").wait_for()
                print("Both storefronts recovered after unavailable inventory")
            finally:
                browser.close()
                server.shutdown()


if __name__ == "__main__":
    check()
