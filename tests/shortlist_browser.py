"""Private programme diffs, alternate resorts and pinned comparison at 360px."""

import json
import os
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from agency_browser import main
from playwright.sync_api import expect, sync_playwright


def check(url, password, tmp):
    with sync_playwright() as w:
        browser = w.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        p, g = [
            browser.new_page(locale="ru-RU", viewport={"width": 360, "height": 800})
            for _ in range(2)
        ]
        errors = []
        for x in (p, g):
            x.set_default_timeout(4500)
            x.on("pageerror", lambda e: errors.append(str(e)))

        def send(page, path, **d):
            return page.request.post(
                url + "/api/" + path, data=d, headers={"X-Mango": "1"}
            )

        def post(*a, **d):
            res = send(*a, **d)
            assert res.ok, res.text()
            return res.json()

        post(p, "auth", email="ops@example.org", password=password)
        post(g, "auth", email="guest@example.org", password=password, register=True)
        tours = g.request.get(url + "/api/home").json()["tours"]
        t = tours[0]
        first = t["dates"][0]
        ids = [x["id"] for x in tours[:4]]
        post(g, "favorites", ids=ids)
        with closing(sqlite3.connect(Path(tmp) / "travel.db")) as c:
            for i, tid in enumerate(ids):
                c.execute(
                    "UPDATE tours SET country='Test',dates=?,capacity=?,place=?,price=? WHERE id=?",
                    (
                        json.dumps([first]),
                        0 if not i else 4,
                        "Курорт " + str(i),
                        12000 + 1000 * i,
                        tid,
                    ),
                )
            c.execute(
                "UPDATE tours SET program=?,version=version+1 WHERE id=?",
                ("Новая программа\nМузей <mark>проверка</mark>", t["id"]),
            )
            c.commit()
        post(g, "favorites", ids=ids)
        assert send(p, f"favorites/{t['id']}/seen?version=2").status == 404
        assert send(g, f"favorites/{t['id']}/seen?version=1").status == 409
        assert not p.request.get(url + "/api/home").json()["saved_programs"]
        for i, tid in enumerate(ids):
            post(
                p,
                f"admin/brief/{tid}/{first}",
                source="Тест",
                checked=date.today().isoformat(),
                zone="UTC",
                rev=0,
                lat=15 if i == 3 else 6,
                lon=25 + i * 0.15,
                hotel="Отель",
                address=f"Дом {i}",
                region="Юг" if i == 2 else "Север",
            )
        target = (date.fromisoformat(first) + timedelta(days=1)).isoformat()
        g.goto(url + "/catalog?q=Test&date=" + target)
        expect(g.locator("#leaveHint button").first).to_contain_text("вариантов 3")
        g.locator("#leaveHint button").first.click()
        expect(g.locator("#leaveHint button")).to_have_count(0)
        g.goto(url + "/favorites")
        expect(g.locator(".bf-diff")).to_contain_text("Новая программа")
        expect(g.locator(".bf-diff mark")).to_have_count(0)
        g.locator("[data-a=compare]").first.click()
        g.locator("#bf-pin summary").click()
        g.locator("#bf-pin select").select_option(str(t["id"]))
        anchor = g.locator(".bf-scroll th").first
        expect(anchor).to_contain_text(t["title"])
        expect(anchor).to_be_visible()
        # Resolve the live nodes in one browser task. A delayed toggle for
        # the same selection must preserve the header and the scroll position.
        left, diff, right, stable = g.evaluate(
            """() => {
                const panel = document.querySelector('#bf-pin');
                const scroller = panel.querySelector('.bf-scroll');
                const th = scroller.querySelector('th');
                const left = th.getBoundingClientRect().x;
                scroller.scrollLeft = 240;
                const offset = scroller.scrollLeft;
                const right = th.getBoundingClientRect().x;
                panel.dispatchEvent(new Event('toggle'));
                return [left, offset, right,
                        th === scroller.querySelector('th') && scroller.scrollLeft === offset];
            }"""
        )
        assert diff > 0
        assert abs(right - left) < 1
        assert stable, "Duplicate toggle replaced the header or lost the scroll position"
        g.locator("#compareServices summary").click()
        g.locator("#diffOnly").check()
        expect(g.locator(".bf-scroll")).not_to_contain_text("Услуги")
        expect(g.locator(".bf-scroll")).to_contain_text("Страна и курорт")
        g.locator("#dialog [data-a=close]").click()
        with g.expect_response(lambda r: "/seen?version=" in r.url) as ack:
            g.locator(".bf-diff a").first.click()
        assert ack.value.ok
        g.goto(url + "/favorites")
        expect(g.locator("h1")).to_contain_text("Избранное")
        expect(g.locator(".bf-diff")).to_have_count(0)
        g.goto(url + f"/account?section=brief&trip={t['id']}-{first}")
        expect(g.locator(".bf-nearby a")).to_have_count(1)
        expect(g.locator(".bf-nearby a")).to_have_attribute(
            "href", f"/tour/{ids[1]}?start={first}&people=1"
        )
        expect(g.locator(".bf-nearby")).to_contain_text("дороже")
        p.goto(url + f"/admin?section=brief&trip={t['id']}-{first}")
        p.once("dialog", lambda dialog: dialog.accept())
        p.locator("[data-address]").first.click()
        expect(p.locator("#bf-editor section [name=address]")).not_to_have_value(
            "Дом 0"
        )

        def admin(route):
            response = route.fetch()
            route.fulfill(response=response, json=response.json() | dict(samo=True))

        calls = []

        def page(route):
            page = route.request.post_data_json
            calls.append(page)
            route.fulfill(
                json=[
                    dict(
                        id=str(page["page"]), tour="Тест", hotel=f"Отель {page['page']}"
                    )
                ]
            )

        p.route("**/api/admin", admin)
        p.route("**/api/admin/samo", page)
        p.goto(url + "/admin")
        p.locator("[data-id=ops]").click()
        form = p.locator("#samo")
        for k, v in dict(
            country=1, origin=2, start=first, adults=3, ages="7, 9"
        ).items():
            form.locator("[name=" + k + "]").fill(str(v))
        form.locator("button").click()
        expect(p.locator("#samo-results")).to_contain_text("Отель 1")
        form.locator("[name=adults]").fill("1")
        p.locator("#samo-results button").click()
        expect(p.locator("#samo-results")).to_contain_text("Отель 2")
        assert calls[1] == calls[0] | dict(page=2) and calls[1]["ages"] == [7, 9]
        p.get_by_role("button", name="Предыдущая страница").click()
        expect(p.locator("#samo-results")).to_contain_text("Отель 1")
        assert calls[2] == calls[0]
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main(check)
    print("PASS pinned tour, alternate resorts, private program differences")
