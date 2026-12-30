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
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main(check)
    print(
        "PASS Travel service, customer, agency, greeter, forced colours, accessibility, 320/390/1190"
    )
