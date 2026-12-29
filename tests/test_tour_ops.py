"""Local account, document, approval, integration and privacy regressions."""

import os
import sqlite3
import time
import unittest
from datetime import date, timedelta
from io import BytesIO
from unittest.mock import patch

import api
import httpx
from PIL import Image

import jobs
import storage
import supply
import tour_ops


class TestTourOps(unittest.TestCase):
    setUp = api.TestTravel.setUp
    login = api.TestTravel.login
    payload = api.TestTravel.payload
    book = api.TestTravel.book
    change = api.TestTravel.change

    def agency(self):
        response = self.manager.get("/api/admin/agency")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def ops(self):
        return self.guest.get("/api/mine").json()[0]["ops"]

    def start_request(self):
        code = self.book()
        url = f"/api/admin/agency/{code}/request"
        self.assertEqual(self.guest.post(url, json={}).status_code, 403)
        self.assertEqual(self.manager.post(url, json={}).status_code, 200)
        self.assertEqual(self.manager.post(url, json={}).status_code, 409)
        return code

    @staticmethod
    def post_file(actor, code, raw=None):
        if raw is None:
            out = BytesIO()
            photo = Image.new("RGB", (40, 40), "white")
            exif = Image.Exif()
            exif[270] = "EXIF_TEST"
            photo.save(out, "JPEG", exif=exif)
            raw = out.getvalue()
        return actor.post(
            f"/api/orders/{code}/attachment",
            content=raw,
            headers={"Content-Type": "application/octet-stream"},
        )

    def test_reminders_single_upload_staff_access_and_purge(self):
        code = self.start_request()
        follow = f"/api/orders/{code}/followup"
        endpoint = f"/api/admin/agency/{code}/attachment"
        self.assertTrue(self.ops()["remind"])
        self.assertEqual(
            self.other.post(follow, json={"action": "mute"}).status_code, 404
        )
        self.guest.post(follow, json={"action": "mute"}).raise_for_status()
        self.assertFalse(self.ops()["remind"])
        self.guest.post(follow, json={"action": "resume"}).raise_for_status()
        for _ in range(2):
            self.guest.post(follow, json={"action": "seen"}).raise_for_status()
        self.assertFalse(self.ops()["remind"])
        self.assertEqual(self.post_file(self.other, code).status_code, 404)
        self.assertEqual(
            self.post_file(self.guest, code, b"not a photo").status_code, 422
        )
        self.assertEqual(self.post_file(self.guest, code).status_code, 200)
        self.assertEqual(self.post_file(self.guest, code).status_code, 409)
        self.assertFalse(self.ops()["requested"])
        self.assertFalse(self.ops()["remind"])
        stats = self.agency()["requests"]
        self.assertEqual(
            stats,
            {
                "asked": 1,
                "reminded": 1,
                "after_notice": 1,
                "without_notice": 0,
                "opt_out": 1,
            },
        )
        revision = self.ops()["revision"]
        endpoint += f"?revision={revision}"
        self.assertEqual(self.guest.get(endpoint).status_code, 403)
        photo = self.manager.get(endpoint)
        self.assertEqual(photo.status_code, 200)
        self.assertNotIn(b"EXIF_TEST", photo.content)
        self.assertIn("no-store", photo.headers["cache-control"])
        self.assertNotIn(code, str(self.agency()["events"]))
        with sqlite3.connect(jobs.backup(storage.DB.parent / "copy.db")) as snapshot:
            self.assertEqual(
                snapshot.execute("SELECT count(*) FROM travel_attachments").fetchone()[
                    0
                ],
                0,
            )
        self.assertEqual(
            self.manager.post(
                f"/api/admin/agency/{code}/checked", json={"revision": revision}
            ).status_code,
            200,
        )
        self.assertEqual(self.manager.get(endpoint).status_code, 404)
        self.assertTrue(self.ops()["checked"])
        self.assertEqual(self.agency()["files"], [])

    def test_retention_cancellation_and_owner_delete(self):
        code = self.start_request()
        self.post_file(self.guest, code).raise_for_status()
        revision = self.ops()["revision"]
        self.guest.post(
            f"/api/orders/{code}/followup",
            json={"action": "remove", "revision": revision},
        ).raise_for_status()
        self.assertTrue(self.ops()["requested"])
        self.post_file(self.guest, code).raise_for_status()
        self.assertNotEqual(self.ops()["revision"], revision)
        self.assertEqual(
            self.manager.post(
                f"/api/admin/agency/{code}/checked", json={"revision": revision}
            ).status_code,
            409,
        )
        self.assertTrue(self.ops()["stored"])
        with storage.db(True) as c:
            c.execute("UPDATE travel_attachments SET expires=0")
        self.assertFalse(self.ops()["stored"])
        self.assertEqual(jobs.purge(), {"removed": 1})
        self.manager.post(
            f"/api/admin/agency/{code}/request", json={}
        ).raise_for_status()
        self.post_file(self.guest, code).raise_for_status()
        self.change(code, "cancelled", actor=self.guest).raise_for_status()
        self.assertIsNone(self.ops())
        self.assertEqual(self.agency()["files"], [])
        self.assertEqual(self.post_file(self.guest, code).status_code, 409)
        with storage.db() as c:
            self.assertFalse(c.execute("SELECT 1 FROM travel_attachments").fetchone())

    def test_memo_and_pending_demo_policy(self):
        code = self.book()
        endpoint = f"/api/admin/agency/{code}/issued"
        with storage.db(True) as c:
            c.execute("""INSERT INTO compare_policies(order_id,quote_id,provider,title,amount,expires,version,consent_at)
                    SELECT id,'demo','Демо','Поездка',100,123456,'1',1 FROM orders""")
        self.assertEqual(self.manager.post(endpoint, json={}).status_code, 409)
        self.assertEqual(self.agency()["policies"][0]["code"], code)
        self.assertFalse(self.ops()["memo"])
        self.change(code, "confirmed").raise_for_status()
        with storage.db(True) as c:
            c.execute(
                "UPDATE orders SET start=?",
                ((date.today() + timedelta(days=3)).isoformat(),),
            )
        self.assertTrue(self.ops()["memo"])
        self.assertEqual(self.guest.post(endpoint, json={}).status_code, 403)
        self.manager.post(endpoint, json={}).raise_for_status()
        self.assertEqual(self.agency()["policies"], [])
        self.assertEqual(
            self.guest.get("/api/mine").json()[0]["policy"]["status"], "issued"
        )
        self.guest.post(
            f"/api/orders/{code}/followup", json={"action": "mute"}
        ).raise_for_status()
        self.assertFalse(self.ops()["memo"])
        self.change(code, "cancelled", 2).raise_for_status()
        self.assertIsNone(self.ops())

    def test_approval_and_auto_withdrawal(self):
        url = "/api/admin/agency/campaign"
        data = {
            "tour_id": self.t["id"],
            "version": self.t["version"],
            "title": "Семейный тур",
            "until": date.today().isoformat(),
        }
        self.assertEqual(self.guest.post(url, json=data).status_code, 403)
        self.assertEqual(
            self.manager.post(url, json={**data, "version": 99}).status_code, 409
        )
        self.assertEqual(
            self.manager.post(url, json={**data, "until": "2000-01-01"}).status_code,
            422,
        )
        result = self.manager.post(url, json=data).json()
        self.assertEqual(self.manager.post(url, json=data).status_code, 409)
        response = self.other.get("/api/home")
        self.assertEqual(
            response.json()["tours"][0]["promo"]["source"], str(result["id"])
        )
        self.assertNotIn("staff@example.org", response.text)
        self.assertEqual(self.agency()["campaigns"][0]["approver"], "staff@example.org")
        with patch.object(
            tour_ops,
            "today",
            return_value=(date.today() + timedelta(days=1)).isoformat(),
        ):
            self.assertNotIn("promo", self.guest.get("/api/home").json()["tours"][0])
            self.assertFalse(self.agency()["campaigns"][0]["active"])
        with storage.db(True) as c:
            c.execute("UPDATE tours SET version=version+1")
        self.assertNotIn("promo", self.guest.get("/api/home").json()["tours"][0])
        self.manager.post(
            url + "/" + str(result["id"]) + "/close", json={}
        ).raise_for_status()
        self.assertIsNotNone(self.agency()["campaigns"][0]["closed_at"])

    def test_mass_audit_revoke_and_no_private_values(self):
        self.assertEqual(self.other.get("/api/admin/agency").status_code, 403)
        data = {"kind": "orders", "records": 50}
        self.assertEqual(
            self.guest.post("/api/admin/agency/export", json=data).status_code, 403
        )
        self.manager.post("/api/admin/agency/export", json=data).raise_for_status()
        event = self.agency()["events"][0]
        self.assertEqual(event["event"], "csv_orders")
        self.assertEqual(event["records"], 50)
        self.assertNotIn("@", str(event))
        with storage.db(True) as c:
            actor = c.execute("SELECT id FROM accounts WHERE role='staff'").fetchone()[
                0
            ]
            for _ in range(2):
                tour_ops.office_status(c, actor, [{"code": "TEST"} for i in range(50)])
        self.assertEqual(sum(r["event"] == "bulk" for r in self.agency()["events"]), 1)
        with storage.db(True) as c:
            c.execute("UPDATE accounts SET role='client' WHERE role='staff'")
            self.assertEqual(
                c.execute(
                    "SELECT event FROM travel_audit ORDER BY id DESC LIMIT 1"
                ).fetchone()[0],
                "staff_removed",
            )
        self.assertEqual(self.manager.get("/api/admin/agency").status_code, 403)

    def test_feed_health_and_empty_vs_transport_error(self):
        with storage.db(True) as c:
            c.execute(
                "UPDATE tours SET supplier='One',feed_key='A',dates='[]',synced_at=? WHERE id=1",
                (int(time.time()),),
            )
            c.execute("UPDATE tours SET supplier='Two',feed_key='B' WHERE id=2")
        self.assertEqual(
            [r["state"] for r in self.agency()["suppliers"]],
            ["empty", "stale", "disabled"],
        )
        query = {
            "country": 1,
            "origin": 1,
            "start": date.today().isoformat(),
            "nights": 2,
            "adults": 2,
        }
        with (
            patch.object(supply, "DEMO", False),
            patch.dict(
                os.environ, SAMO_TOKEN="fake", SAMO_API_URL="https://example.org"
            ),
            patch.object(supply, "load_json") as client,
        ):
            client.side_effect = httpx.ConnectTimeout("unavailable")
            self.assertEqual(
                self.manager.post("/api/admin/samo", json=query).status_code, 502
            )
            self.assertEqual(self.agency()["suppliers"][-1]["state"], "offline")
            client.side_effect = None
            client.return_value = {"SearchTour_PRICES": []}
            self.assertEqual(
                self.manager.post("/api/admin/samo", json=query).json(), []
            )
            self.assertEqual(self.agency()["suppliers"][-1]["state"], "no_offers")

    def test_campaign_funnel_and_net(self):
        visit = {"journey": "a" * 32, "tour_id": self.t["id"], "source": "email"}
        for event in ["view", "view", "click", "error"]:
            self.guest.post(
                "/api/compare/events", json=[{**visit, "event": event}]
            ).raise_for_status()
        amount = self.t["price"] * 2
        code = self.book(comparison={**visit, "previous": amount, "accepted": amount})
        self.change(code, "confirmed").raise_for_status()
        with storage.db(True) as c:
            c.execute("UPDATE orders SET paid=1,refunded=1200")
        result = self.agency()["results"]
        s = result["sources"][0]
        self.assertEqual(s["net"], amount - 1200)
        self.assertEqual(s["source"], "email")
        self.assertTrue(
            all(
                s[k] == 1
                for k in ["views", "clicks", "orders", "confirmed", "paid", "errors"]
            )
        )
        self.assertEqual(result["variants"][0]["errors"], 1)


if __name__ == "__main__":
    unittest.main()
