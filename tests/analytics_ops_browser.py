"""Exercise real local pages, including an unresponsive assistant with a virtual clock."""

import os
import secrets
from pathlib import Path

import agency_browser
from playwright.sync_api import expect, sync_playwright


def check(url, password, tmp):
    import storage

    if storage.DB.resolve().parent != Path(tmp).resolve():
        raise RuntimeError("Browser tests require a fresh temporary database")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        staff = browser.new_page(locale="ru-RU")
        guest = browser.new_page(locale="ru-RU", viewport={"width": 390, "height": 844})
        errors = []
        for p in (staff, guest):
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.set_default_timeout(7500)
        api = guest.context.request
        catalog = api.get(url + "/api/home").json()
        t = catalog["tours"][0]
        h = {"X-Mango": "1"}
        response = api.post(
            url + "/api/orders",
            data={
                "name": "Тест",
                "phone": "+70000000000",
                "consent": True,
                "people": 2,
                "key": secrets.token_hex(12),
                "tour_id": t["id"],
                "start": t["dates"][0],
                "version": t["version"],
            },
            headers=h,
        )
        assert response.ok, response.text()
        with storage.db(True) as c:
            c.execute(
                "UPDATE orders SET paid=1,state='confirmed',refunded=1,payment='test'"
            )
        assert staff.context.request.post(
            url + "/api/auth",
            data={"email": "ops@example.org", "password": password},
            headers=h,
        ).ok
        staff.goto(url + "/admin")
        staff.click("[data-a=tab][data-id=checks]")
        expect(staff.locator("#review-queue")).to_contain_text("Итог отличается")
        staff.click("[data-a=escalateReview]")
        expect(staff.locator("#review-queue")).to_contain_text("Передано на сверку")
        staff.fill("#margin-test [name=unit]", "500")
        staff.fill("#margin-test [name=change]", "10")
        staff.click("#margin-test button[type=submit]")
        expect(staff.locator("#margin-summary")).to_contain_text("Изменение маржи")
        expect(staff.locator(".verify-grid")).to_contain_text("Пройдено 6 из 6")
        staff.wait_for_selector("#toast", state="hidden")
        for width in (1190, 390, 320):
            staff.set_viewport_size({"width": width, "height": 900})
            staff.evaluate("document.fonts.ready")
            assert staff.evaluate("document.documentElement.scrollWidth<=innerWidth")
            if os.getenv("TRAVEL_CHECK_SHOTS"):
                staff.locator(".verify-grid").screenshot(
                    path=Path(os.environ["TRAVEL_CHECK_SHOTS"]) / f"checks-{width}.png"
                )
        staff.fill("#margin-test [name=change]", "12")
        expect(staff.locator("#margin-summary")).to_be_empty()
        guest.clock.install()
        guest.route(
            "**/api/home", lambda route: route.fulfill(json={**catalog, "ai": True})
        )
        pending = []
        guest.route("**/api/assistant", lambda route: pending.append(route))
        guest.goto(url + f"/catalog?people=3&date={t['dates'][0]}&budget=200000")
        guest.click('[data-a="match"]')
        guest.fill("#match [name=query]", t["place"])
        guest.fill("#match [name=min_nights]", str(t["nights"]))
        guest.select_option("#match [name=category]", t["category"])
        state = guest.eval_on_selector(
            "#match", "f=>Object.fromEntries(new FormData(f))"
        )
        assert (
            state["people"] == "3"
            and state["start"] == t["dates"][0]
            and state["budget"] == "200000"
        )
        guest.fill("#ask textarea", "Какой маршрут выбрать?")
        with guest.expect_request("**/api/assistant"):
            guest.click("#ask [type=submit]")
        guest.clock.fast_forward(16000)
        expect(guest.locator("#answer")).to_contain_text("Истекло время ожидания")
        pending[0].abort()
        guest.click("#fallback-match")
        expect(guest.locator("#shortlist")).to_contain_text(t["title"])
        assert state == guest.eval_on_selector(
            "#match", "f=>Object.fromEntries(new FormData(f))"
        )
        assert len(api.get(url + "/api/mine").json()) == 1
        assert len(pending) == 1 and not errors, errors
        browser.close()


if __name__ == "__main__":
    agency_browser.main(check)
    print(
        "PASS review, margin, assistant checks, 15 s timeout, preserved search, 320/390/1190"
    )
