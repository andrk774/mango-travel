"""Mango Travel diagnostics. Each test gets an independent demo database."""

import os
import secrets
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TRAVEL_DEMO="1", COOKIE_SECURE="0")
import compare
import server
import storage
import travel_metrics

REPORT = "/api/admin/compare-metrics"
PLAN = "/api/admin/compare-plan"
EVENTS = "/api/compare/events"


class MetricsTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(storage, "DB", Path(root) / "travel.db"))
        self.enterContext(
            patch.dict(
                os.environ,
                MANGO_COMPARE_TOKEN=secrets.token_urlsafe(32),
                MANGO_COMPARE_URL="http://127.0.0.1:8470",
            )
        )
        storage.setup()
        pwd = secrets.token_urlsafe(16)
        storage.staff("metrics@example.org", pwd)
        self.staff = TestClient(server.app, headers={"X-Mango": "1"})
        self.guest = TestClient(server.app, headers={"X-Mango": "1"})
        self.staff.post(
            "/api/auth", json={"email": "metrics@example.org", "password": pwd}
        ).raise_for_status()
        t = self.guest.get("/api/home").json()["tours"][0]
        self.visit = {"journey": "a" * 32, "tour_id": t["id"], "source": "social"}
        self.trip = {
            "tour_id": t["id"],
            "people": 2,
            "version": t["version"],
            "start": t["dates"][0],
            "consent": True,
        }
        self.total = t["rates"].get(self.trip["start"], {}).get("price", t["price"]) * 2
        self.body = {
            **self.trip,
            "phone": "+70000000000",
            "name": "Тестовый турист",
            "key": secrets.token_hex(12),
            "comparison": {
                **self.visit,
                "previous": self.total,
                "accepted": self.total,
                "form": "b" * 32,
            },
        }

    def metrics(self):
        return self.staff.get(REPORT).raise_for_status().json()

    def test_observations_ab_assignment_and_explicit_refusal(self):
        first = {"form": "b" * 32}
        second = {"form": "c" * 32}
        third = {"form": "d" * 32}
        events = [
            {"event": "capacity"},
            {"event": "invalid_date"},
            {"event": "price_display"},
            {"event": "price_declined", **first},
            {"event": "start_form", **first},
            {"event": "price_seen", **second},
            {"event": "exit", **second},
            {"event": "start_form", **third},
        ]
        rows = [{**self.visit, **e} for e in events] * 2
        self.guest.post(EVENTS, json=rows).raise_for_status()
        self.assertEqual(
            self.guest.post(EVENTS, json=[{**self.visit, "event": "exit"}]).status_code,
            422,
        )
        self.assertEqual(
            self.guest.post(
                EVENTS, json=[{**self.visit, "event": "booked", **third}]
            ).status_code,
            422,
        )
        # A second tab may get a different group. Untrusted group overrides fail.
        other = {**self.visit, "journey": "b" * 32, "event": "click"}
        self.guest.post(EVENTS, json=[other]).raise_for_status()
        self.assertEqual(
            self.guest.post(EVENTS, json=[{**other, "variant": "list"}]).status_code,
            422,
        )
        report = self.metrics()
        by_variant = {v["variant"]: v for v in report["variants"]}
        self.assertEqual(
            by_variant["list"],
            {
                "variant": "list",
                "opened": 1,
                "invalid_date": 1,
                "capacity": 1,
                "exits": 1,
            },
        )
        self.assertEqual(by_variant["calendar"]["exits"], 0)
        self.assertEqual(report["badges"]["seen"], 1)
        self.assertEqual(
            report["prices"][1],
            {
                "changed": 1,
                "started": 2,
                "booked": 0,
                "declined": 1,
                "agreed": 0,
                "unanswered": 1,
                "exits": 1,
            },
        )
        self.assertEqual(report["prices"][0]["started"], 1)

    def test_group_search_retention_and_strict_buckets(self):
        path = "/api/compare/no-results"
        item = {
            "journey": "c" * 32,
            "month": "2027-03",
            "party": "3-4",
            "budget": "high",
        }
        for _ in range(3):
            self.guest.post(path, json=item).raise_for_status()
        detail=dict(start="2027-03-20",people=4,children=2,rooms=True)
        self.assertEqual(self.guest.post(path,json=item|detail).status_code,422)
        for _ in range(2):
            self.guest.post(path,json=item|detail|{"consent":True}).raise_for_status()
        self.assertEqual(self.metrics()["dates"],[dict(departure="2027-03-20",people=4,children=2,n=1,shortage=1)])
        for invalid in [
            {"q": "Не хранить"},
            {"month": "2027-21"},
            {"budget": "2500"},
            {"party": "1"},
            {"phone": "+70000000000"},
        ]:
            self.assertEqual(
                self.guest.post(path, json={**item, **invalid}).status_code, 422
            )
        self.assertEqual(
            self.metrics()["searches"],
            [{"month": "2027-03", "party": "3-4", "budget": "high", "n": 1}],
        )
        with storage.db(True) as c:
            c.execute("UPDATE compare_empty SET stamp=0")
        self.assertFalse(self.metrics()["searches"])
        self.guest.post(path, json={**item, "party": "2"}).raise_for_status()
        with storage.db() as c:
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM compare_empty").fetchone()[0], 1
            )

    def test_quotes_require_consent_and_booking_is_final(self):
        path = "/api/compare/quote"
        identity = {"id": secrets.token_hex(16), "version": "test-v1"}
        offer = {
            "provider": "demo",
            "price": 1000,
            "title": "Пример",
            "coverage": 50000,
            "deductible": 0,
            "note": "Условия",
        }

        def reply(**data):
            return httpx.Response(
                200,
                request=httpx.Request("POST", "https://fixture.invalid"),
                json={**identity, **data, "expires": int(time.time()) + 900},
            )

        with patch.object(
            compare.httpx,
            "post",
            side_effect=[
                httpx.TimeoutException("offline"),
                reply(offers=[offer]),
                reply(offer=offer),
            ],
        ) as mock:
            self.assertEqual(
                self.guest.post(path, json={**self.trip, "consent": False}).status_code,
                400,
            )
            self.assertEqual(self.guest.post(path, json=self.trip).status_code, 503)
            self.guest.post(path, json=self.trip).raise_for_status()
            self.assertEqual(self.metrics()["quotes"]["seen"], 0)
            for stage in ["chosen", "seen", "chosen"]:
                self.guest.post(
                    "/api/compare/insurance-step",
                    json={"id": identity["id"], "stage": stage},
                ).raise_for_status()
            self.assertEqual(
                self.guest.post(
                    "/api/compare/insurance-step",
                    json={"id": identity["id"], "stage": "saved"},
                ).status_code,
                422,
            )
            self.body["policy"] = {
                **identity,
                "provider": "demo",
                "price": 1000,
                "consent": True,
            }
            for _ in range(2):
                self.guest.post("/api/orders", json=self.body).raise_for_status()
            self.assertEqual(mock.call_count, 3)
        report = self.metrics()
        self.assertEqual(
            report["quotes"],
            {
                "requested": 2,
                "received": 1,
                "seen": 1,
                "chosen": 1,
                "completed": 1,
                "saved": 1,
            },
        )
        self.assertEqual(report["prices"][0]["booked"], 1)
        self.assertNotIn(identity["id"], str(report))
        with storage.db() as c:
            info = str([dict(r) for r in c.execute("SELECT * FROM compare_quotes")])
            for value in (self.body["phone"], self.body["name"], identity["id"]):
                self.assertNotIn(value, info)

    def test_reconcile_once_two_refunds_and_exact_variance(self):
        month = datetime.now(UTC).strftime("%Y-%m")
        plan = {
            "trips": 3,
            "average": 5100,
            "refunds": 500,
            "month": month,
            "revision": 0,
        }
        self.assertEqual(self.guest.get(REPORT).status_code, 403)
        self.assertEqual(self.guest.post(PLAN, json=plan).status_code, 403)
        self.assertEqual(
            self.staff.post(PLAN, json={**plan, "refunds": 16000}).status_code, 422
        )
        self.assertEqual(
            self.staff.post(PLAN, json={**plan, "average": True}).status_code, 422
        )
        self.assertEqual(self.staff.get(REPORT + "?month=2026-00").status_code, 422)
        order = self.guest.post("/api/orders", json=self.body).raise_for_status().json()
        self.assertEqual(self.guest.post("/api/orders", json=self.body).json(), order)
        with storage.db(True) as c:
            for _ in range(2):
                c.execute(
                    "UPDATE orders SET paid=1,refunded=300 WHERE code=?",
                    (order["code"],),
                )
            for amount, status in [
                (100, "succeeded"),
                (200, "succeeded"),
                (300, "canceled"),
                (400, "pending"),
            ]:
                c.execute(
                    """INSERT INTO refunds(key,code,amount,note,created,status)
                VALUES(?,?,?,'Конфиденциально',1,?)""",
                    (secrets.token_hex(16), order["code"], amount, status),
                )
            c.execute("""INSERT INTO compare_policies(order_id,quote_id,provider,title,amount,expires,version,consent_at)
             SELECT id,'demo','provider','policy',500,0,'v1',0 FROM orders""")
        a = self.staff.post(PLAN, json=plan).raise_for_status().json()
        self.assertEqual(a["count"], 1)
        self.assertEqual(
            a["sources"]["social"]["payments"],
            [{"amount": self.total, "refunded": 300, "refunds": [100, 200]}],
        )
        self.assertEqual(a["net"], self.total - 300)
        self.assertEqual(
            a["effects"],
            {"volume": -10200, "average": self.total - 5100, "refunds": 200},
        )
        self.assertEqual(a["net"] - a["target"], sum(a["effects"].values()))
        self.assertEqual(self.staff.post(PLAN, json=plan).status_code, 409)
        self.assertEqual(
            self.staff.post(PLAN, json={**plan, "revision": 1}).json()["plan"][
                "revision"
            ],
            2,
        )
        self.assertEqual(
            self.staff.get(REPORT + "?month=2001-01").json()["finance"]["count"], 0
        )
        for field in [
            order["code"],
            self.body["name"],
            self.body["phone"],
            self.visit["journey"],
            "Конфиденциально",
        ]:
            self.assertNotIn(field, str(self.metrics()))


