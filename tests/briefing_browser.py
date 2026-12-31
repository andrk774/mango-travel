"""Mobile departure, accessibility and family flow under isolated demo accounts."""

import os
import secrets
from PIL import Image
import io
import wave
import shutil
from pathlib import Path
from datetime import date, timedelta

from agency_browser import main
from playwright.sync_api import expect, sync_playwright


def check(url, password, tmp):
    with sync_playwright() as w:
        browser = w.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        errors = []
        p, g = [
            browser.new_page(locale="ru-RU", viewport={"width": 360, "height": 800})
            for _ in range(2)
        ]
        for x in (p, g):
            x.set_default_timeout(4000)
            x.on("pageerror", lambda e: errors.append(str(e)))

        def post(page, path, **d):
            res = page.request.post(
                url + "/api/" + path, data=d, headers={"X-Mango": "1"}
            )
            assert res.ok, res.text()
            return res.json()

        post(p, "auth", email="ops@example.org", password=password)
        post(g, "auth", email="guest@example.org", password=password, register=True)
        t = g.request.get(url + "/api/home").json()["tours"][0]
        first = t["dates"][0]
        post(
            g,
            "orders",
            tour_id=t["id"],
            version=t["version"],
            start=first,
            people=2,
            name="Тест",
            phone="+70000000000",
            consent=True,
            key=secrets.token_hex(14),
        )
        section = f"?section=brief&trip={t['id']}-{first}"

        def go(page):
            page.goto(url + ("/admin" if page == p else "/account") + section)
            expect(page.locator("#bf-trip")).to_have_value(f"{t['id']}-{first}")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")

        def fill(f, **d):
            for k, v in d.items():
                f.locator(f"[name={k}]").first.fill(str(v))

        def submit(f):
            f.locator("[type=submit]").click()

        def save(page, f):
            with page.expect_response(
                lambda r: "/api/" in r.url and r.request.method == "POST"
            ) as r:
                submit(f)
            assert r.value.ok, r.value.text()
            expect(page.locator(".bf [role=status]")).to_have_text("Сохранено")

        go(p)
        f = p.locator("#bf-editor")
        fill(
            f,
            source="Справка",
            checked=date.today(),
            zone="Europe/Moscow",
            depart="16:50",
            arrival=date.fromisoformat(first) + timedelta(days=t["nights"] + 1),
            width=85,
            length=120,
            anchor="A",
            vehicle="Микроавтобус",
            rooms=4,
            twin=1,
            windows="Двор",
            entry=220,
            canteen=80,
            block="Б",
            road="200",
            stage="100",
            yard="Флигель",
            exit="Платформа > Выход 4 > Встреча",
            airport="Аэропорт, стыковка",
            minimum=55,
            airportSource="Расписание аэропорта",
        )
        f.locator("[data-add=days]").click()
        fill(
            f.locator(".bf-days"),
            day=1,
            title="Экскурсия",
            bus=2,
            free=3,
            visits=6,
            parallel="Парк",
            reunion="В 18 у входа",
            indoors="Музей",
            city="Псков",
            lat=57.82,
            lon=28.33,
            back="23:00",
            local="Местная остановка",
            phrase="Где выход?",
            task="Найди льва",
            transcript="Старинный дом",
        )
        f.locator("[data-add=pictures]").click()
        fill(f.locator(".bf-pictures"), day=1, alt="Три ступени")
        for i, kind in enumerate(
            [
                "парк",
                "крытый переход",
                "питьевой фонтанчик",
                "кафе",
                "музей",
                "в помещении",
            ]
        ):
            f.locator("[data-add=venues]").click()
            v = f.locator(".bf-venues").last
            v.locator("select").select_option(kind)
            fill(
                v,
                day=1,
                name=kind + " место",
                area="Тест",
                lat=57 + 0.12 * i,
                lon=28 + i * 0.15,
                source="Тест",
                checked=date.today(),
                work="1234567",
                opens="09:00",
                closes="17:00",
                holidays=first if kind == "музей" else "",
            )
        save(p, f)
        result = g.request.get(url + "/api/home").json()["cityDays"]
        assert result[str(t["id"])][first]["0"] == "Псков"
        beds = p.locator("#bf-beds")
        fill(beds, need=6)
        submit(beds)
        expect(beds.locator("output")).to_contain_text("— 3")
        go(g)
        expect(g.locator("#bf-body")).to_contain_text("Парк")
        walk = g.locator("#walk")
        for value in (
            "закат около",
            "Дорога · 200",
            "Сцена · 100",
            "Столовая",
            "музей · Тест · " + first + " · выходной",
        ):
            expect(walk).to_contain_text(value)
        walk.locator("[name=connectionMinutes]").fill("40")
        expect(walk.locator("#walk-gap")).to_contain_text(
            "на 15 мин · Расписание аэропорта"
        )
        for filt, good, bad in [
            ("Обед", "кафе", "парк"),
            ("В дождь", "в помещении", "музей"),
            ("Тень", "парк", "кафе"),
            ("Вода", "питьевой фонтанчик", "кафе"),
        ]:
            walk.locator("[name=type]").select_option(filt)
            expect(walk.locator("#walk-list")).to_contain_text(good)
            expect(walk.locator("#walk-list")).not_to_contain_text(bad)
        walk.locator("[name=scale]").press("ArrowRight")
        walk.locator("[data-stop]").press("Enter")
        expect(walk.locator("#walk-images img")).to_have_count(1)
        expect(walk.locator("[name=scale]")).to_have_value("101")
        walk.locator("[name=type]").select_option("")
        walk.locator("[name=meet]").fill("Фонтан <script>")
        with g.expect_download() as dl:
            walk.locator("#walk-family").click()
        assert "Фонтан &lt;script&gt;" in Path(dl.value.path()).read_text()
        if shutil.which("espeak-ng"):
            with g.expect_download(timeout=15000) as generated:
                walk.locator("#walk-save").click()
                expect(walk.locator("#walk-save")).to_be_enabled(timeout=10000)
                assert not walk.locator("[role=alert]").inner_text(), walk.locator(
                    "[role=alert]"
                ).inner_text()
            voice = browser.new_page()
            voice.context.set_offline(True)
            voice.set_content(Path(generated.value.path()).read_text())
            expect(voice.locator("body")).to_contain_text("Расшифровка · Старинный дом")
            expect(voice.locator("audio")).to_have_js_property("readyState", 4)
            assert voice.locator("audio").evaluate("a=>a.duration") > 0.25
            voice.close()
        b = io.BytesIO()
        with wave.open(b, "wb") as wv:
            wv.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            wv.writeframes(bytes(1600))
        walk.locator("[data-voice]").set_input_files(
            dict(name="voice.wav", mimeType="audio/wav", buffer=b.getvalue())
        )
        with g.expect_download() as dl:
            walk.locator("#walk-save").click()
        offline = browser.new_page()
        dl.value.save_as(Path(tmp) / "walk.html")
        offline.context.set_offline(True)
        offline.set_content((Path(tmp) / "walk.html").read_text())
        for value in (
            "Найди льва",
            "Выход 4",
            "Местная остановка",
            "Где выход?",
            "Старинный дом",
        ):
            expect(offline.locator("body")).to_contain_text(value)
        offline.wait_for_function("document.querySelector('audio').duration>0")
        offline.close()
        image = io.BytesIO()
        Image.new("RGB", (200, 100), "red").save(image, format="PNG")
        g.route(
            "**/pano-test.png",
            lambda r: r.fulfill(body=image.getvalue(), content_type="image/png"),
        )
        assert g.evaluate(
            "WalkGuide.panorama('/pano-test.png','Панорама',document.querySelector('#walk-save'))"
        )
        g.locator("dialog canvas").press("ArrowLeft")
        expect(g.locator(".bf-dialog")).to_contain_text("345°")
        g.locator("dialog canvas").press("Escape")
        mobility = g.locator("#bf-mobility")
        fill(mobility, width=90, length=115, anchor="A")
        submit(mobility)
        expect(mobility.locator("output")).to_contain_text("Нет совпадения")
        fill(mobility, width=79)
        submit(mobility)
        expect(mobility.locator("output")).to_contain_text("Совпадает")
        g.locator("[data-kids]").click()
        expect(g.locator(".bf-dialog")).to_contain_text("Экскурсия")
        expect(g.locator(".bf-dialog")).not_to_contain_text("Тест")
        g.locator(".bf-dialog [data-close]").click()
        photo = g.locator("[data-zoom]")
        photo.click()
        g.locator(".bf-dialog [data-plus]").click()
        g.locator(".bf-dialog [data-close]").click()
        expect(photo).to_be_focused()
        watch = g.locator("#bf-watch")
        watch.locator("[name=watch]").check()
        watch.locator("[data-pick]").check()
        fill(watch, note="Для себя")
        save(g, watch)
        expect(g.locator(".bf")).to_contain_text("Отмеченные снимки")
        ride = g.locator("[data-ride]")
        ride.locator("[name=adjacent]").check()
        fill(ride, child=1)
        save(g, ride)
        go(p)
        save(p, p.locator("[data-ride]"))
        go(g)
        expect(g.locator("[data-ride]")).to_contain_text("подтверждено")
        expect(g.locator("#bf-watch [name=note]")).to_have_value("Для себя")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main(check)
    print("PASS mobile departure briefing, consent, mobility, gallery and requests")
