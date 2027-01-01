"""Check staff controls against an isolated server with a synthetic price source."""

import json
import os
import shutil
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import agency_browser
from playwright.sync_api import expect, sync_playwright


def check(url, password, tmp):
    import storage

    if storage.DB.resolve().parent != Path(tmp).resolve():
        raise RuntimeError("Require isolated storage")

    today = datetime.now(UTC).date()
    departure = (today + timedelta(days=16)).isoformat()
    expiry = (today + timedelta(days=4)).isoformat()
    with storage.db(True) as c:
        c.execute(
            """UPDATE tours SET feed_key='testfeed',supplier='sample',synced_at=?,
            dates=?,rates=? WHERE id=(SELECT MIN(id) FROM tours WHERE active=1)""",
            (
                int(time.time()),
                json.dumps([departure]),
                json.dumps({departure: {"price": 10500, "capacity": 4}}),
            ),
        )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM") or shutil.which("chromium")
        )
        staff = browser.new_page(locale="ru-RU", viewport={"width": 390, "height": 844})
        staff.set_default_timeout(9000)
        errors = []
        staff.on("pageerror", lambda err: errors.append(str(err)))
        staff.on("dialog", lambda dialog: dialog.accept())
        assert staff.context.request.post(
            url + "/api/auth",
            data={"email": "ops@example.org", "password": password},
            headers={"X-Mango": "1"},
        ).ok
        staff.goto(url + "/admin")
        feed = staff.locator("#feedRecord")
        feed.get_by_text("Прайсы партнёров", exact=False).click()
        expect(feed).to_contain_text("testfeed")
        expect(feed).to_contain_text(departure)
        feed.locator("[type=number]").fill("9200")
        feed.locator("[type=date]").fill(expiry)
        feed.get_by_text("Установить временную цену").click()
        expect(feed.get_by_role("status")).to_contain_text("Сохранено")
        expect(feed).to_contain_text("действует")
        feed.locator("[type=time]").fill("15:30")
        feed.get_by_text("Записать график").click()
        expect(feed.get_by_role("status")).to_contain_text("Новый график")
        feed.get_by_text("Снять замену").click()
        expect(feed.get_by_role("status")).to_contain_text("Сохранено")
        expect(feed.get_by_text("Снять замену")).to_have_count(0)
        staff.click("[data-a=tab][data-id=ops]")
        desk = staff.locator("#office-desk")
        desk.locator("summary").first.click()
        select = desk.locator("select").first
        select.select_option("office-agency")
        desk.locator("[name=valid]").fill(expiry)
        desk.locator("[name=firms-until]").first.fill(departure)
        desk.locator("[type=submit]").click()
        result = desk.get_by_role("status")
        desk.get_by_text("Записать договор руководителя").click()
        expect(result).to_contain_text("Записан договор")
        desk.locator("[name=firms-discount]").first.fill("20")
        desk.locator("[type=submit]").click()
        desk.get_by_text("Подставить договор по коду агентства").click()
        expect(result).to_contain_text("Внесены условия с сервера")
        expect(desk.locator("[name=firms-discount]").first).to_have_value("0")
        # Preserve the detached print node just for Chromium's PDF renderer.
        staff.evaluate("""()=>{ window.print=()=>{
            window.printed=document.querySelector("body>.trip-print").cloneNode(true)
        }}""")
        desk.get_by_text("Печатать памятку").click()
        staff.evaluate("()=>document.body.append(window.printed)")
        assert "Экскурсия" in staff.evaluate("window.printed.textContent")
        if converter := shutil.which("pdftotext"):
            pdf = staff.pdf(format="A4")
            plain = subprocess.run(
                [converter, "-", "-"], input=pdf, capture_output=True, check=True
            ).stdout.decode()
            assert "Экскурсия" in plain and "8500" in plain, plain
            assert all(
                hidden not in plain for hidden in ("Закупка", "Комиссия", "4100", "%")
            ), plain
        staff.evaluate("()=>window.printed.remove()")
        desk.get_by_text("Сохранить вариант в очереди делегации").click()
        expect(result).to_contain_text("Смета1 · в очереди")
        desk.get_by_text("Проверить очередь делегации").click()
        expect(result).to_contain_text("Ожидают · Смета1")
        desk.locator("[name=services-amount]").first.fill("1")
        desk.locator("[type=submit]").click()
        desk.get_by_text("Открыть смету по коду").click()
        expect(result).to_contain_text("8000 ₽ за группу")
        desk.get_by_text("Подтвердить смету по коду").click()
        expect(result).to_contain_text("Смета1 · подтверждено")
        select.select_option("office-tax")
        desk.locator("[type=submit]").click()
        desk.get_by_text("Зафиксировать согласованные правила на сервере").click()
        expect(result).to_contain_text("Записана версия")
        desk.locator("[name=rules-source]").first.fill("Новая редакция")
        desk.locator("[type=submit]").click()
        desk.get_by_text("Открыть расчёт по коду").click()
        expect(result.locator("p").last).to_contain_text("Справочник А")
        select.select_option("office-guide")
        desk.locator("[name=travel]").fill("5")
        desk.locator("[type=submit]").click()
        desk.get_by_text("Зарезервировать команду на сервере").click()
        expect(result.locator("p").last).to_contain_text("Сохранено")
        desk.get_by_text("Прочитать ограничения площадки").click()
        expect(result.locator("p").last).to_contain_text("Вход через север")
        desk.get_by_text("Отменить назначение по коду").click()
        expect(result.locator("p").last).to_contain_text("Сохранено")
        desk.locator("[name=ref]").fill("Группа2")
        desk.locator("[type=submit]").click()
        desk.get_by_text("Зарезервировать команду на сервере").click()
        expect(result.locator("p").last).to_contain_text("Сохранено")
        desk.get_by_text("Записать отчёт по коду").click()
        expect(result.locator("p").last).to_contain_text("Сохранено")
        desk.locator("[name=delay]").fill("0")
        desk.locator("[name=story]").fill("33")
        desk.locator("[type=submit]").click()
        desk.get_by_text("Открыть отчёт гида по коду").click()
        expect(result.locator("p").last).to_contain_text(
            "опоздание 12 мин · рассказ 45 мин"
        )

        select.select_option("office-rooms")
        desk.locator("[name=limit]").fill("1")
        desk.locator("[type=submit]").click()
        expect(result).to_contain_text("14:00 · приём 1 · комнаты А1")
        expect(result).to_contain_text("14:20 · приём 2 · комнаты Б1")
        expect(desk.locator(".floor-duty")).to_contain_text("Дежурный")
        expect(desk.locator(".floor-duty")).to_contain_text("101 · А1")
        desk.get_by_text("Печатать для гостей только общий контакт").click()
        assert staff.evaluate("window.printed.textContent") == "Стойка в холле"
        desk.get_by_text("Печатать ведомость корпуса для сотрудников").click()
        internal = staff.evaluate("window.printed.textContent")
        assert "Г1" in internal and "Г2" not in internal and "Дежурный" not in internal

        select.select_option("office-report")
        desk.locator("[name=leads-offered]").nth(1).fill("2028-05-10")
        desk.locator("[name=asOf]").fill("11:05")
        desk.locator("[name=date]").fill("2028-05-02")
        desk.locator("[type=submit]").click()
        expect(result).to_contain_text(
            "З2 · без ответа сотрудника на 2028-05-02 11:05 · 65 раб. мин"
        )
        expect(result).to_contain_text("З1 · поступит после времени среза")
        desk.locator("[name=date]").fill("2028-05-10")
        desk.locator("[type=submit]").click()
        expect(result).to_contain_text("З1 · в день предложения")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    agency_browser.main(check)
    print(
        "PASS feed, price, schedule, quotes, PDF, taxes, guide report, check-in, guest copy and sales dates"
    )
