"""End-to-end local check with an optional checkout of Super Bot."""

import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from agency_browser import main
from playwright.sync_api import sync_playwright, expect


def check(url, password, tmp):
    def call_bot(pin):
        if len(sys.argv) < 2:
            return
        repo = Path(sys.argv[1]).resolve()
        subprocess.run(
            [repo / ".venv/bin/python", "tests/travel_loopback.py"],
            input=json.dumps([url, os.environ["TRIP_CHAT_SECRET"], pin]),
            text=True,
            check=True,
            cwd=repo,
            env={**os.environ, "PYTHONPATH": str(repo)},
        )

    with sync_playwright() as w:
        browser = w.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        guest, staff = [
            browser.new_page(viewport={"width": 375, "height": 812}) for _ in range(2)
        ]
        errors = []
        for p in [guest, staff]:
            p.on("pageerror", lambda exc: errors.append(str(exc)))
            p.set_default_timeout(5500)

        def post(page, path, **body):
            r = page.request.post(
                url + "/api/" + path, headers={"X-Mango": "1"}, data=body
            )
            assert r.ok, r.status
            return r.json()

        post(staff, "auth", email="ops@example.org", password=password)
        post(guest, "auth", register=True, email="test@example.org", password=password)
        t = guest.request.get(url + "/api/home").json()["tours"][0]
        post(
            guest,
            "orders",
            tour_id=t["id"],
            version=t["version"],
            start=t["dates"][0],
            people=1,
            name="Анна",
            phone="+70000000000",
            consent=True,
            key=secrets.token_hex(18),
        )
        guest.goto(url + "/account")
        guest.click("[data-trip-chat]")
        guest.click("#tripLink")
        expect(guest.locator("#tripKey")).to_contain_text("/trip ")
        call_bot(guest.inner_text("#tripKey").split()[-1])
        guest.click("dialog [data-a=close]")
        expect(guest.locator("#tripKey")).to_have_text("")
        guest.click("[data-trip-chat]")
        if len(sys.argv) > 1:
            expect(guest.locator("#tripState")).to_have_text("Поездка подключена.")
        staff.goto(url + "/admin")
        staff.click("[data-a=order]")
        assert "UTC" in staff.evaluate("tripCallTime(1704067200,'Missing/BrowserAlias')")
        assert "2024-01-01 00:00" in staff.evaluate("tripCallTime(1704067200,'Missing/BrowserAlias')")
        assert not staff.evaluate("chatEntry({has_account:0, code:'guest'}, true)")
        assert not guest.evaluate("""chatEntry({start:"2000-01-01", nights:2, state:"confirmed"})""")
        staff.click("[data-trip-chat]")
        if len(sys.argv) > 1:
            expect(staff.locator("dialog")).to_contain_text("Europe/Moscow")
            expect(staff.locator("dialog")).to_contain_text("трансфер 5")
            expect(staff.locator("dialog")).to_contain_text("проживание 3")
        staff.select_option("#tripArrange [name=baggage]", "search")
        staff.click("#tripArrange [type=submit]")
        expect(staff.locator("dialog")).not_to_be_visible()
        staff.click("[data-a=order]")
        staff.click("[data-trip-chat]")
        staff.click("#guideManage")
        staff.fill("#chatGuide textarea","Проверьте часы работы музея.\nУточните правила фотосъёмки.")
        staff.check("#chatGuide [name=approved]")
        staff.click("#chatGuide [type=submit]")
        expect(staff.locator("dialog")).not_to_be_visible()
        guest.click("#tripCompanion")
        expect(guest.locator("#guide-p-2")).to_contain_text("фотосъёмки")
        guest.check('[data-phrase][value=city]')
        guest.click("#phraseSave")
        expect(guest.locator("#hostResult")).to_have_text("Сохранено")
        guest.click("#hostIssue")
        expect(guest.locator("#hostResult")).to_contain_text("/trip host ")
        call_bot("host "+guest.inner_text("#hostResult").split()[-1])
        guest.click("#hostOff")
        expect(guest.locator("#hostStatus")).to_contain_text("отозвано")
        guest.click("dialog [data-a=close]")
        guest.click("[data-trip-chat]")
        guest.click("#tripOff")
        expect(guest.locator("#tripKey")).to_contain_text("отозван")
        expect(guest.locator("#tripState")).to_have_text("Поездка не подключена.")
        call_bot("")
        assert not errors, errors
        browser.close()
    print("PASS Travel consent, desk, revoke", "and bot" if len(sys.argv) > 1 else "")


if __name__ == "__main__":
    os.environ["TRIP_CHAT_SECRET"] = secrets.token_hex(32)
    main(check)
