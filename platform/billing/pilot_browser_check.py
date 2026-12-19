"""Private mobile website and Mini App against a real local HTTPS listener.
Only Telegram's client bridge and invitation credentials are fixtures; no external calls.
"""
from json import loads
from pathlib import Path
from urllib.parse import urlsplit
from shutil import which
import socket
import ssl
from urllib.request import urlopen
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright
from private_pilot import Pilot
from test_private_pilot import SECRET, launch


def check():
    with TemporaryDirectory() as tmp:
        root=Path(tmp); state=root/"private"; state.mkdir(mode=0o700)
        p=Pilot(state/"private-pilot.sqlite")
        member,code=p.invite(2,123456)
        _,other=p.invite()
        key,cert=root/"key.pem",root/"cert.pem"
        subprocess.run(["openssl","req","-x509","-newkey","ec","-pkeyopt","ec_paramgen_curve:prime256v1",
                        "-nodes","-days","1","-subj","/CN=localhost","-addext","subjectAltName=IP:127.0.0.1",
                        "-keyout",str(key),"-out",str(cert)],check=True,capture_output=True)
        secret=root/"test-bot";secret.write_bytes(SECRET);secret.chmod(0o600)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        origin=f"https://127.0.0.1:{port}"
        with subprocess.Popen([sys.executable,"-B",str(Path(__file__).with_name("private_pilot.py")),
                    "--state-dir",str(state),"serve","--origin",origin,"--cert",str(cert),"--key",str(key),
                    "--bot-token-file",str(secret),"--port",str(port)]) as process:
            try:
                for _ in range(100):
                    if process.poll() is not None: raise RuntimeError("local pilot exited")
                    try:
                        with urlopen(origin+"/pilot/",context=ssl.create_default_context(cafile=str(cert)),timeout=1) as resp:
                            assert resp.status==200
                        break
                    except OSError: time.sleep(.05)
                with sync_playwright() as pw:
                    exe=which("google-chrome") or which("chromium")
                    browser=pw.chromium.launch(executable_path=exe)
                    try:
                        def mobile():
                            c=browser.new_context(ignore_https_errors=True,viewport={"width":360,"height":780})
                            c.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
                            return c
                        # Headless tab activation differs across browsers. Drive the real
                        # visibility listener, without replacing fetch or the HTTPS backend.
                        def return_to_page(page):
                            page.evaluate("""() => {
                                for (const hidden of [true, false]) {
                                    Object.defineProperty(document, 'hidden', {configurable:true, value:hidden});
                                    document.dispatchEvent(new Event('visibilitychange'));
                                }
                                delete document.hidden;
                            }""")
                        web=mobile(); w=web.new_page();w.set_default_timeout(7000)
                        w.goto(origin+"/pilot/");w.get_by_label("Код приглашения").fill(code)
                        w.get_by_role("button",name="Открыть кабинет").click()
                        w.get_by_role("heading",name="Приглашение принято").wait_for()
                        w.get_by_role("button",name="Оставить заявку").click()
                        w.get_by_role("heading",name="Заявка получена").wait_for()
                        w.reload();w.get_by_role("heading",name="Заявка получена").wait_for()
                        assert not w.evaluate("document.cookie")
                        assert w.evaluate("document.documentElement.scrollWidth <= innerWidth")
                        assert not w.get_by_role("button",name="Оплатить").count()
                        print("Private website: one-use invitation, submit, refresh and HttpOnly session confirmed")

                        mini=mobile(); m=mini.new_page();m.set_default_timeout(7000)
                        # Stand in for the official bridge, never send real initData to any site.
                        sdk="https://telegram.org/js/telegram-web-app.js"
                        from json import dumps
                        proof=launch(123456,int(time.time()),"linked")
                        m.route(sdk,lambda route:route.fulfill(content_type="application/javascript",
                            body="window.Telegram={WebApp:{ready(){},initData:"+dumps(proof)+"}}"))
                        # Rehearse the same scoped payloads the operator receives. Do not send them.
                        plan=loads(Path(__file__).with_name("pilot_menu_example.json").read_text())
                        assert set(plan)=={"set","restore"}
                        apply,restore=plan["set"],plan["restore"]
                        assert set(apply)=={"chat_id","menu_button"}
                        assert apply["chat_id"]==123456 and restore=={"chat_id":123456,"menu_button":{"type":"default"}}
                        button=apply["menu_button"]
                        assert button=={"type":"web_app","text":"Кабинет TT VPN",
                                        "web_app":{"url":"https://pilot.example.invalid/pilot/mini"}}
                        # Keep all browser traffic inside the fixture. The document's route is the one launched.
                        m.goto(origin+urlsplit(button["web_app"]["url"]).path)
                        m.get_by_role("heading",name="Заявка получена").wait_for()
                        m.get_by_role("button",name="Отменить заявку").click()
                        m.get_by_role("heading",name="Приглашение принято").wait_for()
                        return_to_page(w)
                        w.get_by_role("heading",name="Приглашение принято").wait_for()
                        assert not mini.cookies() and not m.evaluate("sessionStorage.length || localStorage.length")
                        assert m.evaluate("document.documentElement.scrollWidth <= innerWidth")
                        assert p.pending()==[]
                        print("Mini App: documented single-chat button route, signed fixture, shared request and cancellation confirmed")

                        b=mobile().new_page();b.goto(origin+"/pilot/")
                        b.get_by_label("Код приглашения").fill(code);b.locator("form button").click()
                        b.get_by_text("Код не принят.",exact=False).wait_for()
                        b.get_by_label("Код приглашения").fill(other);b.locator("form button").click()
                        b.get_by_role("heading",name="Приглашение принято").wait_for()
                        w.get_by_role("button",name="Оставить заявку").click()
                        w.get_by_role("heading",name="Заявка получена").wait_for()
                        b.get_by_role("button",name="Обновить").click()
                        b.get_by_role("heading",name="Приглашение принято").wait_for()
                        cli=[sys.executable,"-B",str(Path(__file__).with_name("private_pilot.py")),
                             "--state-dir",str(state)]
                        def decide_current(value):
                            output=subprocess.check_output([*cli,"pending"],text=True).splitlines()
                            assert len(output)==1
                            ticket,observed,_=output[0].split()
                            assert observed==member
                            subprocess.run([*cli,"review",ticket,value],check=True,capture_output=True)
                            return ticket
                        old=decide_current("retry")
                        return_to_page(m)
                        m.get_by_role("heading",name="Заявка возвращена").wait_for()
                        m.get_by_role("button",name="Отправить заново").click()
                        m.get_by_role("heading",name="Заявка получена").wait_for()
                        assert subprocess.run([*cli,"review",old,"approved"],capture_output=True).returncode!=0
                        assert decide_current("approved")!=old
                        for page in [m,w]:
                            page.get_by_role("button",name="Обновить").click()
                            page.get_by_role("heading",name="Заявка одобрена").wait_for()
                            page.get_by_text("VPN-профиль ещё не выдан.",exact=False).wait_for()
                        b.get_by_role("button",name="Обновить").click()
                        b.get_by_role("heading",name="Приглашение принято").wait_for()
                        print("Private operator CLI: return, resubmission, stale-ticket denial and approval visible on both channels")
                        p.revoke(member)
                        for page in [w,m]:
                            return_to_page(page)
                            page.locator("#account").wait_for(state="hidden")
                        assert not p.pending()
                        mini_replay=mobile().new_page()
                        mini_replay.route(sdk,lambda route:route.fulfill(content_type="application/javascript",
                            body="window.Telegram={WebApp:{ready(){},initData:"+dumps(proof)+"}}"))
                        mini_replay.goto(origin+"/pilot/mini")
                        mini_replay.get_by_text("Вход не подтверждён.",exact=False).wait_for()
                        assert b.request.get(origin+"/sample/session").status==404
                        assert b.request.get(origin+"/v1/me/checkout").status==404
                        print("Both channels: isolation, reused invite denial, operator revocation and no checkout confirmed")
                    finally:
                        browser.close()
            finally:
                process.terminate()


if __name__=="__main__": check()