class HistoryTests(unittest.TestCase):
    def test_no_lookahead_on_completed_weeks_only(self):
        c = self.enterContext(closing(sqlite3.connect(":memory:")))
        c.row_factory = sqlite3.Row
        c.execute("CREATE TABLE orders(route text,created integer)")
        monday = datetime(2026, 12, 21, tzinfo=UTC)

        def demand(weeks_ago, count, route="A"):
            stamp = int((monday - timedelta(weeks=weeks_ago)).timestamp())
            c.executemany("INSERT INTO orders VALUES(?,?)", [(route, stamp)] * count)

        def read():
            return travel_metrics.demand(c, monday.date())["rows"]

        for age, n in enumerate([0, 8, 4, 4, 2, 2, 50]):
            demand(age, n)
        demand(1, 4, "B")
        a = read()
        # Previous four weeks 2,2,4,4. Observed next 8. Baseline 3, trend 5.
        self.assertEqual(a[0]["weeks"], 1)
        self.assertEqual(a[0]["mae"], [5, 3])
        self.assertEqual(a[1]["weeks"], 0)
        demand(0, 100)
        demand(-1, 70)
        self.assertEqual(read(), a)
        demand(54, 3, "C")
        demand(53, 5, "C")
        demand(52, 4, "C")
        demand(1, 6, "C")
        yearly = read()[2]
        self.assertTrue(yearly["seasonal"])
        self.assertEqual(yearly["mae"], [6, 1])
        self.assertEqual(yearly["next"], [2, 4])


if __name__ == "__main__":
    unittest.main(verbosity=2)
