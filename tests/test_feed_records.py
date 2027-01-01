import json, time, unittest
from datetime import datetime, UTC, timedelta
import api, storage, supply, feed_history
from analytics_ops import rejected_example
from pydantic import ValidationError


class Records(unittest.TestCase):
    setUp = api.TestTravel.setUp
    login = api.TestTravel.login
    payload = api.TestTravel.payload

    def bind(self):
        day = self.t["dates"][0]
        tid = self.t["id"]
        with storage.db(True) as c:
            c.execute("UPDATE tours SET feed_key='abc' WHERE id=?", (tid,))
        feed = supply.Feed.model_validate(
            {
                "generated_at": int(time.time()),
                "currency": "RUB",
                "offers": [
                    {"key": "abc", "rates": {day: {"price": 15000, "capacity": 10}}}
                ],
            }
        )
        supply.apply_feed(feed)
        supply.apply_feed(feed)
        self.endpoint = f"/api/admin/feeds/{tid}/"
        return day, tid

    def test_price_expiry_limits_and_cache(self):
        day, tid = self.bind()
        now = datetime.now(UTC)
        until = (now.date() + timedelta(days=1)).isoformat()
        query = lambda: self.manager.get(self.endpoint + "records").json()
        payload = {
            "version": query()["version"],
            "price": 12000,
            "departure": day,
            "until": until,
        }
        url = self.endpoint + "override"
        self.assertEqual(self.guest.post(url, json=payload).status_code, 403)
        self.assertEqual(
            self.manager.post(url, json={**payload, "until": "2024-01-01"}).status_code,
            422,
        )
        self.manager.post(url, json=payload).raise_for_status()
        self.assertEqual(self.manager.post(url, json=payload).status_code, 409)
        self.assertEqual(query()["overrides"][0]["original"], 15000)
        visible = next(
            t for t in self.guest.get("/api/home").json()["tours"] if t["id"] == tid
        )
        self.assertEqual(visible["rates"][day]["price"], 12000)
        self.assertNotIn("feed_key", visible)
        with storage.db() as c:
            current = supply.feed_catalog(c)["abc"]
            feed_history.public_prices(c, current, int(now.timestamp()) + 86400)
            self.assertNotEqual(visible["version"], current["version"])
            self.assertEqual(supply.rate(current, day)["price"], 15000)
        self.guest.post(
            "/api/orders", json=self.payload(version=visible["version"])
        ).raise_for_status()
        self.assertEqual(self.guest.get("/api/mine").json()[0]["total"], 24000)
        self.manager.post(
            url, json={"departure": day, "version": query()["version"]}
        ).raise_for_status()
        response = self.guest.post(
            "/api/orders", json=self.payload(version=visible["version"])
        )
        self.assertEqual(response.status_code, 409)

    def test_late_and_missing(self):
        day, tid = self.bind()
        tomorrow = datetime.now(UTC).date() + timedelta(days=1)
        res = self.manager.post(
            self.endpoint + "shift",
            json=dict(
                minute=540,
                paused=[str(tomorrow)],
                version=self.manager.get(self.endpoint + "records").json()["version"],
            ),
        )
        res.raise_for_status()
        start = res.json()["start"]
        with storage.db(True) as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM feed_arrival").fetchone()[0], 1
            )
            c.execute(
                "INSERT INTO feed_arrival VALUES(?,?,?,?)",
                (tid, "abc", start + 86400, start + 86400 + 36000),
            )
            actual = feed_history.history(
                c, supply.feed_catalog(c)["abc"], start + 2 * 86400 + 36000
            )
            self.assertEqual(
                [v["state"] for v in actual], ["пропуск", "опоздание", "выходной"]
            )

    def test_errors_are_reproducible_and_redacted(self):
        for bad in [
            {"rates": {"2030-01-01": {"price": 87345, "capacity": -5}}},
            {"rates": {"x": {"price": 87345, "capacity": 5}}},
            {"unit": "night"},
            {"unit": "room"},
            {"unit": "wrong"},
            {"package_version": 5},
            {"country": ""},
            {"rates": []},
            {"unknown_input": "commercial"},
        ]:
            with self.assertRaises(ValidationError) as exc:
                supply.Offer.model_validate({"key": "private", "rates": {}, **bad})
            example = rejected_example(exc.exception)
            for token in ["87345", "private", "commercial"]:
                self.assertNotIn(token, json.dumps(example))
            with self.assertRaises(ValidationError):
                supply.Offer.model_validate(example)
