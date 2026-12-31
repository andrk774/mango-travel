"""Exercise the departure desk and separate client cabinet in Chromium."""

import os
import io
import json
from pathlib import Path
from PIL import Image
import secrets

from agency_browser import main
from playwright.sync_api import expect, sync_playwright


def check(url, password, tmp):
    with sync_playwright() as w:
        browser = w.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        p = browser.new_page(locale="ru-RU", viewport={"width": 360, "height": 800})
        client = browser.new_page(
            locale="ru-RU", viewport={"width": 320, "height": 800}
        )
        errors = []
        for page in [p, client]:
            page.set_default_timeout(4500)
            page.on("pageerror", lambda e: errors.append(str(e)))

        def post(page, path, **d):
            r = page.request.post(
                url + "/api/" + path, data=d, headers={"X-Mango": "1"}
            )
            assert r.ok, r.text()
            return r.json()

        post(p, "auth", email="ops@example.org", password=password)
        post(
            client, "auth", email="client@example.org", password=password, register=True
        )
        t = client.request.get(url + "/api/home").json()["tours"][0]
        order = post(
            client,
            "orders",
            tour_id=t["id"],
            version=t["version"],
            start=t["dates"][0],
            people=2,
            name="Тест",
            phone="+70000000000",
            consent=True,
            key=secrets.token_hex(14),
        )
        post(p, "orders/" + order["code"] + "/change", version=1, state="confirmed")
        p.goto(url + "/admin?section=journey")
        expect(p.locator("#mt-hub")).to_contain_text("К концу смены")

        def form(page, k):
            f = page.locator(f'[data-jd="{k}"]').first
            f.evaluate("e=>{if(e.closest('details'))e.closest('details').open=true}")
            return f

        def fill(f, k, v):
            f.locator(f"[name={k}]").fill(v)

        def submit(f):
            f.locator("[type=submit]").click()

        def send(page, k):
            with page.expect_response(
                lambda r: "/api/journey/" in r.url and r.request.method == "POST"
            ) as response:
                submit(form(page, k))
            assert response.value.ok, response.value.text()
            expect(page.locator(".jd [role=status]")).to_have_text("Сохранено")

        def tab(page, name):
            page.click(f'[data-jump="{name}"]')
            assert page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth+1"
            ), name

        send(p, "call")
        send(p, "hangup")
        p.context.set_offline(True)
        board = form(p, "board")
        board.locator("[name=seat1]").check()
        submit(board)
        expect(board.locator("[role=alert]")).to_contain_text("Без сети")
        p.context.set_offline(False)
        send(p, "board")
        expect(p.locator(".jd")).to_contain_text("на борту")
        writes = []
        p.on("request", lambda r: writes.append(r.url) if r.method == "POST" else None)
        delay = form(p, "delay")
        fill(delay, "planned", "23:50")
        submit(delay)
        expect(delay.locator("output")).to_contain_text("15 мин")
        expect(delay.locator("output")).to_contain_text("00:35")
        expect(delay.locator("output")).to_contain_text("Пассажир 2")
        expect(delay.locator("output")).to_contain_text(t["program"].splitlines()[0])
        assert not writes, writes
        tab(p, "funds")
        statement = form(p, "statement")
        fill(statement, "rows", "100000 1500\n100000 1503")
        submit(statement)
        expect(statement.locator("output")).to_contain_text("Строка 2")
        send(p, "transfer")
        expect(p.locator(".jd")).to_contain_text("не оплачен")
        tab(p, "docs")
        f = form(p, "documents")
        f.locator("[name=ticket]").check()
        send(p, "documents")
        packet = p.locator("[data-share=packet]")
        packet.evaluate("e=>e.closest('details').open=true")
        sample = io.BytesIO()
        Image.new("RGB", (40, 40), "blue").save(sample, "PNG")
        packet.locator("input").set_input_files(
            dict(name="ticket.png", mimeType="image/png", buffer=sample.getvalue())
        )
        with p.expect_navigation():
            packet.locator("button").click()
        tab(p, "docs")
        expect(p.locator("[data-share=retract]")).to_have_count(1)
        f = form(p, "voucher")
        for k, v in {
            "hotel": "Линия",
            "contact": "Стойка 1",
            "address": "Пример 1",
            "meeting": "11:00",
        }.items():
            fill(f, k, v)
        send(p, "voucher")
        tab(p, "cases")
        f = form(p, "terms")
        for k, v in {"outward": "AB", "inbound": "BC", "connection": "CD"}.items():
            fill(f, k, v)
        send(p, "terms")
        f = form(p, "segment")
        fill(f, "ref", "SEG1")
        fill(f, "terms", "Билет сохранён")
        send(p, "segment")
        f = form(p, "segment_release")
        expect(f.locator("xpath=..")).to_contain_text("CD")
        fill(f, "ref", "SEG2")
        f.locator("[name=reviewed]").check()
        send(p, "segment_release")
        expect(p.locator(".jd")).to_contain_text("Отмечено снятие AB")
        tab(p, "metrics")
        f = form(p, "charter")
        submit(f)
        expect(f.locator("output")).to_contain_text("91 кресел")
        client.goto(url + "/account?section=journey")
        expect(client.locator(".jd")).to_contain_text("Линия")
        expect(client.locator("[data-jump=shift]")).to_have_count(0)
        names_sent = []
        client.on(
            "request",
            lambda r: names_sent.append(r.url) if r.method == "POST" else None,
        )
        f = form(client, "names")
        fill(f, "original", "ANNA")
        fill(f, "printed", "ANNAH")
        submit(f)
        expect(f.locator("[role=alert]")).to_contain_text("подтвердите")
        f.locator("[name=verified]").check()
        submit(f)
        expect(f.locator("output")).to_contain_text("5 ·")
        expect(f.locator("mark")).to_have_count(2)
        expect(f.locator("mark").last).to_have_text("H")
        fill(f, "original", "ЁЛКА")
        expect(f.locator("[name=verified]")).not_to_be_checked()
        expect(f.locator("output")).to_be_empty()
        fill(f, "printed", "ЁКА")
        f.locator("[name=verified]").check()
        submit(f)
        expect(f.locator("mark")).to_have_count(2)
        expect(f.locator("mark").first).to_have_text("Л")
        fill(f, "printed", "Е\u0308лка")
        submit(f)
        expect(f.locator("output")).to_have_text("Написание совпадает")
        assert not names_sent, names_sent
        submit(form(client, "packet"))
        expect(client.locator("#jd-passenger")).to_contain_text("Место 1")
        submit(form(client, "languages"))
        expect(client.locator("#jd-print")).to_contain_text("late check-in")
        import fitz

        with fitz.open(stream=client.pdf(format="A4"), filetype="pdf") as pdf:
            assert len(pdf) == 1, len(pdf)
            page = pdf[0].get_text()
            assert all(x in page for x in ["Стойка 1", "Пример 1", "11:00"]), page
        client.evaluate("window.print=()=>window.printCalled=true")
        client.click("[data-jump=print]")
        assert client.evaluate("window.printCalled")
        send(client, "accept")
        tab(client, "cases")
        expect(client.locator(".jd")).to_contain_text("Бесплатно до")
        archive = client.locator('a[href*="/contract/"]').first
        archive.evaluate("e=>e.closest('details').open=true")
        with client.expect_download() as download:
            archive.click()
        assert (
            json.loads(Path(download.value.path()).read_text())["version"]["outward"]
            == "AB"
        )
        f = form(client, "dispute")
        fill(f, "reason", "Сверить")
        send(client, "dispute")
        tab(client, "funds")
        expect(client.locator(".jd")).to_contain_text("Неоплата не отменит")
        p.goto(url + "/admin")
        p.locator("[data-a=order]").first.click()
        p.locator("#dialog-todo summary").click()
        d = p.locator("#dialog-promise")
        fill(d, "task", "Ответить после поездки")
        fill(d, "contact", "Оператор")
        fill(d, "due", "2026-01-01T10:00")
        submit(d)
        expect(d.locator("output")).to_contain_text("Обещание записано")
        p.locator("#dialog-todo a").click()
        expect(p.locator(".jd")).to_contain_text("Ответить после поездки")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main(check)
    print(
        "PASS shift, offline boarding, pricing, statement, client voucher, terms, dispute and charter"
    )
