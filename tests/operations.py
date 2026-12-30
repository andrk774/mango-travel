"""Independent acceptance checks against disposable data and local API doubles."""

import unittest
import os
import json
import time
import hmac
import hashlib
import sqlite3
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode
import api
import storage
import jobs
import supply
import integrations
import seo


class Operations(unittest.TestCase):
    setUp = api.TestTravel.setUp
    login = api.TestTravel.login
    book = api.TestTravel.book
    change = api.TestTravel.change
    payload = api.TestTravel.payload

    def tour(self, **params):
        obj = {k: v for k, v in self.t.items() if k not in ("slots", "id")}
        obj.update(active=True, featured=True)
        res = self.manager.post(
            "/api/admin/tours/" + str(self.t["id"]), json={**obj, **params}
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.t["version"] += 1

    def certify(self, name):
        response = self.manager.post(
            "/api/admin/suppliers/passport",
            json={
                "supplier": name,
                "revision": 0,
                "booking": "1",
                "cancellation": "1",
                "refund": "1",
                "contact": "Отель",
                "ceiling": 70000,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        checked = self.manager.post(
            "/api/admin/suppliers/check",
            json={"supplier": name, "revision": response.json()["revision"]},
        )
        self.assertEqual(checked.status_code, 200, checked.text)

    def manager_order(self):
        return self.manager.get("/api/admin").json()["orders"][0]

    def test_slot_price_and_race(self):
        d = self.t["dates"][0]
        self.tour(rates={d: dict(price=32000, capacity=2)})

        def send(c):
            return c.post("/api/orders", json=self.payload(reserve=True, ages=[10]))

        with ThreadPoolExecutor(max_workers=2) as p:
            replies = list(p.map(send, [self.guest, self.other]))
        self.assertEqual(sorted([r.status_code for r in replies]), [200, 409])
        o = self.manager_order()
        self.assertEqual(o["total"], 64000)
        self.assertGreater(o["hold_until"], time.time())
        self.assertEqual(self.guest.get("/api/home").json()["tours"][0]["slots"][d], 0)
        self.assertEqual(self.change(o["code"], "confirmed").status_code, 200)
        self.assertEqual(self.manager_order()["hold_until"], 0)

    def test_expiry(self):
        a = self.book(reserve=True, people=12)
        with storage.db(True) as c:
            c.execute("UPDATE orders SET hold_until=1")
        self.book(self.other, reserve=True, people=12)
        self.assertEqual(self.change(a, "confirmed").status_code, 409)

    def test_partner_import(self):
        d = self.t["dates"][0]
        self.tour(supplier="Пример", feed_key="RU1")
        self.certify("Пример")
        self.assertNotIn(
            self.t["id"], [t["id"] for t in self.guest.get("/api/home").json()["tours"]]
        )
        feed = dict(
            generated_at=int(time.time()),
            currency="RUB",
            offers=[dict(key="RU1", rates={d: dict(price=10001, capacity=4)})],
        )
        url = "/api/admin/feed"
        self.assertEqual(self.guest.post(url, json=feed).status_code, 403)
        self.assertEqual(self.manager.post(url, json=feed).json()["changed"], 1)
        self.assertEqual(self.manager.post(url, json=feed).json()["changed"], 0)
        self.assertEqual(
            self.manager.post(url, json={**feed, "generated_at": 1}).status_code, 409
        )
        self.t = self.guest.get("/api/home").json()["tours"][0]
        code = self.book(reserve=True)
        self.assertEqual(self.manager_order()["hold_until"], 0)
        self.assertEqual(self.change(code, "confirmed").status_code, 409)
        self.assertEqual(
            self.manager.post(
                "/api/orders/" + code + "/change",
                json=dict(state="confirmed", version=1, reference="EXT-1"),
            ).status_code,
            200,
        )
        self.assertNotIn("EXT-1", self.guest.get("/api/mine").text)
        with storage.db(True) as c:
            c.execute("UPDATE tours SET synced_at=1")
        self.assertNotIn(
            self.t["id"], [t["id"] for t in self.guest.get("/api/home").json()["tours"]]
        )

    def test_price_reconfirmation(self):
        code = self.book()
        self.tour(price=self.t["price"] + 1)
        self.assertEqual(self.change(code, "confirmed").status_code, 409)
        self.assertEqual(self.manager_order()["total"], self.t["price"] * 2)

    def test_crm_snapshots(self):
        code = self.book()
        base = "/api/orders/" + code
        self.assertEqual(self.guest.get(base + "/file/voucher").status_code, 409)
        r = self.manager.post(
            base + "/change",
            json=dict(
                version=1,
                state="confirmed",
                manager="staff@example.org",
                follow_up=1800000000,
                cost=10000,
                expense=1200,
            ),
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.manager_order()["expense"], 1200)
        self.assertNotIn("manager", self.guest.get("/api/mine").text)
        for kind in ("voucher", "calendar", "contract"):
            url = base + "/file/" + kind
            self.assertEqual(self.other.get(url).status_code, 403)
            r = self.guest.get(url)
            self.assertEqual(r.status_code, 200)
            self.assertIn("no-store", r.headers["cache-control"])
            if kind == "calendar":
                self.assertIn("BEGIN:VEVENT", r.text)
                self.assertTrue(all(len(line) <= 75 for line in r.content.splitlines()))
            else:
                self.assertTrue(r.content.startswith(b"%PDF"))

    def test_telegram(self):
        uid = 1245
        with (
            patch.dict(
                os.environ, TG_BOT_TOKEN="fake", TRAVEL_ORIGIN="https://example.org"
            ),
            patch.object(storage, "DEMO", False),
        ):

            def signed(t):
                p = {"auth_date": str(t), "user": json.dumps({"id": uid})}
                key = hmac.digest(b"WebAppData", b"fake", "sha256")
                p["hash"] = hmac.new(
                    key,
                    ("\n".join(k + "=" + p[k] for k in sorted(p))).encode(),
                    hashlib.sha256,
                ).hexdigest()
                return urlencode(p)

            def check(raw):
                return self.guest.post("/api/mini", json={"raw": raw}).status_code

            raw = signed(int(time.time()))
            self.assertEqual(check(raw + "X"), 403)
            self.assertEqual(check(signed(10)), 403)
            self.assertEqual(check(raw), 200)
            self.assertEqual(check(raw), 409)
            self.assertTrue(self.guest.get("/api/home").json()["telegram"])
            self.assertEqual(self.guest.get("/api/admin").status_code, 403)

    def test_search_seo(self):
        r = self.guest.post(
            "/api/recommend", json={"query": "Кападокия", "budget": 76000, "people": 2}
        ).json()
        self.assertEqual(r[0]["title"], self.t["title"])
        self.assertEqual(
            self.guest.post("/api/recommend", json={"budget": 10}).json(), []
        )
        self.assertEqual(self.guest.get("/sitemap.xml").status_code, 404)
        with (
            patch.object(seo, "DEMO", False),
            patch.dict(os.environ, TRAVEL_ORIGIN="https://travel.example.org"),
        ):
            sm = self.guest.get("/sitemap.xml")
            self.assertIn("https://travel.example.org/tour/1", sm.text)
            self.assertNotIn("account", sm.text)
            self.tour(title="</script><img src=x onerror=x>")
            page = self.guest.get("/tour/1").text
            self.assertIn("TouristTrip", page)
            self.assertIn("Программа тура", page)
            self.assertNotIn("</script><img", page)
            self.assertNotIn("staff@example.org", page)

    def test_jobs(self):
        with (
            patch.dict(
                os.environ,
                TG_BOT_TOKEN="fake",
                TG_CHAT_ID="fake",
                VK_TOKEN="",
                BACKUP_KEEP="2",
            ),
            patch.object(storage, "DEMO", False),
        ):
            self.book()
            with patch.object(integrations, "notify", side_effect=[False, True]) as fn:
                self.assertTrue(jobs.deliver())
                with storage.db(True) as c:
                    c.execute("UPDATE deliveries SET due=0")
                self.assertTrue(jobs.deliver())
                self.assertFalse(jobs.deliver())
                self.assertEqual(fn.call_count, 2)
        with patch.dict(
            os.environ,
            TRAVEL_BACKUP_DIR=str(storage.DB.parent / "snap"),
            BACKUP_KEEP="2",
        ):
            for i in range(3):
                dest = jobs.auto_backup()
            self.assertEqual(len(list(dest.parent.glob("*.sqlite3"))), 2)
            with sqlite3.connect(dest) as c:
                self.assertEqual(
                    c.execute("SELECT count(*) FROM sessions").fetchone()[0], 0
                )
                self.assertEqual(
                    c.execute("SELECT count(*) FROM orders").fetchone()[0], 1
                )
                self.assertEqual(
                    c.execute("PRAGMA integrity_check").fetchone()[0], "ok"
                )

    def test_feed_job(self):
        d = self.t["dates"][0]
        self.tour(supplier="Пример", feed_key="ZZ")
        feed = dict(
            currency="RUB",
            generated_at=int(time.time()),
            offers=[dict(key="ZZ", rates={d: dict(price=33333, capacity=3)})],
        )
        url = "/api/admin/jobs/feed"
        with (
            patch.dict(
                os.environ,
                TRAVEL_FEED_URL="https://travel.example.org/rates",
                TRAVEL_FEED_TOKEN="test",
            ),
            patch.object(storage, "DEMO", False),
            patch.object(supply, "DEMO", False),
            patch.object(supply, "load_json", return_value=feed) as fetch,
        ):
            self.assertEqual(self.guest.post(url, json={}).status_code, 403)
            fetch.assert_not_called()
            self.assertEqual(self.manager.post(url, json={}).json()["changed"], 1)
            fetch.assert_called_once_with("https://travel.example.org/rates", "test")
            self.assertIsNone(jobs.run("feed"))
            fetch.side_effect = TimeoutError()
            self.assertEqual(self.manager.post(url, json={}).status_code, 502)
            data = self.manager.get("/api/admin").json()
            job = next(x for x in data["workers"]["tasks"] if x["name"] == "feed")
            self.assertTrue(job["error"])
            self.assertFalse(job["running"])
            self.assertEqual(
                self.guest.get("/api/home").json()["tours"][0]["rates"][d]["price"],
                33333,
            )

    def test_delivery_exhaustion_and_manual_retry(self):
        code = self.book()
        with storage.db(True) as c:
            row = c.execute(
                "INSERT INTO deliveries(code,channel,attempts,due) VALUES(?,'vk',5,0)",
                (code,),
            ).lastrowid
        url = f"/api/admin/retry/{row}"
        with patch.object(integrations, "notify", side_effect=[False, True]) as notify:
            self.assertTrue(jobs.deliver())
            self.assertFalse(jobs.deliver())
            failed = self.manager.get("/api/admin").json()["workers"]["failed"]
            self.assertEqual(failed[0]["attempts"], 6)
            self.assertEqual(self.guest.post(url, json={}).status_code, 403)
            self.assertEqual(self.manager.post(url, json={}).status_code, 200)
            self.assertEqual(self.manager.post(url, json={}).status_code, 404)
            self.assertTrue(jobs.deliver())
            self.assertFalse(jobs.deliver())
            self.assertEqual(notify.call_count, 2)
            self.assertEqual(
                self.manager.get("/api/admin").json()["workers"]["failed"], []
            )

    def test_close_booking_and_history(self):
        code = self.book()
        path = f"/api/orders/{code}/change"
        self.assertEqual(
            self.manager.post(
                path, json=dict(state="contact", reserve=True, version=1)
            ).status_code,
            200,
        )
        self.assertGreater(self.manager_order()["hold_until"], time.time())
        self.assertEqual(self.change(code, "confirmed", 2).status_code, 200)
        self.assertEqual(self.change(code, "completed", 3).status_code, 200)
        self.assertEqual(self.change(code, "cancelled", 4).status_code, 400)
        events = self.manager.get("/api/admin/history/" + code).json()
        self.assertEqual(
            [v["state"] for v in events], ["new", "contact", "confirmed", "completed"]
        )
        self.assertEqual(
            self.guest.get(f"/api/orders/{code}/file/calendar").status_code, 200
        )

    def test_migration(self):
        storage.DB = storage.DB.with_name("before.db")
        with sqlite3.connect(storage.DB) as c:
            c.executescript(storage.SCHEMA)
            c.execute("INSERT INTO metadata VALUES('demo','1')")
            storage.seed(c)
        storage.setup()
        self.book()
        storage.setup()
        self.assertEqual(len(self.guest.get("/api/mine").json()), 1)

    def test_samo(self):
        with (
            patch.object(supply, "DEMO", False),
            patch.dict(
                os.environ,
                SAMO_API_URL="https://example.org/export/default.php",
                SAMO_TOKEN="private",
            ),
            patch.object(
                supply,
                "load_json",
                return_value={
                    "SearchTour_PRICES": {
                        "prices": [
                            dict(
                                tour="Тест", price=10000, currency="RUB", token="hidden"
                            )
                        ]
                    }
                },
            ) as load,
        ):
            q = dict(
                origin=1,
                country=2,
                adults=2,
                ages=[5],
                nights=7,
                start=self.t["dates"][0],
            )
            self.assertEqual(
                self.guest.post("/api/admin/samo", json=q).status_code, 403
            )
            r = self.manager.post("/api/admin/samo", json=q)
            self.assertEqual(r.json()[0]["tour"], "Тест")
            self.assertNotIn("hidden", r.text)
            self.assertEqual(load.call_args.kwargs["params"]["AGES"], "5")

    def test_idempotency_requires_same_booking(self):
        d = self.payload(reserve=True, ages=[9])

        def submit(payload):
            return self.guest.post("/api/orders", json=payload)

        first = submit(d)
        self.assertEqual(first.status_code, 200)
        for change in (
            {"name": "Другой клиент"},
            {"people": 4},
            {"ages": [10]},
            {"reserve": False},
            {"version": 99},
        ):
            self.assertEqual(submit({**d, **change}).status_code, 409, change)
        self.assertEqual(submit(d).json(), first.json())
        self.assertEqual(len(self.guest.get("/api/mine").json()), 1)

    def test_feed_identity_and_freshness(self):
        self.tour(supplier="Оператор", feed_key="ONE")
        self.certify("Оператор")
        day = self.t["dates"][0]
        req = dict(
            generated_at=int(time.time()),
            currency="RUB",
            offers=[dict(key="ONE", rates={day: dict(price=45000, capacity=4)})],
        )
        self.assertEqual(
            self.manager.post("/api/admin/feed", json=req).status_code, 200
        )
        self.t = next(
            t
            for t in self.guest.get("/api/home").json()["tours"]
            if t["id"] == self.t["id"]
        )
        code = self.book()
        obj = {k: v for k, v in self.t.items() if k not in ("slots", "id")}
        obj.update(active=True, featured=True)
        url = "/api/admin/tours/" + str(self.t["id"])
        self.assertEqual(
            self.manager.post(url, json={**obj, "feed_key": "TWO"}).status_code, 409
        )
        self.assertEqual(self.change(code, "cancelled").status_code, 200)
        self.assertEqual(
            self.manager.post(
                url, json={**obj, "supplier": "Другой оператор", "feed_key": "ONE"}
            ).status_code,
            200,
        )
        self.assertNotIn(
            self.t["id"], [t["id"] for t in self.guest.get("/api/home").json()["tours"]]
        )

    def test_guest_booking_survives_mini_login(self):
        code = self.book()
        with (
            patch.object(api.server.mini, "enabled", return_value=True),
            patch.object(
                api.server.mini, "verify", return_value=("44", "test-signature")
            ),
        ):
            self.assertEqual(
                self.guest.post("/api/mini", json={"raw": "from-app"}).status_code, 200
            )
        self.assertEqual(
            [o["code"] for o in self.guest.get("/api/mine").json()], [code]
        )
        self.assertEqual(self.other.get("/api/mine").json(), [])

    def test_notify_exception_stops_after_limit(self):
        code = self.book()
        with storage.db(True) as c:
            c.execute(
                "INSERT INTO deliveries(code,channel,due,attempts) VALUES(?,'tg',1,5)",
                (code,),
            )
        with patch.object(integrations, "notify", side_effect=TimeoutError):
            self.assertTrue(jobs.deliver())
        with storage.db() as c:
            row = c.execute("SELECT attempts,due,sent FROM deliveries").fetchone()
        self.assertEqual(tuple(row), (6, None, None))

    def test_unknown_origin_is_client_error(self):
        response = self.manager.post(
            "/api/logout", json={}, headers={"Origin": "https://["}
        )
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
