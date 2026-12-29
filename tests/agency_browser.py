"""Exercise two local browsers and an isolated database. No remote connections."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

import httpx
from PIL import Image
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check(url, password, tmp):
    with sync_playwright() as tool:
        browser = tool.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        staff = browser.new_page(
            locale="ru-RU", viewport={"width": 1190, "height": 900}
        )
        guest = browser.new_page(locale="ru-RU", viewport={"width": 390, "height": 844})
        errors = []
        for p in (staff, guest):
            p.set_default_timeout(8000)
            p.on("pageerror", lambda err: errors.append(str(err)))
        api = guest.context.request
        headers = {"X-Mango": "1"}
        t = api.get(url + "/api/home").json()["tours"][0]
        booking = api.post(
            url + "/api/orders",
            data={
                "tour_id": t["id"],
                "version": t["version"],
                "start": t["dates"][0],
                "people": 1,
                "name": "Пример",
                "phone": "+70000000000",
                "consent": True,
                "key": secrets.token_hex(12),
            },
            headers=headers,
        )
        assert booking.ok, booking.text()
        assert staff.context.request.post(
            url + "/api/auth",
            data={"email": "ops@example.org", "password": password},
            headers=headers,
        ).ok
        staff.goto(url + "/admin")
        staff.click("[data-a=order]")
        staff.click("[data-a=opsAsk]")
        expect(staff.locator("[data-a=opsAsk]")).to_be_disabled()
        staff.click("dialog [data-a=close]")
        guest.goto(url + "/account")
        expect(guest.locator(".trip-notice")).to_contain_text("Напоминание")
        guest.click("[data-a=opsFollow]")
        expect(guest.locator(".trip-notice")).to_contain_text("Включить")
        guest.click("[data-a=opsUpload]")
        shot = Path(tmp) / "fake.png"
        Image.new("RGB", (120, 120), "orange").save(shot)
        guest.locator("#ops-upload [name=ticket]").set_input_files(shot)
        guest.check("#ops-upload [type=checkbox]")
        guest.click("#ops-upload [type=submit]")
        expect(guest.locator(".trip-notice")).to_contain_text("отправлен")
        staff.click("[data-a=tab][data-id=agency]")
        staff.click("[data-a=opsReview]")
        staff.click("[data-a=opsDone]")
        expect(staff.locator(".agency")).to_contain_text("Просмотр талона")
        guest.reload()
        expect(guest.locator(".trip-notice")).to_contain_text("проверен")
        staff.fill("#ops-campaign [name=title]", "Тестовая акция")
        staff.fill(
            "#ops-campaign [name=until]", (date.today() + timedelta(days=1)).isoformat()
        )
        staff.click("#ops-campaign [type=submit]")
        expect(staff.locator(".agency")).to_contain_text("На витрине")
        with guest.expect_response("**/api/compare/events") as tracked:
            guest.goto(url + "/catalog")
            expect(guest.locator(".mc-ad").first).to_contain_text("Тестовая акция")
        assert tracked.value.ok
        staff.click(".agency-head [data-a=reload]")
        expect(staff.locator("#agency-funnel")).to_contain_text("Акция №")
        assert "undefined" not in staff.inner_text(".agency")
        staff.wait_for_selector("#toast", state="hidden")
        for width in (1190, 390, 320):
            staff.set_viewport_size({"width": width, "height": 860})
            staff.evaluate("document.fonts.ready")
            assert staff.evaluate(
                "document.documentElement.scrollWidth<=window.innerWidth"
            ), width
            if os.getenv("AGENCY_SHOTS"):
                staff.screenshot(
                    path=Path(os.environ["AGENCY_SHOTS"]) / f"ops{width}.png"
                )
        staff.on("dialog", lambda d: d.accept())
        staff.click("[data-a=opsClose]")
        expect(staff.locator(".agency")).to_contain_text("Закрыта")
        guest.reload()
        guest.wait_for_selector(".tour")
        expect(guest.locator(".mc-ad")).to_have_count(0)
        assert not errors, errors
        browser.close()


def main(scenario=check):
    with tempfile.TemporaryDirectory() as tmp:
        from isolated_storage import fresh_storage

        storage = fresh_storage(tmp)
        password = secrets.token_urlsafe(16)
        storage.staff("ops@example.org", password)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "server:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--no-access-log",
                "--log-level",
                "warning",
            ],
            cwd=ROOT,
        )
        try:
            with httpx.Client(trust_env=False) as client:
                for _ in range(100):
                    try:
                        if client.get(url + "/health").is_success:
                            break
                    except httpx.TransportError:
                        time.sleep(0.1)
                else:
                    raise RuntimeError("No local server")
            scenario(url, password, tmp)
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    main()
    print(
        "PASS agency, reminders, attachment, approval, closure, viewport 320/390/1190"
    )
