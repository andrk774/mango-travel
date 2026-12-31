"""Two temporary Uvicorn servers, real Compare APIs and Chromium. No live integrations."""

import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BANK = Path(os.getenv("MANGO_BANK_PATH", ROOT.parent / "mango-bank")).resolve()


@contextmanager
def serve(folder, module, **config):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {
        k: os.environ[k]
        for k in ("PATH", "LANG", "HOME", "SYSTEMROOT", "LD_LIBRARY_PATH")
        if k in os.environ
    }
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            module + ":app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
            "--log-level",
            "warning",
        ],
        cwd=folder,
        env={**env, **config},
    )
    url = f"http://127.0.0.1:{port}"
    try:
        with httpx.Client(trust_env=False, timeout=1) as client:
            for _ in range(140):
                if proc.poll() is not None:
                    raise RuntimeError(module + " failed to start")
                try:
                    if client.get(url + "/health").status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError(module + " startup timeout")
        yield url
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def run():
    if not (BANK / "compare.py").is_file():
        raise SystemExit(
            "Set MANGO_BANK_PATH to a local Mango Bank checkout with Compare."
        )
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(TemporaryDirectory()))
        token = secrets.token_urlsafe(32)
        bank = stack.enter_context(
            serve(BANK, "main", BANK_HOME=str(tmp / "bank"), MANGO_COMPARE_TOKEN=token)
        )
        path = tmp / "travel.db"
        travel = stack.enter_context(
            serve(
                ROOT,
                "server",
                TRAVEL_DB=str(path),
                TRAVEL_DEMO="1",
                MANGO_COMPARE_URL=bank,
                MANGO_COMPARE_TOKEN=token,
            )
        )
        bank_db = stack.enter_context(
            closing(sqlite3.connect(tmp / "bank/bank.db", isolation_level=None))
        )
        db = stack.enter_context(closing(sqlite3.connect(path, isolation_level=None)))
        toolkit = stack.enter_context(sync_playwright())
        browser = toolkit.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        stack.callback(browser.close)
        p = browser.new_page(locale="ru-RU", viewport={"width": 390, "height": 844})
        p.set_default_timeout(7500)

        def capture(title, who):
            folder = os.getenv("TRAVEL_COMPARE_SHOTS")
            if folder:
                dest = Path(folder)
                dest.mkdir(exist_ok=True, parents=True)
                p.evaluate("document.fonts.ready")
                who.evaluate('e=>e.scrollIntoView({block:"center",behavior:"instant"})')
                p.screenshot(path=dest / (title + ".png"))

        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.goto(travel + "/catalog?utm_source=telegram")
        p.select_option("#sort", "total")
        card = p.locator(".tour .photo").first
        old = int(card.get_attribute("data-trip-price"))
        tour_id = int(card.get_attribute("href").split("/tour/")[1].split("?")[0])
        db.execute(
            "UPDATE tours SET price=price+100, version=version+1 WHERE id=?", (tour_id,)
        )
        card.click()
        expect(p.locator("#mc-price")).to_contain_text("Стоимость тура изменилась")
        p.click('#mc-layout [value="calendar"]')
        expect(p.locator("#mc-month")).to_be_visible()
        capture("travel-calendar", p.locator("#mc-month"))
        p.locator('#mc-month button[data-date][aria-pressed="true"]').click()
        p.click('#mc-layout [value="list"]')
        expect(p.locator("#mc-month")).to_be_hidden()
        p.click("#choose [type=submit]")
        p.fill("#book [name=name]", "Тест путешествия")
        p.fill("#book [name=phone]", "+70000000000")
        p.fill("#book [name=ages]", "8")
        p.check("#book [name=consent]")
        p.click("#book [type=submit]")
        assert db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
        p.check("#mc-agree")
        assert p.is_disabled("#mc-quote")
        p.check("#mc-consent")
        p.click("#mc-quote")
        expect(p.locator(".mc-offer")).to_have_count(4)
        p.check('[name="mc-option"][value="0"]')
        p.fill("#book [name=ages]", "10")
        expect(p.locator(".mc-offer")).to_have_count(0)
        p.click("#mc-quote")
        p.check('[name="mc-option"][value="1"]')
        for w in [320, 390, 1152]:
            p.set_viewport_size({"width": w, "height": 840})
            assert p.evaluate(
                "document.body.scrollWidth<=innerWidth && document.querySelector('dialog').scrollWidth<=document.querySelector('dialog').clientWidth"
            ), w
            if w == 390:
                capture("travel-insurance", p.locator(".mc-insurance"))
        assert token not in p.content()
        bank_db.execute("UPDATE compare_trips SET expires=0")
        p.click("#book [type=submit]")
        expect(p.locator("#book [role=alert]")).to_contain_text("Повторите расчёт")
        assert db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
        expect(p.locator("#mc-consent")).not_to_be_checked()
        expect(p.locator("#mc-quote")).to_be_disabled()
        p.check("#mc-consent")
        p.click("#mc-quote")
        p.check('[name="mc-option"][value="2"]')
        p.click("#book [type=submit]")
        p.click('dialog a[href="/account"]')
        expect(p.locator(".order")).to_contain_text("учебная страховка")
        assert db.execute(
            "SELECT total,previous,accepted,amount FROM orders JOIN compare_orders c ON orders.id=c.order_id JOIN compare_policies i ON i.order_id=orders.id"
        ).fetchone()[:3] == (old + 200, old, old + 200)
        assert (
            db.execute(
                "SELECT COUNT(*) FROM compare_visits WHERE tour_id=? AND source='telegram' AND opened=1",
                (tour_id,),
            ).fetchone()[0]
            == 1
        )
        assert db.execute(
            "SELECT count(*),sum(chosen),sum(saved),sum(seen) FROM compare_quotes"
        ).fetchone() == (3, 3, 1, 3)
        p.goto(travel + f"/tour/{tour_id}?start=2000-01-01")
        p.click('#mc-layout [value="calendar"]')
        p.select_option("#choose select[name=people]", "3")
        expect(p.locator("#choose [type=submit]")).to_be_disabled()
        expect(p.locator("#choose [role=alert]")).to_contain_text(
            "Прежняя дата недоступна"
        )
        p.locator("#mc-month button[data-date]").first.click()
        expect(p.locator("#choose [type=submit]")).to_be_enabled()
        day = p.input_value("#choose select[name=start]")
        with p.expect_response(travel + "/api/home"):
            p.click("[data-a=refreshCatalog]")
        expect(p.locator("#main")).to_have_attribute("aria-busy", "false")
        expect(p.locator("#choose select[name=start]")).to_have_value(day)
        expect(p.locator("#choose select[name=people]")).to_have_value("3")
        p.goto(travel + "/catalog")
        p.locator(".tour [data-a=fav]").first.click()
        p.locator(".tour [data-a=fav]").nth(1).click()
        p.click("#mc-shortlist [data-a=compare]")
        p.select_option("#dialog select[name=people]", "3")
        prices = p.locator(".mc-table [data-trip-price]").evaluate_all(
            "a=>a.map(link=>Number(link.dataset.tripPrice))"
        )
        assert len(prices) == 2 and prices == sorted(prices)
        assert (
            p.locator(".mc-table [data-trip-price]")
            .first.get_attribute("href")
            .endswith("people=3")
        )
        capture("travel-compare", p.locator("#dialog"))
        p.set_viewport_size({"width": 390, "height": 844})
        assert p.evaluate(
            "document.querySelector('.mc-table').scrollWidth<=document.querySelector('.mc-table').clientWidth"
        )
        capture("travel-compare-mobile", p.locator("#dialog"))
        assert not errors, errors
        print(
            "PASS Mango Travel + Mango Bank · price, consent, dates, age change, expiry, resubmission, mobile, account"
        )


if __name__ == "__main__":
    run()
