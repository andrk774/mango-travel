"""Real local bookings and exports. Insurance expiry uses a deterministic provider response."""

import json
import os
import secrets
from datetime import date, timedelta

from agency_browser import main
from playwright.sync_api import expect, sync_playwright


def check(url, password, tmp):
    with sync_playwright() as w:
        browser = w.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        p = browser.new_page(viewport={"width": 360, "height": 810}, locale="ru-RU")
        staff = browser.new_page()
        p.set_default_timeout(7000)
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))

        def post(page, path, **data):
            r = page.request.post(
                url + "/api/" + path, data=data, headers={"X-Mango": "1"}
            )
            assert r.ok, (r.status, r.text())
            return r.json()

        post(staff, "auth", email="ops@example.org", password=password)
        post(p, "auth", email="client@example.org", password=password, register=True)
        tours = p.request.get(url + "/api/home").json()["tours"]

        def order(t):
            o = post(
                p,
                "orders",
                tour_id=t["id"],
                version=t["version"],
                start=t["dates"][0],
                people=1,
                name="Тест",
                phone="+70000000000",
                consent=True,
                key=secrets.token_hex(14),
            )
            post(staff, "orders/" + o["code"] + "/change", state="confirmed", version=1)
            return o["code"]

        def download(**expected):
            with p.expect_download() as saved:
                p.click("#trip-export [type=submit]")
            assert json.loads(saved.value.path().read_text()) == {
                "format": "MangoTravel/1",
                **expected,
            }

        t = tours[0]
        day = t["dates"][0]
        code = order(t)
        p.goto(url + "/account")
        p.click("[data-a=tripBudget]")
        p.fill("#trip-export [name=fee]", "500")
        p.fill("#trip-export [name=EUR]", "80")
        p.check("#trip-export [name=date]")
        expect(p.locator("#trip-export output")).to_contain_text(day)
        download(kind="budget", RUB=t["price"], fee=500, EUR=80, start=day)
        p.uncheck("#trip-export [name=date]")
        p.uncheck("#trip-export [name=tour]")
        p.fill("#trip-export [name=fee]", "")
        download(kind="budget", EUR=80)
        p.click("dialog [data-a=close]")
        doc = post(
            staff,
            f"trip/{code}/correction",
            event="example00",
            label="Экскурсия",
            amount=800,
        )
        draft = post(
            staff,
            f"trip/{code}/extract",
            message=f"Рейс SU 1234. С {day}T08:20+03:00 на {day}T09:20+03:00",
        )["draft"]
        post(staff, f"trip/{code}/flight/{draft['id']}", accept=True)
        for i in range(2):
            post(staff, f"trip/{code}/reimburse/{doc['id']}",event="r-example00",amount=300)
        p.goto(url + "/account?section=service")
        p.click("[data-a=tripRefund]")
        p.check("#trip-export [name=include]")
        download(kind="refund", doc=doc["id"], refund=800)
        p.check("#trip-export [name=parts]")
        download(kind="refund",doc=doc["id"],refund=800,parts=[{"doc":doc["id"],"id":1,"amount":300}])
        p.click("dialog [data-a=close]")
        p.click("[data-a=tripCover]")
        p.fill(
            "#trip-cover [name=until]",
            (date.fromisoformat(day) - timedelta(days=2)).isoformat(),
        )
        p.click("#trip-cover [type=submit]")
        expect(p.locator("#trip-cover output")).to_contain_text("на 2 дн.")
        p.click("dialog [data-a=close]")
        second = order(tours[1])
        company = tours[1]["price"] - 500
        post(staff, f"trip/{second}/allocation", company=company, upgrade=500)
        post(staff, f"trip/{second}/approve/company")
        p.reload()
        p.select_option("#service-code", second)
        p.click("[data-a=tripCompany]")
        p.check("#trip-export [name=business]")
        download(kind="business", company=company)
        p.uncheck("#trip-export [name=business]")
        p.check("#trip-export [name=pickhotel]")
        p.fill("#trip-export [name=hotel]","1500")
        p.fill("#trip-export [name=transport]","500")
        download(kind="business", company=1500,services={"hotel":1500})
        p.click("dialog [data-a=close]")
        quotes = []

        def reply(route):
            quotes.append(route.request.post_data_json)
            route.fulfill(json={"id": "fixture", "expires": 100, "offers": []})

        p.route("**/api/compare/quote", reply)
        p.evaluate("""() => {
          data.compare_insurance=true;
          const t=data.tours[0],day=t.dates[0];
          modal('Страховка','<form id="book">'+mangoCompare.insurancePanel(t,day,1)+'</form>');
          mangoCompare.bindInsurance(t,day,1);
        }""")
        p.check("#mc-consent")
        p.click("#mc-quote")
        expect(p.locator("#mc-offers")).to_contain_text("Расчёт на группу")
        p.click("#mc-quote")
        expect(p.locator("#mc-offers")).to_contain_text("согласие заново")
        expect(p.locator("#mc-consent")).not_to_be_checked()
        expect(p.locator("#mc-quote")).to_be_disabled()
        assert len(quotes) == 1
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main(check)
    print("PASS anonymised budget, refund, business, date and insurance renewal")
