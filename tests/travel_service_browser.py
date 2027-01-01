"""Check real client and manager flows against the isolated Travel test server."""

import os
import re
import secrets
from pathlib import Path

from agency_browser import main
from playwright.sync_api import expect, sync_playwright


def check(url, password, tmp):
    with sync_playwright() as tool:
        browser = tool.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        staff, client, guide = [
            browser.new_page(locale="ru-RU", viewport={"width": 390, "height": 844})
            for _ in range(3)
        ]
        errors = []

        def send(page, route, value):
            result = page.context.request.post(
                url + "/api/" + route, data=value, headers={"X-Mango": "1"}
            )
            assert result.ok, result.status
            return result.json()

        for page, name in [(staff, "ops"), (client, "travel"), (guide, "guide")]:
            page.set_default_timeout(6000)
            page.on("pageerror", lambda error: errors.append(str(error)))
            send(
                page,
                "auth",
                {
                    "email": name + "@example.org",
                    "password": password,
                    "register": page != staff,
                },
            )
        t = client.context.request.get(url + "/api/home").json()["tours"][0]
        day = t["dates"][0]
        code = send(
            client,
            "orders",
            {
                "tour_id": t["id"],
                "version": t["version"],
                "start": day,
                "people": 1,
                "name": "Тест",
                "phone": "+70000000000",
                "consent": True,
                "key": secrets.token_hex(14),
            },
        )["code"]
        send(staff, f"orders/{code}/change", {"state": "confirmed", "version": 1})
        staff.goto(url + "/admin?section=service")
        client.goto(url + "/account?section=service")
        for page in (staff, client):
            expect(page.locator("#service-code")).to_have_value(code)
        staff.select_option("#trip-dialog [data-compose] select[name=kind]", "decision")
        staff.fill("#trip-dialog [data-compose] input[name=body]", "Встреча у фонтана")
        staff.click("#trip-dialog [data-compose] button")
        expect(staff.locator("#trip-dialog [data-message]")).to_contain_text("Встреча у фонтана")
        client.click("#service-refresh")
        client.select_option("#trip-dialog [data-vote] select", "agree")
        client.click("#trip-dialog [data-vote] button")
        expect(client.locator("#trip-dialog [data-message]").last).to_contain_text("Согласие")
        staff.click("#trip-dialog summary:has-text('От остановки')")
        staff.fill("#trip-dialog [name=steps]", "Вокзал | 55.71 | 37.61\nВход № 2 | 55.72 | 37.62")
        staff.click("#trip-dialog [data-walk] button")
        expect(staff.locator("#trip-dialog [data-scheme] svg")).to_have_count(1)
        staff.click("#trip-dialog summary:has-text('Учебные талоны')")
        staff.click("#trip-dialog [data-meal] button")
        expect(staff.locator("#trip-dialog [data-redeem]")).to_have_count(1)
        staff.click("#trip-dialog summary:has-text('Учебные талоны')")
        staff.click("#trip-dialog [data-redeem] button")
        expect(staff.locator("#trip-dialog")).to_contain_text("выдано 1 из 1")
        client.click("#service-refresh")
        client.click("#trip-dialog summary:has-text('От остановки')")
        expect(client.locator("#trip-dialog [data-scheme] a")).to_have_attribute("href","geo:55.72,37.62?q=55.72,37.62")
        with client.expect_download() as saved:
            client.click("#trip-dialog [data-scheme] button")
        assert "Вход № 2" in saved.value.path().read_text()
        staff.fill("#gear-list [name=name]", "Лыжи № 1")
        staff.fill("#gear-list [name=parts]", "Лыжи, Палки")
        staff.click("#gear-list button[type=submit]")
        expect(staff.locator("#gear-list summary")).to_contain_text("Лыжи")
        client.click("#service-refresh")
        client.click("#gear-list summary")
        client.click("#gear-list button[type=submit]")
        expect(client.locator("#gear-list details")).to_contain_text("Бронь №")
        editor=browser.new_page(storage_state=staff.context.storage_state())
        editor.set_default_timeout(6000)
        editor.goto(url+"/admin")
        editor.wait_for_selector("[data-id=tours]")
        editor.evaluate("editTour(desk.tours[0])")
        editor.click("#tourForm summary:has-text('Предпросмотр карточки')")
        editor.fill("#tourForm [name=title]","Т"*90)
        editor.fill("#tourForm [name=includes]","Питание <test>")
        editor.fill("#tourForm [name=program]","Старый заезд 2001-01-01\n"+"слово "*18)
        editor.fill("#tourForm [name=description]","Обзор")
        expect(editor.locator("#publication-view > p > s").first).to_have_text("Т"*56)
        expect(editor.locator("#publication-view")).to_contain_text("Изменено · Что включено")
        expect(editor.locator("#publication-view")).to_contain_text("День 2 · 6 с")
        expect(editor.locator("#publication-view")).to_contain_text("обзор 1 с")
        expect(editor.locator("#publication-view")).to_contain_text("Проверьте прошедшие даты")
        expect(editor.locator("#publication-view test")).to_have_count(0)
        editor.click("summary:has-text('Правила редакции')")
        editor.fill("[data-rule=name] [name=alias]","Обзор")
        editor.fill("[data-rule=name] [name=preferred]","Рассказ")
        editor.click("[data-rule=name] button")
        expect(editor.locator("#publication-view a")).to_have_text("обзор → Рассказ")
        editor.close()
        tourist = browser.new_page(viewport={"width":320,"height":740})
        tourist.on("pageerror",lambda err:errors.append(str(err)))
        tourist.set_default_timeout(7000)
        tourist.goto(url+"/tour/"+str(t["id"]))
        tourist.click("#route-checks summary")
        for name in tourist.locator("#route-checks select option").evaluate_all("list=>list.map(x=>x.value)"):
            tourist.select_option("#route-checks select",name)
            tourist.click("#route-checks button")
            expect(tourist.locator("#route-checks output p").first).to_be_visible()
            if name=="mealplan":
                expect(tourist.locator("#route-checks canvas")).to_be_visible()
                expect(tourist.locator("#route-checks output a")).to_have_count(2)
            assert tourist.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
        tourist.click("#bike-check summary")
        tourist.set_input_files("#bike-track",{"name":"bad.json","mimeType":"application/json","buffer":b"{}"})
        expect(tourist.locator("#bike-check [aria-live]")).to_contain_text("участков")
        tourist.evaluate("match()")
        tourist.fill("#match [name=query]",t["place"])
        tourist.click("#match button[type=submit]")
        expect(tourist.locator("#shortlist .mt-match").first).to_contain_text(t["place"])
        tourist.locator("#shortlist [data-exclude]").first.click()
        expect(tourist.locator("#shortlist .mt-match").filter(has_text=t["place"])).to_have_count(0)
        tourist.close()
        client.select_option("[name=route]", index=1)
        client.check("[name=consent]")
        client.click("[data-trip=handoff] button")
        msg = client.locator("[data-trip=handoff] output")
        expect(msg).to_contain_text("Одноразовый номер")
        number = re.search(r"\d{16}", msg.inner_text())[0]
        staff.fill("[name=number]", number)
        staff.click("[data-trip=redeem] button")
        expect(staff.locator("[data-trip=redeem] output")).to_contain_text(t["place"])
        staff.fill(
            "[name=message]", f"Рейс SU 1234. С {day}T08:20+03:00 на {day}T09:20+03:00"
        )
        staff.click("[data-trip=extract] button")
        expect(staff.locator("#mt-hub mark")).to_have_text("SU 1234")
        staff.get_by_text("Предложить туристу", exact=True).click()
        expect(staff.locator("#mt-hub")).to_contain_text("Ожидает согласия")
        client.click("#service-refresh")
        client.emulate_media(forced_colors="active")
        diff = client.locator("#mt-hub article")
        expect(diff).to_contain_text("08:20 UTC+03:00")
        expect(diff).to_contain_text("09:20 UTC+03:00")
        tree = diff.aria_snapshot()
        assert "Было" in tree and "Новое время" in tree and tree.count("UTC+03:00") == 2
        client.get_by_text("Согласиться", exact=True).click()
        expect(diff).to_contain_text("Согласовано")
        client.emulate_media(forced_colors="none")
        staff.get_by_text("Разделить расходы командировки").click()
        staff.fill("[name=company]", str(t["price"] - 5000))
        staff.fill("[name=upgrade]", "5000")
        staff.click("[data-trip=allocation] button")
        staff.get_by_text("Подтвердить долю компании", exact=True).click()
        expect(staff.locator("#mt-hub a[download]")).to_have_count(1)
        client.click("#service-refresh")
        client.get_by_text("Подтвердить личную доплату").click()
        expect(client.locator("#mt-hub a[download]")).to_have_count(2)
        client.get_by_text("Отменить улучшение номера").click()
        expect(client.locator("#mt-hub a[download]")).to_have_count(3)
        for name, value in {
            "email": "guide@example.org",
            "representative": "Алёна",
            "place": "У окна",
            "moment": day + "T09:00+03:00",
            "backup": "Стойка 10",
        }.items():
            staff.fill(f"[data-trip=meeting] [name={name}]", value)
        staff.click("[data-trip=meeting] button")
        expect(staff.locator("[data-trip=meeting] [name=place]")).to_have_value("")
        client.click("#service-refresh")
        expect(client.locator("#mt-hub")).to_contain_text("Алёна")
        client.select_option("[name=topic]", "meeting")
        client.click("[data-trip=urgent] button")
        expect(client.locator("[data-trip=urgent] output")).to_contain_text("Стойка 10")
        guide.goto(url + "/account?section=service")
        guide.get_by_text("Показать состав группы").click()
        expect(guide.locator('[data-trip^="group/"] output')).to_contain_text("Т.")
        staff.select_option("[name=photo]", t["image"])
        staff.fill("[name=holder]", "Организатор")
        staff.fill("[name=expires]", "2035-03-01T19:00")
        staff.click("[data-trip=license] button")
        expect(staff.locator("#mt-hub")).to_contain_text("История прав · 1")
        staff.select_option("[name=tours]", [str(t["id"])])
        staff.click("[data-trip=batch] button")
        expect(staff.locator("#mt-hub")).to_contain_text("Пакет №")
        for page in (client, staff):
            for width in (320, 390, 1190):
                page.set_viewport_size({"width": width, "height": 960})
                page.evaluate("document.fonts.ready")
                assert page.evaluate(
                    "document.documentElement.scrollWidth<=window.innerWidth"
                ), width
                if os.getenv("TRIP_SHOTS"):
                    page.screenshot(
                        path=Path(os.environ["TRIP_SHOTS"])
                        / f"service-{'client' if page == client else 'staff'}-{width}.png",
                        full_page=True,
                    )
        client.goto(url + "/catalog")
        client.click("[data-a=match]")
        client.get_by_text("Передать подбор оператору").click()
        expect(client.locator("dialog [data-trip=handoff]")).to_be_visible()
        current=client.context.request.get(url+"/api/home").json()["tours"]
        original=next(item for item in current if item["id"]==t["id"])
        alt=next(row["image"] for row in current if row["image"]!=original["image"])
        payload={k:v for k,v in original.items() if k not in {"id","slots","cityDays","promo","search_only"}}
        send(staff,"admin/tours/"+str(t["id"]),{**payload,"image":alt,"active":True,"featured":True})
        client.goto(url+"/catalog")
        card=client.locator(f'[data-tour-id="{t["id"]}"] img').first
        expect(card).to_have_attribute("src",client.evaluate("pic=>photo(pic)",alt))
        cover=card.get_attribute("src")
        client.goto(url+"/tour/"+str(t["id"]))
        expect(client.locator(".tour-layout .cover")).to_have_attribute("src",cover)
        client.click("#tour-correction summary")
        client.fill("#tour-correction [name=excerpt]",original["description"][:32])
        client.fill("#tour-correction [name=note]","Уточните дату")
        client.click("#tour-correction button")
        expect(client.locator("#tour-correction")).to_contain_text("Отправлено редактору")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main(check)
    print(
        "PASS Travel service, customer, agency, greeter, forced colours, accessibility, 320/390/1190"
    )
