"""Checks against separate temporary databases and synthetic provider responses."""

import json
import time
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import api
import httpx

import assistant_checks
import integrations
import review_cases
import storage
import tour_ops


class Checks(unittest.TestCase):
    setUp = api.TestTravel.setUp
    login = api.TestTravel.login
    payload = api.TestTravel.payload
    book = api.TestTravel.book
    change = api.TestTravel.change

    def dashboard(self):
        return self.manager.get("/api/admin/checks").raise_for_status().json()

    def test_access_and_no_private_fields(self):
        self.assertEqual(self.guest.get("/api/admin/checks").status_code, 403)
        for url, body in [
            ("feed/preview", {}),
            (
                "checks/margin",
                {
                    "tour_id": 1,
                    "version": 1,
                    "unit": 50,
                    "base_fx": 1,
                    "next_fx": 1,
                    "change": 5,
                },
            ),
            ("checks/1/decision", {"revision": 1}),
        ]:
            self.assertEqual(
                self.guest.post("/api/admin/" + url, json=body).status_code, 403
            )
        self.book(name="PRIVATE_MARKER")
        self.assertNotIn("PRIVATE_MARKER", str(self.dashboard()))

    def test_projection_terms_and_history(self):
        with storage.db(True) as c:
            c.execute("UPDATE tours SET cancel_rule='limited'")
        code = self.book()
        self.change(code, "confirmed").raise_for_status()
        with storage.db(True) as c:
            c.execute("UPDATE orders SET paid=1")
            c.execute("UPDATE tours SET cancel_rule='strict'")
        row = self.dashboard()["refunds"][0]
        self.assertEqual(
            (row["rule"], row["low"], row["high"]), ("limited", None, None)
        )
        with storage.db(True) as c:
            c.execute("UPDATE tours SET cancel_rule='limited'")
        stamp = int(time.time())
        for i in range(10):
            old = self.book()
            with storage.db(True) as c:
                c.execute(
                    """UPDATE orders SET start=?,state='completed',total=1000,paid=1,
                  payment=?,refunded=? WHERE code=?""",
                    (
                        (date.today() - timedelta(days=10)).isoformat(),
                        old,
                        (i + 1) * 20,
                        old,
                    ),
                )
                c.execute(
                    "UPDATE forecast_terms SET paid_at=? WHERE code=?",
                    (stamp - 90 * 86400, old),
                )
                c.execute(
                    """INSERT INTO refunds(key,code,amount,created,note,status)
                   VALUES(?,?,?,?,'test','succeeded')""",
                    (old, old, (i + 1) * 20, stamp - 15 * 86400),
                )
                c.execute(
                    "UPDATE refund_settled SET stamp=? WHERE ref=?",
                    (stamp - 15 * 86400, old),
                )
        projection = self.dashboard()["refunds"][0]
        self.assertEqual(projection["n"], 10)
        self.assertEqual(projection["low"], round(row["total"] * 0.02))
        self.assertEqual(projection["high"], round(row["total"] * 0.18))
        self.assertEqual(self.guest.get("/api/mine").json()[-1]["refunded"], 0)

    def test_margin_skips_holds_and_sales(self):
        code = self.book()
        self.change(code, "confirmed").raise_for_status()
        self.book(reserve=True)
        query = {
            "tour_id": self.t["id"],
            "version": self.t["version"],
            "unit": 100,
            "base_fx": 90,
            "next_fx": 95,
            "change": 20,
        }
        endpoint = "/api/admin/checks/margin"
        before = self.guest.get("/api/mine").json()
        r = self.manager.post(endpoint, json=query).raise_for_status().json()
        n = sum(self.t["slots"].values()) - 4
        self.assertEqual(r["seats"], n)
        self.assertEqual(r["delta"], n * (9000 - 11400))
        self.assertEqual(self.guest.get("/api/mine").json(), before)
        self.assertEqual(
            self.manager.post(endpoint, json={**query, "version": 99}).status_code, 409
        )
        self.assertEqual(
            self.manager.post(endpoint, json={**query, "base_fx": 0}).status_code, 422
        )

    def test_feed_atomic_preview_revision_and_omission(self):
        endpoint = "/api/admin/feed"
        now = int(time.time())
        with storage.db(True) as c:
            for i, key in enumerate(["one", "two"], 1):
                c.execute(
                    "UPDATE tours SET supplier='X',feed_key=? WHERE id=?", (key, i)
                )

        def snapshot():
            with storage.db() as c:
                return [
                    tuple(x)
                    for x in c.execute(
                        "SELECT rates,dates,version,synced_at FROM tours"
                    )
                ]

        day = self.t["dates"][0]
        sample = {"price": 20000, "capacity": 1}
        offers = [{"key": k, "rates": {day: sample}} for k in ("one", "two")]
        feed = {"generated_at": now, "currency": "RUB", "offers": offers}
        old = snapshot()
        bad = self.manager.post(
            endpoint + "/preview",
            json={
                **feed,
                "offers": [
                    *offers,
                    {"key": "bad", "rates": {day: {**sample, "capacity": -1}}},
                ],
            },
        ).json()
        self.assertEqual((bad["bad"], bad["token"]), (1, None))
        result = self.manager.post(endpoint + "/preview", json=feed).json()
        self.assertTrue(result["changed"] and result["token"])
        self.assertEqual(snapshot(), old)
        token = result["token"]
        self.assertEqual(
            self.manager.post(
                endpoint + "?revision=" + token, json={**feed, "generated_at": now + 1}
            ).status_code,
            409,
        )
        self.assertEqual(snapshot(), old)
        self.manager.post(endpoint + "?revision=" + token, json=feed).raise_for_status()
        twice = self.manager.post(endpoint, json=feed).raise_for_status().json()
        self.assertEqual(twice["changed"], 0)
        newer = {
            **feed,
            "generated_at": now + 1,
            "offers": [{"key": "one", "rates": {day: {"price": 10, "capacity": 0}}}],
        }
        self.assertEqual(
            len(self.manager.post(endpoint + "/preview", json=newer).json()["missing"]),
            1,
        )
        self.assertEqual(self.manager.post(endpoint, json=newer).status_code, 409)
        approved = self.manager.post(endpoint+"/preview", json=newer).json()
        self.assertEqual(approved["alarms"], [{"key":"one","day":day}])
        self.manager.post(endpoint+"?approve=true&revision="+approved["token"], json=newer).raise_for_status()
        with storage.db() as c:
            products = {t["title"]: t for t in tour_ops.supplier_status(c)}
            a, b = [
                products[x[0]]
                for x in c.execute(
                    "SELECT title FROM tours WHERE id IN(1,2) ORDER BY id"
                )
            ]
            self.assertEqual(a["state"], "empty")
            self.assertIsNone(a["missing_since"])
            self.assertEqual(b["state"], "available")
            self.assertTrue(b["missing_since"])
        self.manager.post(
            endpoint, json={**feed, "generated_at": now + 2}
        ).raise_for_status()
        with storage.db() as c:
            self.assertEqual(
                c.execute("SELECT COUNT(*) FROM price_observations").fetchone()[0], 0
            )

    def test_review_once_reopen_and_first_decision(self):
        code = self.book()
        self.change(code, "confirmed").raise_for_status()
        with storage.db(True) as c:
            c.execute("UPDATE orders SET paid=1,payment='one',refunded=20")
        with storage.db(True) as c:
            c.execute("UPDATE review_cases SET opened=opened-75,since=since-75")
        pending = self.dashboard()["review"]["pending"]
        self.assertEqual(len(pending), 1)
        self.assertGreaterEqual(pending[0]["age"], 75)
        self.assertEqual(
            self.dashboard()["review"]["pending"][0]["id"], pending[0]["id"]
        )
        url = f"/api/admin/checks/{pending[0]['id']}/decision"
        for expect in (200, 409):
            self.assertEqual(
                self.manager.post(url, json={"revision": 1}).status_code, expect
            )
        with storage.db(True) as c:
            c.execute(
                """INSERT INTO refunds(key,code,amount,note,created,status)
               VALUES('one',?,20,'test',1,'succeeded')""",
                (code,),
            )
        review = self.dashboard()["review"]
        self.assertEqual(review["pending"], [])
        self.assertGreaterEqual(review["stats"][0]["p90"], 75)
        with storage.db(True) as c:
            c.execute("UPDATE orders SET refunded=21")
        reopened = self.dashboard()["review"]
        self.assertEqual(len(reopened["pending"]), 1)
        self.assertEqual(reopened["pending"][0]["reopened"], 1)
        self.assertEqual(reopened["stats"][0]["reopened"], 1)
        self.assertIsNone(reopened["stats"][0]["median"])
        self.assertEqual(self.guest.get("/api/mine").json()[0]["state"], "confirmed")
        storage.setup()
        self.assertEqual(self.dashboard()["review"]["pending"][0]["reopened"], 1)

    def test_no_incident_during_matching_refund(self):
        code = self.book()
        with storage.db(True) as c:
            c.execute("UPDATE orders SET paid=1,payment='one'")
            c.execute(
                """INSERT INTO refunds(key,code,amount,note,created,status)
               VALUES('one',?,20,'test',unixepoch(),'unknown')""",
                (code,),
            )
        with storage.db(True) as c:
            c.execute("UPDATE refunds SET status='succeeded'")
            c.execute("UPDATE orders SET refunded=20")
        with storage.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM review_cases").fetchone()[0], 0
            )
        with storage.db(True) as c:
            c.execute(
                "INSERT INTO refunds(key,code,amount,note,created,status) VALUES('two',?,20,'test',1,'unknown')",
                (code,),
            )
        self.assertEqual(
            self.dashboard()["review"]["pending"][0]["reason"], "unverified"
        )

    def test_policy_review_and_percentiles(self):
        code = self.book()
        with storage.db(True) as c:
            c.execute("""INSERT INTO compare_policies(order_id,quote_id,provider,title,amount,expires,version,consent_at)
                    SELECT id,'demo','Демо','Поездка',100,123456,'1',1 FROM orders""")
        self.change(code, "confirmed").raise_for_status()
        self.assertEqual(self.dashboard()["review"]["pending"][0]["kind"], "policy")
        self.manager.post(
            f"/api/admin/agency/{code}/issued", json={}
        ).raise_for_status()
        self.assertEqual(self.dashboard()["review"]["stats"][1]["closed"], 1)
        case = self.dashboard()["review"]["issued"][0]
        url = f"/api/admin/checks/{case['id']}/reopen"
        self.assertEqual(
            self.guest.post(url, json={"revision": case["revision"]}).status_code, 403
        )
        self.manager.post(url, json={"revision": case["revision"]}).raise_for_status()
        self.assertEqual(
            self.manager.post(url, json={"revision": case["revision"]}).status_code, 409
        )
        self.assertEqual(self.dashboard()["review"]["stats"][1]["reopened"], 1)
        # The open case above is excluded, ten closed cases took 1…10 seconds.
        codes = [self.book() for _ in range(10)]
        with storage.db(True) as c:
            c.executemany(
                """INSERT INTO review_cases(code,kind,reason,opened,since,first_decision,closed)
                    VALUES(?,'policy','pending',0,0,?,50)""",
                [(v, i) for i, v in enumerate(codes, 1)],
            )
            stats = review_cases.stats(c)["stats"][1]
            self.assertEqual(
                (stats["closed"], stats["median"], stats["p90"]), (10, 5.5, 9)
            )

    def test_fixed_ai_inventory_and_injected_output(self):
        suite = assistant_checks.suite()
        self.assertEqual(len(suite["cases"]), 6)
        self.assertTrue(all(x["passed"] for x in suite["cases"]))
        with patch.object(integrations, "ai_ready", return_value=True):
            for change in (
                {"services": ["Придумано"]},
                {"price": 1},
                {"start": "2000-01-01"},
                {"extra": "must not leak"},
            ):

                def fake(task, data, change=change):
                    t = data["каталог"][0]
                    return json.dumps(
                        {
                            "offers": [
                                {
                                    **{
                                        k: t[k]
                                        for k in ("id", "price", "start", "services")
                                    },
                                    **change,
                                }
                            ]
                        }
                    )

                with patch.object(integrations, "generate", side_effect=fake):
                    answer = self.guest.post("/api/assistant", json={"query": "Алтай"})
                    self.assertEqual(answer.status_code, 409)
                    self.assertNotIn("must not leak", answer.text)
            with patch.object(
                integrations, "generate", side_effect=httpx.ReadTimeout("test")
            ):
                self.assertEqual(
                    self.guest.post(
                        "/api/assistant", json={"query": "Алтай"}
                    ).status_code,
                    502,
                )


