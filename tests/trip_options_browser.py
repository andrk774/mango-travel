"""Exercise traveller, staff, offline viewer, PDF and logout in a local browser."""

import os
import secrets
from datetime import date, timedelta

from agency_browser import main
from playwright.sync_api import expect, sync_playwright


def check(url, password, tmp):
    with sync_playwright() as engine:
        browser = engine.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        staff, client, guide = [
            browser.new_context(
                locale="ru-RU", viewport={"width": 320, "height": 820}
            ).new_page()
            for _ in range(3)
        ]
        errors = []

        def send(page, endpoint, data):
            response = page.context.request.post(
                url + "/api/" + endpoint, data=data, headers={"X-Mango": "1"}
            )
            assert response.ok, (endpoint, response.status)
            return response.json()

        for p, user in [(staff, "ops"), (client, "owner"), (guide, "guide")]:
            p.on("pageerror", lambda err: errors.append(str(err)))
            p.set_default_timeout(9000)
            send(
                p,
                "auth",
                {
                    "email": user + "@example.org",
                    "password": password,
                    "register": p != staff,
                },
            )
        tour = client.context.request.get(url + "/api/home").json()["tours"][0]
        day = tour["dates"][0]
        code = send(
            client,
            "orders",
            {
                "tour_id": tour["id"],
                "version": tour["version"],
                "start": day,
                "people": 1,
                "name": "Гость",
                "phone": "+70000000000",
                "consent": True,
                "key": secrets.token_hex(14),
            },
        )["code"]
        send(staff, f"orders/{code}/change", {"state": "confirmed", "version": 1})
        path = f"trip/{code}/"
        send(
            staff,
            path + "meeting",
            {
                "email": "guide@example.org",
                "representative": "Екатерина",
                "place": "Выход 8",
                "moment": day + "T09:00+03:00",
                "backup": "Стойка 10",
            },
        )
        staff.goto(url + "/admin?section=service")
        client.goto(url + "/account?section=service")
        expect(client.locator("#service-code")).to_have_value(code)
        client.check("[data-trip=reserve] [name=approve]")
        client.click("[data-trip=reserve] button")
        expect(client.locator("#mt-hub")).to_contain_text("Исходный резерв")
        send(
            staff,
            path + "correction",
            {"event": "tour-123", "amount": 3000, "label": "Экскурсия"},
        )
        staff.click("#service-refresh")
        staff.check("[data-trip=settle] [name=approve]")
        staff.click("[data-trip=settle] button")
        expect(staff.locator("#mt-hub")).to_contain_text("Расчёт закрыт")
        client.get_by_text("Подготовить заявку", exact=True).click()
        client.fill("[name=provider]", "ТестТелеком")
        client.fill("[name=fee]", "79")
        client.fill("[name=exclusions]", "Аренда")
        client.check("[data-trip=pause] [name=approve]")
        client.click("[data-trip=pause] button")
        expect(client.locator("textarea[readonly]")).to_contain_text("ТестТелеком")
        new = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
        rev = send(
            staff,
            path + "extract",
            {"message": f"Рейс SU 1234 с {day}T10:30+03:00 на {new}T09:30+03:00"},
        )["draft"]["id"]
        send(staff, path + f"flight/{rev}", {"accept": True})
        client.click("#service-refresh")
        client.get_by_text("Согласиться", exact=True).click()
        expect(client.locator("#mt-hub")).to_contain_text("Пересмотрите даты")
        expect(client.locator("[data-trip=pause] [name=approve]")).not_to_be_checked()
        expect(client.locator("textarea[readonly]")).to_have_count(0)
        client.check("[data-trip=pause] [name=approve]")
        client.click("[data-trip=pause] button")
        expect(client.locator("textarea[readonly]")).to_contain_text(new)
        client.get_by_text("Удалить черновик", exact=True).click()
        expect(client.locator("textarea[readonly]")).to_have_count(0)
        expect(client.get_by_text("Подготовить заявку", exact=True)).to_be_visible()
        assert client.evaluate("document.documentElement.scrollWidth<=innerWidth")
        phrase = secrets.token_urlsafe(16)
        client.fill("[name=phrase]", phrase)
        client.click("[data-trip=offline] button")
        expect(client.locator("[data-trip=offline] output")).to_contain_text(
            "Копия сохранена"
        )
        assert client.evaluate(
            "tripVault.read().then(r => !!r.box && !r.pdf && !r.code)"
        )
        assert not client.evaluate(
            "caches.keys().then(async ks=> (await Promise.all(ks.map(async k=>(await (await caches.open(k)).keys()).map(r=>r.url)))).flat().some(u=>u.includes('/api/')))"
        )
        viewer = client.context.new_page()
        viewer.set_default_timeout(7000)
        viewer.on("pageerror", lambda err: errors.append(str(err)))
        viewer.goto(url + "/static/offline.html")
        # Delay an actual successful response until the viewer has removed the
        # copy. Both tabs still use the same session.
        assert client.evaluate(
            """async ([code, phrase]) => {
              const request = window.fetch;
              let received;
              const ready = new Promise(resolve => received = resolve);
              const gate = new Promise(resolve => window.releaseSave = resolve);
              window.fetch = async (...args) => {
                const response = await request(...args);
                if (args[0].endsWith("/offline")) {
                  received(response.ok);
                  await gate;
                }
                return response;
              };
              window.saveResult = tripVault.save(data.vault, code, phrase)
                .then(() => true, () => false)
                .finally(() => window.fetch = request);
              return Promise.race([ready, window.saveResult.then(() => false)]);
            }""",
            [code, phrase],
        )
        viewer.click("#remove")
        expect(viewer.locator("#status")).to_contain_text("Сохранённых копий нет")
        assert not client.evaluate("() => {releaseSave(); return saveResult}")
        assert not client.evaluate("tripVault.read().then(r => !!r.box)")
        client.evaluate(
            "([code, phrase]) => tripVault.save(data.vault, code, phrase)",
            [code, phrase],
        )
        client.context.set_offline(True)
        viewer.goto(url + "/account")
        expect(viewer.locator("#unlock")).to_be_visible()
        viewer.fill("#unlock input", "wrong password")
        viewer.click("#unlock button")
        expect(viewer.locator("#status")).to_contain_text("Проверьте пароль")
        viewer.fill("#unlock input", phrase)
        viewer.click("#unlock button")
        expect(viewer.locator("#title")).to_contain_text(code)
        expect(viewer.locator("#meeting")).to_contain_text("Стойка 10")
        expect(viewer.locator("#status")).to_contain_text("Последняя сверка")
        expect(viewer.locator("#route")).to_contain_text(new)
        with viewer.expect_download() as pending:
            viewer.click("#download")
        assert pending.value.path().read_bytes().startswith(b"%PDF")
        assert viewer.evaluate("document.documentElement.scrollWidth<=innerWidth")
        client.context.set_offline(False)
        client.goto(url + "/account")
        # Losing the logout response must not leave a readable local copy.
        client.route("**/api/logout", lambda route: route.abort())
        client.click("[data-a=logout]")
        expect(client.locator("body")).to_contain_text("Сервер не подтвердил выход")
        expect(viewer.locator("#status")).to_contain_text("Сохранённых копий нет")
        assert code not in viewer.content()
        client.unroute("**/api/logout")
        # Some embedded browsers expose storage events without BroadcastChannel.
        client.context.add_init_script("delete window.BroadcastChannel")
        client.reload()
        viewer.goto(url + "/static/offline.html")
        expect(client.locator("[data-a=logout]")).to_be_visible()
        expect(viewer.locator("#status")).to_contain_text("Сохранённых копий нет")
        client.evaluate(
            "([code, phrase]) => tripVault.save(data.vault, code, phrase)",
            [code, phrase],
        )
        expect(viewer.locator("#unlock")).to_be_visible()
        viewer.fill("#unlock input", phrase)
        viewer.click("#unlock button")
        expect(viewer.locator("#title")).to_contain_text(code)
        client.click("[data-a=logout]")
        client.wait_for_url(url + "/")
        expect(viewer.locator("#status")).to_contain_text("Сохранённых копий нет")
        assert code not in viewer.content()
        client.context.set_offline(True)
        viewer.goto(url + "/static/offline.html")
        expect(viewer.locator("#status")).to_contain_text("Сохранённых копий нет")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main(check)
    print(
        "PASS Travel hold, pause, offline save, locked vault and PDF access, logout clearing"
    )
