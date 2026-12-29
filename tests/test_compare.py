"""Mango Compare local contracts. Isolated database and mocked bank transport."""

import os
import secrets
import sys
import tempfile
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.update(TRAVEL_DEMO="1", COOKIE_SECURE="0", OPENAI_API_KEY="")
import compare
import server
import storage


class CompareTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(storage, "DB", Path(tmp) / "travel.db"))
        self.token = secrets.token_hex(32)
        self.enterContext(
            patch.dict(
                os.environ,
                MANGO_COMPARE_URL="http://127.0.0.1:8470",
                MANGO_COMPARE_TOKEN=self.token,
            )
        )
        storage.setup()
        self.client = TestClient(server.app, headers={"X-Mango": "1"})
        self.other = TestClient(server.app, headers={"X-Mango": "1"})
        catalog = self.client.get("/api/home")
        self.assertNotIn(self.token, catalog.text)
        self.assertTrue(catalog.json()["compare_insurance"])
        t = self.tour = catalog.json()["tours"][0]
        self.quote = {
            "tour_id": t["id"],
            "people": 2,
            "start": t["dates"][0],
            "version": t["version"],
            "ages": [7],
            "consent": True,
        }
        self.total = (
            t["rates"].get(self.quote["start"], {}).get("price", t["price"]) * 2
        )
        self.visit = {"tour_id": t["id"], "journey": "a" * 32, "source": "email"}
        self.body = {
            **self.quote,
            "key": secrets.token_hex(12),
            "phone": "+70000000000",
            "name": "Условный тест",
            "message": "Не передавать в банк",
            "comparison": {
                **self.visit,
                "previous": self.total,
                "accepted": self.total,
            },
        }
        self.identity = {"id": secrets.token_hex(16), "version": "v1"}
        self.offer = {
            "provider": "lima",
            "title": "Лима",
            "price": 1900,
            "coverage": 1000000,
            "deductible": 0,
            "note": "Условия",
        }
        self.policy = {
            **self.identity,
            "provider": "lima",
            "price": 1900,
            "consent": True,
        }
        self.expires = int(time.time()) + 900

    def response(self, **fields):
        return httpx.Response(
            200,
            request=httpx.Request("POST", "https://fixture.invalid"),
            json={**self.identity, "expires": self.expires, **fields},
        )

    def send(self, **kwargs):
        return self.client.post("/api/orders", json={**self.body, **kwargs})

    def test_off_by_default_and_safe_origin(self):
        with patch.dict(os.environ, MANGO_COMPARE_TOKEN=""):
            self.assertFalse(self.client.get("/api/home").json()["compare_insurance"])
            self.assertEqual(
                self.client.post("/api/compare/quote", json=self.quote).status_code, 503
            )
            self.assertEqual(self.send().status_code, 200)
        self.assertIsNone(compare.settings(False))
        for url in [
            "http://bank.example",
            "https://u@bank.example",
            "https://bank.example/cb",
            "https://bank.example?x=1",
            "http://mango-bank:22",
        ]:
            with patch.dict(os.environ, MANGO_COMPARE_URL=url):
                self.assertIsNone(compare.settings(True))

    def test_invalid_request_never_leaves_travel(self):
        with patch.object(compare.httpx, "post") as post:
            for bad in [
                {"ages": [7, 9]},
                {"ages": [18]},
                {"ages": [True]},
                {"consent": False},
                {"country": "Острова"},
                {"start": "2001-01-01"},
                {"version": 0},
            ]:
                resp = self.client.post(
                    "/api/compare/quote", json={**self.quote, **bad}
                )
                self.assertIn(resp.status_code, (400, 409, 422))
            self.assertEqual(
                self.send(policy={**self.policy, "consent": False}).status_code, 400
            )
            post.assert_not_called()

    def test_send_only_trip_parameters_and_recheck_once(self):
        with patch.object(
            compare.httpx,
            "post",
            side_effect=[
                self.response(offers=[self.offer]),
                self.response(offer=self.offer),
            ],
        ) as post:
            resp = self.client.post("/api/compare/quote", json=self.quote)
            self.assertEqual(resp.json()["offers"], [self.offer])
            order = self.send(policy=self.policy)
            self.assertEqual(order.status_code, 200, order.text)
            storage.setup()
            self.assertEqual(self.send(policy=self.policy).json(), order.json())
            self.assertEqual(self.send().status_code, 409)
            self.assertEqual(
                self.other.post(
                    "/api/orders", json={**self.body, "policy": self.policy}
                ).status_code,
                409,
            )
        self.assertEqual(post.call_count, 2)
        trip = {
            "adults": 1,
            "ages": [7],
            "nights": self.tour["nights"],
            "country": self.tour["country"],
            "start": self.quote["start"],
        }
        for call, route in zip(post.call_args_list, ["quote", "check"], strict=True):
            self.assertEqual(
                call.args[0], "http://127.0.0.1:8470/api/compare/travel/" + route
            )
            self.assertEqual(
                call.kwargs["json"],
                trip
                if route == "quote"
                else {
                    **trip,
                    **{k: v for k, v in self.policy.items() if k != "consent"},
                },
            )
            self.assertEqual(
                call.kwargs["headers"]["Authorization"], "Bearer " + self.token
            )
            self.assertFalse(call.kwargs["follow_redirects"])
        mine = self.client.get("/api/mine").json()
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["policy"]["amount"], 1900)
        self.assertEqual(mine[0]["total"], self.total)
        self.assertNotIn(self.identity["id"], str(mine))
        self.assertEqual(self.other.get("/api/mine").json(), [])
        with patch.object(
            compare.httpx, "post", return_value=self.response(offer=self.offer)
        ):
            self.assertEqual(
                self.send(policy=self.policy, key=secrets.token_hex(16)).status_code,
                409,
            )
        self.assertEqual(len(self.client.get("/api/mine").json()), 1)

    def test_fail_closed_on_expiry_conflict_or_bad_response(self):
        for fields, code in [
            ({"expires": 1}, 409),
            ({"version": "v2"}, 409),
            ({"id": "b" * 32}, 409),
            ({"offer": {**self.offer, "price": 1500}}, 409),
            ({"offer": {}}, 503),
        ]:
            with patch.object(
                compare.httpx,
                "post",
                return_value=self.response(**{"offer": self.offer, **fields}),
            ):
                self.assertEqual(self.send(policy=self.policy).status_code, code)
        with patch.object(
            compare.httpx,
            "post",
            side_effect=httpx.TimeoutException("Bank unreachable"),
        ):
            self.assertEqual(self.send(policy=self.policy).status_code, 503)
            self.assertEqual(self.client.get("/api/mine").json(), [])
            self.assertEqual(self.send().status_code, 200)

    def test_recheck_after_bank_and_before_insert(self):
        def respond(*args, **kwargs):
            # Partner I/O must not block a concurrent catalogue refresh.
            with storage.db(True) as c:
                c.execute(
                    "UPDATE tours SET version=version+1 WHERE id=?", (self.tour["id"],)
                )
            return self.response(offer=self.offer)

        with patch.object(compare.httpx, "post", side_effect=respond):
            self.assertEqual(self.send(policy=self.policy).status_code, 409)
        self.assertEqual(self.client.get("/api/mine").json(), [])

    def test_price_change_and_funnel(self):
        selection = {**self.body["comparison"], "previous": self.total + 100}
        for events in [
            ["view", "view"],
            ["click", "error", "click"],
            ["error", "view"],
        ]:
            self.client.post(
                "/api/compare/events",
                json=[{**self.visit, "event": event} for event in events],
            ).raise_for_status()
        self.assertEqual(self.send(comparison=selection).status_code, 409)
        selection["agree"] = True
        self.assertEqual(
            self.send(comparison={**selection, "accepted": 1}).status_code, 409
        )
        accepted = self.send(comparison=selection)
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(self.send(comparison=selection).json(), accepted.json())
        with storage.db(True) as c:
            c.execute("UPDATE orders SET paid=1, refunded=1000,state='confirmed'")
            report = compare.report(c)
        self.assertEqual(len(report["sources"]), 1)
        row = report["sources"][0]
        self.assertEqual(
            [
                row[f]
                for f in ["views", "clicks", "errors", "orders", "confirmed", "paid"]
            ],
            [1] * 6,
        )
        self.assertEqual(row["net"], self.total - 1000)
        self.assertEqual(report["variants"][0]["variant"], "list")
        self.assertNotIn(self.body["name"], str(report))
        self.assertEqual(self.client.get("/api/admin/agency").status_code, 403)

    def test_one_visitor_multiple_departures_and_repeated_requests(self):
        first, second = self.tour["dates"][:2]
        for day in (first, first, second):
            events = [{**self.visit, "event": "click", "start": day}]
            self.client.post("/api/compare/events", json=events).raise_for_status()
        for _ in range(2):
            self.send(key=secrets.token_hex(16)).raise_for_status()
        with storage.db(True) as c:
            c.execute("UPDATE orders SET state='completed'")
            report = compare.report(c)
        row = report["variants"][0]
        self.assertEqual((row["clicks"], row["converted"], row["accepted"]), (1, 1, 1))
        days = {r["start"]: r for r in report["dates"]}
        self.assertEqual(days[first]["views"], 1)
        self.assertEqual(days[first]["orders"], 2)
        self.assertEqual(days[first]["confirmed"], 2)
        self.assertEqual(days[second]["views"], 1)
        self.assertEqual(days[second]["orders"], 0)
        self.assertEqual(days[second]["confirmed"], 0)

    def test_distant_date_and_untrusted_source(self):
        bad = {**self.visit, "source": "unknown@example.org", "event": "view"}
        self.assertEqual(
            self.client.post("/api/compare/events", json=[bad]).status_code, 422
        )
        future = (date.today() + timedelta(days=731)).isoformat()
        with storage.db(True) as c:
            c.execute(
                "UPDATE tours SET dates=? WHERE id=?",
                ('["' + future + '"]', self.tour["id"]),
            )
        with patch.object(compare.httpx, "post") as post:
            self.assertEqual(
                self.client.post(
                    "/api/compare/quote", json={**self.quote, "start": future}
                ).status_code,
                400,
            )
            post.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