if __name__ == "__main__":
    unittest.main()

class FeedPackets(unittest.TestCase):
    setUp=api.TestTravel.setUp
    login=api.TestTravel.login

    def test_atomic_packages_and_sanitized_diagnostics(self):
        import supply
        endpoint="/api/admin/feed"
        with storage.db(True) as c:
            c.execute("UPDATE tours SET supplier='Demo',feed_key='X' WHERE id=1")
        dates=["2029-07-02","2029-07-01"]
        rates={d:{"price":15000,"capacity":1} for d in dates}
        item=dict(key="X",rates=rates,package_version=8,mandatory={"version":8,"amounts":dict.fromkeys(dates,55)})
        feed=dict(offers=[item],currency="RUB",generated_at=int(time.time()))
        self.manager.post(endpoint,json=feed).raise_for_status()
        item["package_version"]=9
        feed["generated_at"]+=1
        rates[dates[0]]["price"]=21000
        self.assertEqual(self.manager.post(endpoint,json=feed).status_code,422)
        with storage.db() as c:
            self.assertEqual(supply.rate(supply.feed_catalog(c)["X"],dates[0])["price"],15055)
        item["mandatory"]["version"]=9
        rates[dates[1]]["price"]=24000
        changes=self.manager.post(endpoint+"/preview",json=feed).json()["changes"]
        self.assertEqual([r["day"] for r in changes],sorted(dates))
        rates[dates[0]]={"price":21000,"seats":2}
        fault=self.manager.post(endpoint+"/preview",json=feed).json()["faults"][0]
        self.assertIn("capacity",fault["reason"])
        self.assertIn("seats",fault["reason"])
        self.assertNotIn("21000",str(fault["example"]))
        with self.assertRaises(ValueError):
            supply.Offer.model_validate(fault["example"])
