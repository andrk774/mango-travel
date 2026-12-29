"""Check the staff metrics UI with a real browser and a disposable Travel database."""

import os
import secrets
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from compare_browser import ROOT, serve
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(ROOT))


def check():
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(TemporaryDirectory()))
        path = tmp / "travel.db"
        from isolated_storage import fresh_storage

        storage = fresh_storage(tmp)
        pwd = secrets.token_urlsafe(16)
        storage.staff("ops@example.org", pwd)
        url = stack.enter_context(
            serve(
                ROOT, "server", TRAVEL_DB=str(path), TRAVEL_DEMO="1", COOKIE_SECURE="0"
            )
        )
        kit = stack.enter_context(sync_playwright())
        browser = kit.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        stack.callback(browser.close)
        errors = []
        p, admin = [
            browser.new_page(locale="ru-RU", viewport={"width": 390, "height": 850})
            for _ in range(2)
        ]
        for page in (p, admin):
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.set_default_timeout(6500)

        with p.expect_response(url + "/api/compare/no-results") as outcome:
            p.goto(url + "/catalog?people=5&q=secret-example&budget=2000")
        payload = outcome.value.request.post_data_json
        assert payload["party"] == "5-8" and payload["budget"] == "low"
        assert "secret-example" not in str(payload)
        p.reload()
        p.goto(url + "/catalog?utm_source=email")
        card = p.locator(".tour .photo").first
        tid = int(card.get_attribute("href").split("/tour/")[1].split("?")[0])
        with storage.db(True) as c:
            c.execute(
                "UPDATE tours SET price=price+200,version=version+1 WHERE id=?", (tid,)
            )
        card.click()
        expect(p.locator("#mc-price")).to_contain_text("Стоимость тура изменилась")
        p.click("#choose [type=submit]")
        p.click("#mc-decline")
        expect(p.locator("#dialog")).not_to_be_visible()
        p.click("#choose [type=submit]")
        p.click("#dialog [data-a=close]")
        p.click("#choose [type=submit]")
        p.fill("#book [name=name]", "Тестовая заявка")
        p.fill("#book [name=phone]", "+70000000000")
        p.check("#mc-agree")
        p.check("#book [name=consent]")
        p.click("#book [type=submit]")
        expect(p.locator("#dialog .success")).to_be_visible()
        with storage.db(True) as c:
            assert c.execute("SELECT COUNT(*) FROM compare_empty").fetchone()[0] == 1
            assert c.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
            c.execute("UPDATE orders SET paid=1,refunded=3000")
            for n in [1000, 2000]:
                c.execute(
                    """INSERT INTO refunds(key,code,amount,note,created,status)
                          SELECT ?,code,?,'Проверка',created,'succeeded' FROM orders""",
                    (str(n), n),
                )
            # Synthetic aggregate history to exercise the panel without a Bank connection.
            now = int(time.time())
            c.executemany(
                "INSERT INTO compare_quotes(stamp,fingerprint,seen,chosen,saved) VALUES (?,?,?,?,?)",
                (
                    (
                        now,
                        str(n) if n < 12 else None,
                        int(n < 10),
                        int(n < 8),
                        int(n < 6),
                    )
                    for n in range(14)
                ),
            )
        api = admin.context.request
        assert api.post(
            url + "/api/auth",
            data={"email": "ops@example.org", "password": pwd},
            headers={"X-Mango": "1"},
        ).ok
        report = api.get(url + "/api/admin/compare-metrics").json()
        assert report["quotes"] == {
            "requested": 14,
            "received": 12,
            "seen": 10,
            "chosen": 8,
            "completed": 6,
            "saved": 6,
        }
        assert report["variants"][0]["exits"] == 1, report["variants"]
        row = next(r for r in report["prices"] if r["changed"])
        assert row["booked"] == 1 and row["declined"] == 1 and row["unanswered"] == 1, (
            report["prices"]
        )
        assert "Тестовая заявка" not in str(report)

        def responsive(prefix):
            for width in (320, 390, 768, 1280):
                admin.set_viewport_size({"width": width, "height": 890})
                admin.evaluate("document.fonts.ready")
                assert admin.evaluate("document.body.scrollWidth<=innerWidth"), (
                    prefix,
                    width,
                )
                if width in (390, 1280) and os.getenv("METRICS_SHOTS"):
                    folder = Path(os.environ["METRICS_SHOTS"])
                    folder.mkdir(exist_ok=True, parents=True)
                    admin.evaluate(
                        "document.querySelector('.mtm-title').scrollIntoView({behavior:'instant'})"
                    )
                    admin.screenshot(path=folder / f"{prefix}-{width}.png")

        admin.goto(url + "/admin")
        admin.click("[data-a=tab][data-id=metrics]")
        expect(admin.locator(".mtm")).to_contain_text("Вкладки")
        expect(admin.locator(".mtm")).to_contain_text("5-8")
        responsive("metrics")
        admin.click('[data-metric="1"]')
        admin.fill("#mtm-plan [name=trips]", "2")
        admin.fill("#mtm-plan [name=average]", "80000")
        admin.fill("#mtm-plan [name=refunds]", "5000")
        admin.click("#mtm-plan [type=submit]")
        expect(admin.locator("#mtm-body")).to_contain_text("Отклонение")
        admin.click(".mtm summary")
        expect(admin.locator(".mtm details")).to_contain_text("Сходится")
        expect(admin.locator("#toast")).to_be_hidden(timeout=8000)
        responsive("revenue")
        admin.fill("#mtm-period [name=month]", "2000-01")
        admin.click("#mtm-plan [type=submit]")
        expect(admin.locator("#mtm-plan [role=alert]")).to_contain_text(
            "Показать месяц"
        )
        admin.click("#mtm-period [type=submit]")
        expect(admin.locator(".mtm")).to_contain_text("Нет оплаченных заявок")
        admin.click('[data-metric="2"]')
        expect(admin.locator(".mtm")).to_contain_text("Недостаточно истории")
        responsive("demand")
        assert not errors, errors
        print(
            "PASS Travel metrics · coarse searches, explicit price refusal vs exit, saved order, staff plan, monthly reconciliation, forecast, 4 widths"
        )


if __name__ == "__main__":
    check()
