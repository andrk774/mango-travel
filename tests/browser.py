"""Runs both sides of a booking against an isolated server and database."""

from pathlib import Path
from tempfile import TemporaryDirectory
import os
import socket
import subprocess
import sys
import time
import secrets
import urllib.request
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
shots = Path(os.getenv("TRAVEL_SHOTS", ROOT / "data/screens"))
shots.mkdir(exist_ok=True, parents=True)
with TemporaryDirectory() as tmp:
    if len(sys.argv) == 3 and sys.argv[1] == "--container":
        import re

        url = sys.argv[2]
        assert re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]+", url)
        pw = sys.stdin.read()
        assert pw
        proc = None
    else:
        from isolated_storage import fresh_storage

        storage = fresh_storage(tmp, backups=True)
        pw = secrets.token_urlsafe(18)
        storage.staff("manager@example.org", pw)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "server:app",
                "--port",
                str(port),
                "--no-access-log",
                "--log-level",
                "warning",
            ],
            cwd=ROOT,
        )
    errors = []
    try:
        for _ in range(60):
            try:
                if urllib.request.urlopen(url + "/health", timeout=1).status == 200:
                    break
            except OSError:
                time.sleep(0.12)
        with sync_playwright() as tool:
            browser = tool.chromium.launch(
                executable_path=os.getenv("CHROMIUM", "/usr/bin/chromium")
            )

            def new_page(w, h):
                p = browser.new_page(locale="ru-RU", viewport=dict(width=w, height=h))
                p.set_default_timeout(4500)
                p.on("pageerror", lambda err: errors.append(str(err)))
                return p

            def click(p, a):
                p.locator('[data-a="' + a + '"]').first.click()

            def shot(p, name):
                p.evaluate("document.fonts.ready")
                p.wait_for_timeout(180)
                p.screenshot(path=shots / (name + ".png"))

            p = new_page(1440, 1000)
            p.goto(url, wait_until="networkidle")
            assert "Каталог получен" in p.inner_text("#catalog-freshness")
            p.context.set_offline(True)
            expect(p.locator("#catalog-freshness")).to_contain_text("Нет соединения")
            p.context.set_offline(False)
            click(p, "refreshCatalog")
            expect(p.locator("#main")).to_have_attribute("aria-busy", "false")
            shot(p, "desktop")
            click(p, "match")
            p.fill("#match [name=query]", "Кападокия")
            p.click("#match [type=submit]")
            p.wait_for_selector(".mt-match")
            assert "Каппадокия" in p.inner_text("#shortlist")
            click(p, "close")
            click(p, "next")
            assert "Каппадокия" in p.inner_text("#where")
            click(p, "prev")
            click(p, "fav")
            p.locator('[data-a="fav"]').nth(1).click()
            p.click(".saved")
            click(p, "compare")
            assert p.locator("tbody tr").count() == 2
            click(p, "close")
            p.goto(url)
            p.set_viewport_size(dict(width=390, height=844))
            p.wait_for_selector(".tour")
            shot(p, "mobile")
            click(p, "destination")
            p.fill("#place-search", "Каппадокия")
            p.click("[data-a=place][data-id=Каппадокия]")
            click(p, "when")
            if (
                not p.locator("[data-a=day]:enabled.calendar").count()
                and not p.locator(".calendar button:enabled").count()
            ):
                p.click('[data-a=month][data-id="1"]')
            p.locator(".calendar button:enabled").first.click()
            click(p, "guests")
            p.click('[data-a=adjust][data-id="1"]')
            click(p, "acceptGuests")
            click(p, "search")
            p.wait_for_selector("#tours .tour")
            assert p.locator("#tours .tour").count() == 1
            p.locator(".tour .photo").first.click()
            p.wait_for_selector("#choose")
            assert p.input_value("#choose select[name=people]") == "3"
            p.set_viewport_size(dict(width=1280, height=960))
            shot(p, "tour")
            p.locator("[data-a=pin]").nth(1).click()
            p.wait_for_selector(".leaflet-popup")
            click(p, "allPins")
            p.locator(".mt-route").scroll_into_view_if_needed()
            shot(p, "route")
            p.click("#choose [type=submit]")
            p.fill("[name=name]", "Тестовый клиент")
            p.fill("[name=phone]", "+7 000 000-00-00")
            p.fill("[name=message]", "Тестовая заявка. Нужен трансфер.")
            p.check("[name=consent]")
            shot(p, "booking")
            p.click("#book [type=submit]")
            p.wait_for_selector(".success")
            code = p.inner_text(".success h2")
            p.click('dialog a[href="/account"]')
            p.wait_for_selector(".order")
            assert code in p.inner_text(".order")
            click(p, "login")
            click(p, "register")
            p.fill("#auth [name=email]", "client@example.org")
            p.fill("#auth [name=password]", secrets.token_hex(14))
            p.click("#auth button[type=submit]")
            p.wait_for_selector("[data-a=logout]")
            assert code in p.inner_text(".order")
            admin = new_page(1320, 900)
            admin.goto(url + "/admin")
            admin.fill("#auth [name=email]", "manager@example.org")
            admin.fill("#auth [name=password]", pw)
            admin.click("#auth button[type=submit]")
            admin.wait_for_selector("[data-a=order]")
            shot(admin, "admin")
            click(admin, "order")
            admin.select_option("#process select", "confirmed")
            admin.fill("#process [name=cost]", "145000")
            admin.fill("#process [name=expense]", "7500")
            admin.select_option("#process [name=manager]", "manager@example.org")
            admin.fill("#process [name=follow_up]", "2029-01-07T10:15")
            shot(admin, "crm")
            admin.fill("#process textarea", "Внутренняя заметка")
            admin.click("#process button[type=submit]")
            admin.wait_for_selector(".confirmed")
            p.reload()
            p.wait_for_selector(".confirmed")
            assert "Внутренняя заметка" not in p.content()
            for kind in ("calendar", "voucher", "contract"):
                with p.expect_download() as artifact:
                    p.click(f'.mt-files a[href$="/{kind}"]')
                blob = artifact.value.path().read_bytes()
                assert blob.startswith(
                    b"BEGIN:VCALENDAR" if kind == "calendar" else b"%PDF"
                )
            click(p, "document")
            assert "Копия сформирована" in p.inner_text("#dialog")
            assert "автоматически не обновляются" in p.inner_text("#dialog")
            p.pdf(path=shots / "itinerary.pdf", format="A4")
            click(p, "close")
            admin.click("[data-a=tab][data-id=clients]")
            admin.wait_for_selector("#list td")
            with admin.expect_download() as dl:
                click(admin, "export")
            assert "Тестовый клиент" in dl.value.path().read_text()
            admin.click("[data-id=stats]")
            admin.wait_for_selector(".metrics")
            assert "100%" in admin.inner_text(".metrics")
            assert "72200" in "".join(admin.inner_text(".mt-money").split())
            shot(admin, "analytics")
            admin.click("[data-id=ops]")
            admin.wait_for_selector("#feed-import")
            for width in [320, 390, 1280]:
                admin.set_viewport_size(dict(width=width, height=890))
                assert admin.evaluate("document.body.scrollWidth<=innerWidth"), width
            shot(admin, "suppliers")
            with admin.expect_download() as sample:
                click(admin, "sample")
            assert "example-01" in sample.value.path().read_text()
            with admin.expect_response("**/api/admin/jobs/backup") as backup:
                admin.click('[data-a="runJob"][data-id="backup"]')
            assert backup.value.ok
            admin.wait_for_selector(".mt-job small:has-text('Успешно')")
            admin.click("[data-id=tours]")
            click(admin, "newTour")
            for name, val in dict(
                title="Тестовый маршрут",
                place="Казань",
                country="Россия",
                price="21500",
                capacity="8",
                nights="2",
                dates="2090-06-01, 2090-06-03, 2090-06-07",
                program="Кремль\nСвияжск\nКазань",
                includes="Экскурсия",
                description="Пешеходная экскурсия по старому городу.",
            ).items():
                admin.fill("#tourForm [name=" + name + "]", val)
            admin.click("#tourForm summary:has-text('Условия отеля')")
            for key,val in dict(source="Отель",checked="2025-05-09",tripName="Парк",tripDay="2",
                                height="135",age="10",walks="20,30",warming="Есть",beds="2",
                                poolFrom="2090-06-01",poolTo="2090-06-06").items():
                admin.fill("[name=hotel_"+key+"]",val)
            admin.get_by_text("Доступность маршрута и пляжа",exact=True).click()
            admin.get_by_text("Вход в здание",exact=True).click()
            admin.select_option("[name=access_entrance_status]","ramp")
            admin.fill("[name=access_entrance_source]","Служба отеля")
            admin.fill("[name=access_entrance_checked]","2025-01-01")
            admin.fill("[name=access_entrance_width]","80")
            admin.get_by_text("Тарифы, поставщик и карта",exact=True).click()
            admin.fill(
                "#tourForm [name=points]", "Кремль | 55.8 | 49.1\nМузей | 55.7 | 49.2"
            )
            admin.fill(
                "#tourForm [name=rates]",
                "2090-06-01 | 1000 | 0\n2090-06-03 | 24000 | 4",
            )
            admin.set_input_files("#upload", ROOT / "public/img/rome.webp")
            admin.wait_for_selector('[name=image][value^="upload-"]:checked')
            admin.check("[name=active]")
            admin.click("#tourForm button[type=submit]")
            admin.get_by_text("Тестовый маршрут", exact=True).wait_for()
            row = admin.locator("#list tr").filter(has_text="Тестовый маршрут")
            assert "21500" in "".join(row.locator("td").nth(2).inner_text().split())
            p.goto(url + "/catalog?q=Казань&budget=22000")
            p.wait_for_selector("#tours .tour")
            click(p, "when")
            p.wait_for_selector(".calendar")
            assert p.locator(".calendar [data-id='2090-06-03']").is_disabled(), (
                "календарь предлагает заезд сверх бюджета"
            )
            assert p.locator(".calendar [data-id='2090-06-07']").is_enabled()
            p.goto(url + "/catalog?q=Казань&duration=7-9")
            click(p, "when")
            p.wait_for_selector(".calendar")
            assert p.locator(".calendar [data-a=day]:enabled").count() == 0
            print("PASS calendar budget and duration")
            p.goto(url + "/catalog?q=Казань")
            p.wait_for_selector(".tour h3")
            assert p.inner_text(".tour h3") == "Тестовый маршрут"
            assert "date=2090-06-07" in p.get_attribute(".tour .photo", "href")
            assert "21500" in "".join(p.inner_text(".tour .price").split())
            p.click("#planner summary")
            p.fill("#leave [name=startA]", "2090-06-02")
            p.fill("#leave [name=endA]", "2090-06-05")
            p.click("#leave .primary")
            assert "date=2090-06-03" in p.get_attribute(".tour .photo", "href")
            p.click("#planner summary")
            p.fill("#leave [name=exclude]", "2090-06-05")
            p.click("#leave .primary")
            assert not p.locator("#tours .tour").count()
            assert "2090-06-05" not in p.url
            p.click("#planner summary")
            p.fill("#leave [name=startB]", "2090-06-07")
            p.fill("#leave [name=endB]", "2090-06-09")
            p.click("#leave .primary")
            assert "date=2090-06-07" in p.get_attribute(".tour .photo", "href")
            p.click("#planner summary")
            p.click("#leave [type=reset]")
            p.select_option("#sort", "date")
            assert "date=2090-06-03" in p.get_attribute(".tour .photo", "href")
            assert "24000" in "".join(p.inner_text(".tour .price").split())
            p.locator(".tour .photo").first.click()
            p.wait_for_selector("#choose")
            assert p.input_value("#choose [name=start]") == "2090-06-03"
            p.click("#connection summary")
            p.fill("#connection [name=inAirport]", "SVO")
            p.fill("#connection [name=outAirport]", "DME")
            p.click("#connectionPlan button")
            assert "Смена аэропорта" in p.inner_text("#connectionReport")
            p.click("#family summary")
            p.fill("#family [name=localDOB]","2080-06-04")
            p.fill("#family [name=localHeight]","134")
            assert "Подходит по возрасту" in p.inner_text("#conditions")
            assert "Рост ниже" in p.inner_text("#conditions")
            assert "работает весь срок" in p.inner_text("#conditions")
            assert "2080" not in p.url
            p.click("#accessRoute summary")
            assert "Нет сведений" in p.locator("#accessRoute p").filter(has_text="Лифт").inner_text()
            p.fill("#accessRoute input","71")
            assert "9 см" in p.inner_text("#accessRoute output")
            p.fill("#accessRoute input","90")
            assert "нет запаса" in p.inner_text("#accessRoute output")
            assert "48000" in "".join(p.inner_text("#total").split())
            p.select_option("#choose [name=people]", "5")
            assert p.is_disabled("#choose button")
            p.select_option("#choose [name=start]", "2090-06-07")
            assert "закрыт на весь срок" in p.inner_text("#conditions")
            assert p.is_enabled("#choose button")
            assert "107500" in "".join(p.inner_text("#total").split())
            p.reload()
            assert p.input_value("#choose [name=start]") == "2090-06-07"
            assert p.input_value("#choose [name=people]") == "5"
            assert p.locator(".mt-pin").count() == 2
            click(admin, "editTour")
            admin.fill("[name=price]", "75600")
            admin.click("#tourForm button[type=submit]")
            admin.wait_for_selector("dialog", state="hidden")
            p.goto(url + "/account")
            p.wait_for_selector(".order")
            assert "224700" in "".join(p.inner_text(".order").split())
            print(
                "PASS guest → registration → staff confirmation → private receipt and print, CRM, CSV, analysis, tour creation/edit and immutable quote"
            )
            for page, path, sel in [
                (p, "/", ".home"),
                (p, "/catalog", "#tours"),
                (p, "/tour/1", "#choose"),
                (p, "/account", ".order"),
                (admin, "/admin", "#desk"),
            ]:
                page.goto(url + path)
                page.wait_for_selector(sel)
                for w in (320, 360, 390, 480, 640, 720, 768, 900, 1024, 1280, 1440):
                    page.set_viewport_size(dict(width=w, height=820))
                    assert page.evaluate("document.body.scrollWidth<=innerWidth"), (
                        path,
                        w,
                        page.evaluate("document.body.scrollWidth"),
                    )
            # Bind the new tour to the bundled feed, import it and cancel a partner request.
            admin.click("[data-a=tab][data-id=tours]")
            row.locator("[data-a=editTour]").click()
            admin.click("#tourForm summary:has-text('Условия отеля')")
            for key,val in dict(source="Отель",checked="2025-05-09",tripName="Парк",tripDay="2",
                                height="135",age="10",walks="20,30",warming="Есть",beds="2",
                                poolFrom="2090-06-01",poolTo="2090-06-06").items():
                admin.fill("[name=hotel_"+key+"]",val)
            admin.get_by_text("Доступность маршрута и пляжа",exact=True).click()
            admin.get_by_text("Вход в здание",exact=True).click()
            admin.select_option("[name=access_entrance_status]","ramp")
            admin.fill("[name=access_entrance_source]","Служба отеля")
            admin.fill("[name=access_entrance_checked]","2025-01-01")
            admin.fill("[name=access_entrance_width]","80")
            admin.get_by_text("Тарифы, поставщик и карта",exact=True).click()
            admin.fill("#tourForm [name=supplier]", "Тестовый поставщик")
            admin.fill("#tourForm [name=feed_key]", "example-01")
            admin.click("#tourForm button[type=submit]")
            admin.wait_for_selector("dialog", state="hidden")
            row.get_by_text("Нет свежего прайса", exact=False).wait_for()
            admin.click("[data-a=tab][data-id=ops]")
            admin.set_input_files("#feed-file", sample.value.path())
            admin.click("#feed-import button[type=submit]")
            admin.wait_for_selector("#feed-commit")
            assert "example-01" in admin.inner_text("#feed-review")
            with admin.expect_response("**/api/admin/feed?revision=*") as imported:
                admin.click("#feed-commit button[type=submit]")
            assert imported.value.ok and imported.value.json()["changed"] == 1
            p.goto(url + "/catalog?q=Казань")
            p.click(".tour .photo")
            p.get_by_text("Пока доступен только поиск", exact=False).wait_for()
            assert not p.locator("#choose").count()
            admin.goto(url + "/admin?section=suppliers")
            for name, value in {
                "booking": "1",
                "cancellation": "2",
                "refund": "3",
                "contact": "Дежурный",
            }.items():
                admin.fill(f'[data-operation="passport"] [name={name}]', value)
            admin.click('[data-operation="passport"] button')
            admin.click('[data-operation="check"] button')
            admin.get_by_text("Проверка отмены пройдена", exact=True).wait_for()
            admin.goto(url + "/admin")
            p.reload()
            assert "109800" in "".join(p.inner_text("#total").split())
            p.click("#choose [type=submit]")
            p.fill("#book [name=name]", "Проверка отмены")
            p.fill("#book [name=phone]", "+7 000 000-00-01")
            p.fill("#book [name=ages]", "8")
            p.check("#book [name=consent]")
            p.click("#book [type=submit]")
            p.wait_for_selector(".success")
            assert "Тестовый поставщик" in p.inner_text("dialog")
            assert p.locator("dialog [data-expiry]").count() == 0
            p.click('dialog a[href="/account"]')
            p.once("dialog", lambda d: d.accept())
            click(p, "cancel")
            p.wait_for_selector(".cancelled")
            assert p.locator(".confirmed").count() == 1
            admin.click("[data-a=tab][data-id=orders]")
            # The already open orders tab still shows the pre-booking snapshot
            # until the admin request completes. Filter only the refreshed list.
            expect(admin.locator("#list")).to_contain_text("Проверка отмены")
            admin.select_option("#stage", "cancelled")
            expect(admin.locator("#list")).to_contain_text("Проверка отмены")
            expect(admin.locator("#list")).not_to_contain_text("Тестовый клиент")
            admin.select_option("#stage", "mine")
            expect(admin.locator("#list")).to_contain_text("Тестовый клиент")
            expect(admin.locator("#list")).not_to_contain_text("Проверка отмены")
            with admin.expect_download() as csv:
                click(admin, "export")
            assert "Проверка отмены" not in csv.value.path().read_text()
            assert code in csv.value.path().read_text()
            print(
                "PASS operator feed, partner booking, cancellation, CRM filters and filtered CSV"
            )
            p.goto(url + "/favorites")
            p.wait_for_selector(".tour")
            assert p.locator(".tour").count() == 2
            p.locator("main [data-a=compare]").first.click()
            p.click("#compareServices summary")
            p.check("#diffOnly")
            p.locator("#compareServices .mt-window input").first.check()
            assert p.locator("#serviceRows article").count()==2
            assert "выбранные услуги" in p.inner_text("#serviceRows")
            p.locator("#dialog [data-a=close]").click()
            p.click("#teamPlans")
            p.click("#newGroup button")
            p.fill("#voteGroup [name=equipment]","Аптечка")
            p.click("#voteGroup button")
            p.wait_for_selector("#dialog .mt-note:has-text('Аптечка')")
            p.click("[data-group-op=invite]")
            assert len(p.inner_text("#dialog code"))>32
            p.once("dialog", lambda box: box.accept())
            p.click("[data-group-op=decide]")
            p.wait_for_selector("#dialog h3:has-text('Выбор организатора')")
            assert "голосов 1" in p.inner_text("#dialog")
            p.goto(url + "/account")
            click(p, "logout")
            p.wait_for_url(url + "/")
            p.goto(url + "/account")
            p.wait_for_selector(".empty")
            assert code not in p.content()
            p.evaluate("navigator.serviceWorker.ready.then(() => true)")
            p.context.set_offline(True)
            p.goto(url + "/account")
            assert "подключение к сети" in p.inner_text("body")
            assert code not in p.content()
            p.context.set_offline(False)
            p.reload()
            p.wait_for_selector(".empty")
            print("PASS favorites, logout, offline page and reconnection")
            assert not errors, errors
            browser.close()
            print("PASS 5 routes × 11 screen sizes, no page errors")
    finally:
        if proc:
            proc.terminate()
            proc.wait(timeout=5)
