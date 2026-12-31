"""A touch-enabled Chromium viewport returning from a separate local checkout origin.

The payment transport is an in-process double. No credentials or external writes.
"""

import os
import secrets
import socket
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from isolated_storage import fresh_storage
from playwright.sync_api import Error, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@contextmanager
def serve(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        running = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        worker = threading.Thread(
            target=running.run, kwargs={"sockets": [sock]}, daemon=True
        )
        worker.start()
        try:
            for _ in range(200):
                if running.started:
                    break
                time.sleep(0.025)
            assert running.started
            yield f"http://127.0.0.1:{port}"
        finally:
            running.should_exit = True
            worker.join(timeout=10)


def run():
    with TemporaryDirectory() as folder:
        storage = fresh_storage(folder)
        import server

        secret = secrets.token_hex(16)
        storage.staff("manager@example.org", secret)
        gateway = FastAPI()
        events = []

        @gateway.get("/checkout")
        def checkout():
            return HTMLResponse(f'<a href="{callback}">Вернуться к заявке</a>')

        def payment(o):
            assert o["code"] == code
            if not o["payment"]:
                events.append("new")
                return ("payment-1", gateway_url + "/checkout", "pending", False)
            events.append("read")
            return ("payment-1", None, "succeeded", True)

        with (
            serve(server.app) as site,
            serve(gateway) as gateway_url,
            patch.object(server.ext, "payment", payment),
            patch.object(server.ext, "pay_ready", return_value=True),
            patch.object(server.ext, "backend", return_value="mango-demo"),
            sync_playwright() as pw,
        ):
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
            errors = []

            def user(email, staff=False):
                page = browser.new_page(
                    viewport={"width": 390, "height": 840},
                    has_touch=True,
                    locale="ru-RU",
                    service_workers="block",
                )
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.set_default_timeout(7000)
                post(
                    page,
                    "auth",
                    {"email": email, "password": secret, "register": not staff},
                )
                return page

            def post(page, path, body):
                reply = page.request.post(
                    site + "/api/" + path, data=body, headers={"X-Mango": "1"}
                )
                assert reply.ok, reply.text()
                return reply.json()

            manager = user("manager@example.org", True)
            traveler = user("client@example.org")
            other = user("other@example.org")
            tour = traveler.request.get(site + "/api/home").json()["tours"][0]
            code = post(
                traveler,
                "orders",
                {
                    "tour_id": tour["id"],
                    "version": tour["version"],
                    "start": tour["dates"][0],
                    "people": 1,
                    "name": "Турист",
                    "phone": "+70000000000",
                    "consent": True,
                    "key": secrets.token_hex(18),
                },
            )["code"]
            callback = site + "/account?return=" + code
            post(manager, f"orders/{code}/change", {"state": "confirmed", "version": 1})
            traveler.goto(site + "/account")
            traveler.locator('[data-a="pay"]').tap()
            traveler.wait_for_url(gateway_url + "/checkout")
            traveler.context.set_offline(True)
            try:
                traveler.get_by_role("link", name="Вернуться к заявке").tap()
            except Error as err:
                if "ERR_INTERNET_DISCONNECTED" not in str(err):
                    raise
            finally:
                traveler.context.set_offline(False)
            for _ in range(2):
                traveler.goto(callback)
                # The return callback rechecks payment and redraws the links.
                expect(traveler.locator("#main")).to_have_attribute("aria-busy", "false")
                expect(traveler.locator(".order .pill")).to_contain_text("Оплачено")
                with traveler.expect_download() as file:
                    traveler.locator('[href$="/file/voucher"]').tap()
                assert file.value.path().read_bytes().startswith(b"%PDF")
            other.goto(callback)
            other.wait_for_selector(".empty")
            assert code not in other.inner_text("body")
            assert (
                other.request.get(site + f"/api/orders/{code}/file/voucher").status
                == 403
            )
            assert events == ["new", "read"], events
            with storage.db() as c:
                assert (
                    c.execute("SELECT COUNT(*) FROM orders WHERE paid=1").fetchone()[0]
                    == 1
                )
                assert (
                    c.execute("SELECT COUNT(*) FROM supplier_vouchers").fetchone()[0]
                    == 1
                )
            manager.goto(site + "/admin?section=suppliers")
            manager.get_by_text("Запросить доплату", exact=True).click()
            manager.fill('[data-operation="extras"] input[name=amount]', "1500")
            manager.fill(
                '[data-operation="extras"] input[name=reason]', "Улучшение номера"
            )
            manager.click('[data-operation="extras"] button')
            manager.get_by_text("Улучшение номера", exact=False).wait_for()
            traveler.goto(site + "/account?section=suppliers")
            traveler.wait_for_selector('[data-operation="confirm"]')
            traveler.check('[data-operation="confirm"] input')
            traveler.click('[data-operation="confirm"] button')
            traveler.get_by_text("Учебный счёт DEMO-", exact=False).wait_for()
            for page in (manager, traveler):
                for width in (320, 390, 1280):
                    page.set_viewport_size({"width": width, "height": 800})
                    assert page.evaluate("document.body.scrollWidth<=innerWidth")
            other.goto(site + "/account?section=suppliers")
            other.wait_for_selector("#supplier-notice", state="attached")
            assert code not in other.inner_text("body")
            # A second supplier signs up. Its tours remain searchable during onboarding.
            second = traveler.request.get(site + "/api/home").json()["tours"][1]
            with storage.db(True) as c:
                c.execute(
                    "UPDATE tours SET supplier='Партнёр 2' WHERE id=?", (second["id"],)
                )
            storage.staff("reviewer@example.org", secret)
            reviewer = user("reviewer@example.org", True)
            manager.reload()
            for field, value in {
                "booking": "1",
                "cancellation": "1",
                "refund": "2",
                "contact": "Дежурный",
                "ceiling": "70000",
            }.items():
                manager.fill(f'[data-operation="passport"] [name={field}]', value)
            manager.click('[data-operation="passport"] button')
            manager.click('[data-operation="check"] button')
            manager.get_by_text("Проверка отмены пройдена", exact=True).wait_for()
            manager.get_by_text("Новая редакция договора", exact=True).click()
            manager.fill("[name=agreement]", "AGR-2")
            manager.fill("[name=recipient]", "Код 282")
            manager.click('[data-operation="contracts"] button')
            manager.get_by_text(
                "Нужно согласование второго сотрудника", exact=True
            ).wait_for()
            assert manager.locator('[data-operation="approve"]').count() == 0
            reviewer.goto(site + "/admin?section=suppliers")
            reviewer.click('[data-operation="approve"] button')
            reviewer.get_by_text("Подтверждено ", exact=False).first.wait_for()
            second_code = post(
                traveler,
                "orders",
                {
                    "tour_id": second["id"],
                    "version": second["version"],
                    "start": second["dates"][0],
                    "people": 1,
                    "name": "Тест",
                    "phone": "+70000000001",
                    "consent": True,
                    "key": secrets.token_hex(18),
                },
            )["code"]
            manager.reload()
            manager.select_option("[name=mode]", "lost")
            manager.click('[data-operation="dispatch"] button')
            manager.get_by_text("Сверить исходный запрос", exact=True).click()
            manager.get_by_text("Бронь поставщика · DEMO-", exact=False).wait_for()
            post(
                manager,
                f"orders/{second_code}/change",
                {"state": "confirmed", "version": 2},
            )
            manager.reload()
            manager.get_by_text("Аванс поставщику", exact=True).click()
            manager.fill('[data-operation="advance"] [name=amount]', "3000")
            manager.click('[data-operation="advance"] button')
            manager.click('[data-operation="return"] button')
            manager.get_by_text("Учебный аванс возвращён", exact=False).wait_for()
            manager.get_by_text("Учение · остановка продаж", exact=False).click()
            manager.fill("[name=alternative]", "Запасной отель")
            manager.fill("[name=places]", "10")
            manager.click('[data-operation="drill"] button')
            expect(manager.locator("#supplier-notice")).to_contain_text("мест хватает")
            # A guest can inspect their own requests in the original browser only.
            guest = browser.new_page(service_workers="block")
            guest.set_default_timeout(7000)
            guest_code = post(
                guest,
                "orders",
                {
                    "tour_id": tour["id"],
                    "version": tour["version"],
                    "start": tour["dates"][0],
                    "people": 1,
                    "name": "Гость",
                    "phone": "+70000000002",
                    "consent": True,
                    "key": secrets.token_hex(18),
                },
            )["code"]
            post(
                manager,
                f"orders/{guest_code}/change",
                {"state": "confirmed", "version": 1},
            )
            post(
                manager,
                f"admin/suppliers/{guest_code}/extras",
                {"amount": 500, "reason": "Гостевая доплата", "minutes": 15},
            )
            guest.goto(site + "/account")
            guest.get_by_role("link", name="Бронь и расчёты").click()
            expect(guest.locator("#mt-hub")).to_contain_text("Гостевая доплата")
            assert code not in guest.inner_text("body")
            assert guest.get_by_role("link", name="Сервис поездки").count() == 0
            guest.check('[data-operation="confirm"] input')
            guest.click('[data-operation="confirm"] button')
            expect(guest.locator("#mt-hub")).to_contain_text("Учебная доплата оплачена")
            post(
                manager,
                f"orders/{guest_code}/change",
                {"state": "cancelled", "version": 2},
            )
            guest.reload()
            expect(guest.locator("#mt-hub")).to_contain_text(
                "Учебная доплата возвращена"
            )
            expect(guest.locator("#mt-hub")).to_contain_text("Учебный счёт DEMO-")
            expect(guest.locator('[data-operation="confirm"]')).to_have_count(0)
            print(
                "PASS passport, partner confirmation, two staff approvals, recovery, advance and relocation drill"
            )
            assert not errors, errors
            browser.close()
            print(
                "PASS payment outage, two returns, single voucher, ownership, in-app approval and three viewport sizes"
            )


if __name__ == "__main__":
    run()
