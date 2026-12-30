"""Integrated travel service checks on per-test, isolated SQLite databases."""

import secrets
import sqlite3
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import patch

import api
from fastapi.testclient import TestClient

import jobs
import server
import storage
import travel_service as service


class TestTripService(unittest.TestCase):
    setUp = api.TestTravel.setUp
    login = api.TestTravel.login
    payload = api.TestTravel.payload
    book = api.TestTravel.book
    change = api.TestTravel.change

    def add_user(self, actor, email):
        actor.post(
            "/api/auth",
            json={"register": True, "email": email, "password": secrets.token_hex(12)},
        ).raise_for_status()
        return actor

    def confirmed(self, price=45000):
        self.add_user(self.guest, "owner@example.org")
        self.add_user(self.other, "other@example.org")
        with storage.db(True) as c:
            c.execute(
                "UPDATE tours SET price=?, rates='{}' WHERE id=?", (price, self.t["id"])
            )
        code = self.book(people=1)
        self.change(code, "confirmed").raise_for_status()
        return code

    def new_client(self):
        return TestClient(server.app, headers={"X-Mango": "1"})

    def state(self, actor=None):
        answer = (actor or self.guest).get("/api/trip")
        answer.raise_for_status()
        return answer.json()

    def test_split_only_for_traveller_accounts(self):
        for actor in (self.manager, self.guest):
            code = self.book(actor, people=1)
            self.change(code, "confirmed").raise_for_status()
            res = self.manager.post(
                f"/api/trip/{code}/allocation",
                json={"company": self.t["price"] - 5000, "upgrade": 5000},
            )
            self.assertEqual(res.status_code, 409)
            item = self.state(self.manager)["orders"][0]
            self.assertFalse(item["client_owned"])
            self.assertIsNone(item["allocation"])

    def test_flight_designators_and_dates_in_supplier_mail(self):
        for text in [
            "Рейс СУ 123 или су 124",
            "Рейс SU 1234 или 5Н 1234",
            "Flight changed from 17 Nov to 18 Nov",
            "Flight on 17 Nov at 12:15",
            "С 12 на 13 ноября",
        ]:
            with self.subTest(text=text):
                self.assertIsNone(service.flight_excerpt(text))
        for text, expected in [
            ("Рейс СУ 123 с 17 на 18 ноября", "СУ123"),
            ("Вылет рейса 5Н 1234", "5Н1234"),
            ("Рейс су-231 изменён", "СУ231"),
            ("Flight TO 1245 changed from 17 Nov to 18 Nov", "TO1245"),
            ("S7 130 и S7-130", "S7130"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(service.flight_excerpt(text)["flight"], expected)

    def test_all_active_batches_remain_cancellable(self):
        ids = [
            self.manager.post("/api/trip/batch", json={"tours": [self.t["id"]]}).json()[
                "batch"
            ]
            for _ in range(12)
        ]
        view = self.state(self.manager)["batches"]
        self.assertEqual([b["id"] for b in view], list(reversed(ids)))
        for n in ids[1:]:
            self.manager.post(f"/api/trip/batch/{n}/cancel", json={}).raise_for_status()
        view = self.state(self.manager)["batches"]
        self.assertEqual(len(view), 11)
        self.assertEqual(view[-1]["id"], ids[0])
        self.assertIsNone(view[-1]["cancelled"])
        self.manager.post(
            f"/api/trip/batch/{ids[0]}/cancel", json={}
        ).raise_for_status()
        self.assertFalse(service.process_batch())

    def test_split_and_cancel_immutable_company_statement(self):
        code = self.confirmed()
        path = f"/api/trip/{code}/"
        split = {"company": 40000, "upgrade": 5000}
        self.assertEqual(
            self.guest.post(path + "allocation", json=split).status_code, 403
        )
        self.assertEqual(
            self.manager.post(
                path + "allocation", json=dict(split, upgrade=2000)
            ).status_code,
            409,
        )
        self.manager.post(path + "allocation", json=split).raise_for_status()
        self.assertEqual(
            self.other.post(path + "approve/personal", json={}).status_code, 404
        )
        self.assertEqual(
            self.guest.post(path + "approve/company", json={}).status_code, 403
        )
        doc = self.manager.post(path + "approve/company", json={}).json()
        self.assertEqual(doc["amount"], 40000)
        url = path + "documents/" + str(doc["id"])
        first = self.guest.get(url)
        self.assertIn("40000 ₽", first.text)
        self.assertEqual(self.other.get(url).status_code, 404)
        second = self.guest.post(path + "approve/personal", json={}).json()
        self.assertEqual(second["amount"], 5000)
        self.assertEqual(
            self.guest.post(path + "approve/personal", json={}).json(), second
        )
        self.assertEqual(len(self.state()["orders"][0]["documents"]), 2)
        for _ in range(2):
            self.assertEqual(
                self.guest.post(path + "remove-upgrade", json={}).json()["total"], 40000
            )
        self.assertEqual(first.content, self.guest.get(url).content)
        self.assertEqual(len(self.state()["orders"][0]["documents"]), 3)
        self.assertEqual(self.guest.get("/api/mine").json()[0]["total"], 45000)

    def test_time_only_flight_diff_keeps_offsets_and_requires_two_decisions(self):
        code = self.confirmed()
        path = f"/api/trip/{code}/"
        day = self.t["dates"][0]
        old = f"{day}T09:45+03:00"
        new = f"{day}T11:30+03:00"
        msg = f"Рейс SU 1234, вместо {old} вылет {new}. Конфиденциально."
        with storage.db() as c:
            before = dict(c.execute("SELECT * FROM orders").fetchone())
        response = self.manager.post(
            path + "extract", json={"message": msg + " Ещё рейс U6 99."}
        )
        self.assertEqual(response.json(), {"draft": None})
        self.assertFalse(self.state(self.manager)["orders"][0]["changes"])
        data = self.manager.post(path + "extract", json={"message": msg}).json()[
            "draft"
        ]
        self.assertEqual(data["flight"], "SU1234")
        self.assertEqual(
            msg[data["start_offset"] :][: len(data["excerpt"])], data["excerpt"]
        )
        self.assertNotIn("Конфиденциально", str(self.state(self.manager)))
        self.assertFalse(self.state()["orders"][0]["changes"])
        decide = path + "flight/" + str(data["id"])
        self.assertEqual(
            self.guest.post(decide, json={"accept": True}).status_code, 409
        )
        with storage.db() as c:
            self.assertEqual(before, dict(c.execute("SELECT * FROM orders").fetchone()))
            self.assertEqual(
                c.execute("SELECT count(*) FROM deliveries").fetchone()[0], 0
            )
        self.manager.post(decide, json={"accept": True}).raise_for_status()
        change = self.state()["orders"][0]["changes"][0]
        self.assertEqual([change["previous"], change["proposed"]], [old, new])
        self.assertNotIn("excerpt", change)
        self.assertEqual(
            self.other.post(decide, json={"accept": True}).status_code, 404
        )
        answer = self.guest.post(decide, json={"accept": True})
        self.assertEqual(answer.json()["status"], "accepted")
        self.assertEqual(
            self.guest.post(decide, json={"accept": True}).status_code, 409
        )
        self.assertIn(
            new,
            self.guest.post(path + "urgent", json={"topic": "departure"}).json()[
                "answer"
            ],
        )

    def test_discarded_draft_is_never_visible_and_stale_approval_is_rejected(self):
        code = self.confirmed()
        path = f"/api/trip/{code}/"
        day = self.t["dates"][0]
        msg = f"Рейс U6 101. {day}T08:30+02:00 → {day}T08:30+03:00."
        ambiguous = self.manager.post(
            path + "extract", json={"message": msg + " или su 305"}
        )
        self.assertIsNone(ambiguous.json()["draft"])
        rev = self.manager.post(path + "extract", json={"message": msg}).json()[
            "draft"
        ]["id"]
        self.manager.post(
            path + "flight/" + str(rev), json={"accept": False}
        ).raise_for_status()
        self.assertFalse(self.state()["orders"][0]["changes"])
        self.assertEqual(
            self.state(self.manager)["orders"][0]["changes"][0]["status"], "declined"
        )
        invalid = self.manager.post(
            path + "extract",
            json={"message": msg, "old": day + "T08:30", "new": day + "T09:30+03:00"},
        )
        self.assertEqual(invalid.status_code, 422)
        next_revision = self.manager.post(
            path + "extract", json={"message": msg}
        ).json()["draft"]["id"]
        self.assertNotEqual(rev, next_revision)
        self.assertEqual(
            self.manager.post(
                path + "flight/" + str(rev), json={"accept": True}
            ).status_code,
            409,
        )
        self.assertFalse(self.state()["orders"][0]["changes"])

    def test_one_time_handoff_minimal_data_concurrent_and_expiring(self):
        self.add_user(self.guest, "client@example.org")
        details = {
            "tour": self.t["id"],
            "departure": self.t["dates"][0],
            "consent": True,
        }
        for extra in ({"passport": "private"}, {"consent": False}):
            self.assertEqual(
                self.guest.post(
                    "/api/trip/handoff", json={**details, **extra}
                ).status_code,
                422,
            )
        n = self.guest.post("/api/trip/handoff", json=details).json()["number"]

        def redeem():
            return self.manager.post("/api/trip/redeem", json={"number": n})

        self.assertEqual(
            self.guest.post("/api/trip/redeem", json={"number": n}).status_code, 403
        )
        with ThreadPoolExecutor(2) as pool:
            results = [p.result() for p in [pool.submit(redeem), pool.submit(redeem)]]
        self.assertEqual(sorted(r.status_code for r in results), [200, 404])
        answer = next(r.json() for r in results if r.status_code == 200)
        self.assertEqual(set(answer), {"route", "departure", "arrival"})
        self.assertIn(self.t["place"], answer["route"])
        n = self.guest.post("/api/trip/handoff", json=details).json()["number"]
        with closing(
            sqlite3.connect(jobs.backup(storage.DB.parent / "snapshot.db"))
        ) as snapshot:
            self.assertEqual(
                snapshot.execute("SELECT count(*) FROM trip_handoff").fetchone()[0], 0
            )
        with patch.object(service, "now", return_value=service.now() + 600):
            self.assertEqual(redeem().status_code, 404)

    def test_payment_in_progress_blocks_both_adjustments_until_reconciled(self):
        trip = self.confirmed()
        regular = self.book(people=1)
        self.change(regular, "confirmed").raise_for_status()
        self.manager.post(
            f"/api/trip/{trip}/allocation", json={"company": 40000, "upgrade": 5000}
        ).raise_for_status()
        self.guest.post(
            f"/api/trip/{trip}/approve/personal", json={}
        ).raise_for_status()
        with storage.db(True) as c:
            c.execute("UPDATE orders SET pay_key=code")
        correction = {"label": "Экскурсия", "amount": 3000, "event": "excursion-88"}
        for actor, route, payload in [
            (self.guest, f"/api/trip/{trip}/remove-upgrade", {}),
            (self.manager, f"/api/trip/{regular}/correction", correction),
        ]:
            self.assertEqual(actor.post(route, json=payload).status_code, 409)
        for order in self.state()["orders"]:
            self.assertTrue(order["awaiting_payment"])
            self.assertEqual(order["net"], order["total"])
        with storage.db(True) as c:
            c.execute("UPDATE orders SET paid=1 WHERE code=?", (trip,))
            c.execute("UPDATE orders SET pay_key=NULL WHERE code=?", (regular,))
        self.guest.post(f"/api/trip/{trip}/remove-upgrade", json={}).raise_for_status()
        self.manager.post(
            f"/api/trip/{regular}/correction", json=correction
        ).raise_for_status()
        for order in self.state()["orders"]:
            self.assertFalse(order["awaiting_payment"])
            self.assertLess(order["net"], order["total"])

    def test_partial_cancel_immutable_and_unique_event(self):
        code = self.confirmed(50000)
        path = f"/api/trip/{code}/correction"
        item = {"label": "Экскурсия", "amount": 3000, "event": "excursion-1"}
        self.assertEqual(self.guest.post(path, json=item).status_code, 403)
        with ThreadPoolExecutor(2) as pool:
            got = list(
                pool.map(lambda _: self.manager.post(path, json=item).json(), range(2))
            )
        self.assertEqual(got[0], got[1])
        self.assertEqual(got[0]["total"], 47000)
        self.assertEqual(got[0]["amount"], -3000)
        self.assertEqual(
            self.manager.post(path, json=dict(item, amount=3500)).status_code, 409
        )
        self.assertEqual(
            self.manager.post(
                path, json=dict(item, amount=47000, event="too-large")
            ).status_code,
            409,
        )
        row = self.state()["orders"][0]
        self.assertEqual(
            (row["total"], row["net"], len(row["documents"])), (50000, 47000, 1)
        )
        mine = self.guest.get("/api/mine").json()[0]
        self.assertEqual((mine["total"], mine["net"]), (50000, 47000))
        payment = f"/api/orders/{code}/payment"
        with (
            patch.object(server.ext, "pay_ready", return_value=True),
            patch.object(server.finance, "reconcile") as reconcile,
        ):
            self.assertEqual(self.guest.post(payment, json={}).status_code, 409)
            self.assertEqual(
                self.guest.post(payment + "/check", json={}).json()["status"],
                "inactive",
            )
            reconcile.assert_not_called()
        with storage.db() as c:
            self.assertIsNone(
                c.execute(
                    "SELECT pay_key FROM orders WHERE code=?", (code,)
                ).fetchone()[0]
            )

    def test_bulk_backlog_independent_slot_and_agency_boundary(self):
        code = self.confirmed()
        second = self.new_client()
        storage.staff("agency@example.org", self.password)
        second.post(
            "/api/auth", json={"email": "agency@example.org", "password": self.password}
        ).raise_for_status()
        with storage.db(True) as c:
            fields = [
                r[1] for r in c.execute("PRAGMA table_info(tours)") if r[1] != "id"
            ]
            cols = ",".join(fields)
            for _ in range(100):
                c.execute(
                    f"INSERT INTO tours({cols}) SELECT {cols} FROM tours WHERE id=?",
                    (self.t["id"],),
                )
            ids = [r[0] for r in c.execute("SELECT id FROM tours LIMIT 100")]
        one = second.post("/api/trip/batch", json={"tours": [ids[0]]}).json()["batch"]
        self.assertTrue(service.process_batch())
        original = self.state(second)["batches"]
        self.assertTrue(original[0]["drafts"])
        first = self.manager.post("/api/trip/batch", json={"tours": ids}).json()
        self.assertEqual(first["queued"], 100)
        self.assertEqual(
            self.manager.post(f"/api/trip/batch/{one}/cancel", json={}).status_code, 404
        )
        running, unblock = threading.Event(), threading.Event()

        def slow(t):
            running.set()
            self.assertTrue(unblock.wait(6))
            return "Late response"

        with patch.object(service, "draft_text", slow), ThreadPoolExecutor(1) as pool:
            result = pool.submit(service.process_batch)
            try:
                self.assertTrue(running.wait(3))
                request = f"/api/trip/{code}/urgent"
                self.assertIn(
                    "45000",
                    self.guest.post(request, json={"topic": "price"}).json()["answer"],
                )
                self.assertEqual(
                    self.other.post(request, json={"topic": "price"}).status_code, 404
                )
                self.manager.post(
                    f"/api/trip/batch/{first['batch']}/cancel", json={}
                ).raise_for_status()
            finally:
                unblock.set()
            self.assertTrue(result.result())
        self.assertFalse(self.state(self.manager)["batches"][0]["drafts"])
        self.assertEqual(self.state(second)["batches"], original)

    def test_photo_expiry_excludes_public_views_and_keeps_archive(self):
        image = self.t["image"]
        path = f"/static/img/{image}.webp"
        due = service.now() + 600
        d = {
            "photo": image,
            "channel": "public",
            "holder": "Правообладатель",
            "expires": due,
        }
        self.assertEqual(self.guest.post("/api/trip/license", json=d).status_code, 403)
        self.manager.post("/api/trip/license", json=d).raise_for_status()
        self.assertEqual(self.guest.get(path).headers["content-type"], "image/webp")
        with patch.object(service, "now", return_value=due):
            self.assertEqual(
                self.guest.get("/api/home").json()["tours"][0]["image"],
                service.PLACEHOLDER,
            )
            self.assertNotIn(path, self.guest.get("/tour/" + str(self.t["id"])).text)
            self.assertIn("image/svg", self.guest.get(path).headers["content-type"])
            self.assertEqual(
                self.manager.get(path).headers["content-type"], "image/webp"
            )
            self.assertEqual(
                self.state(self.manager)["archive"][0]["holder"], d["holder"]
            )
        self.manager.post(
            "/api/trip/license", json=dict(d, channel="internal")
        ).raise_for_status()
        self.assertIn("image/svg", self.guest.get(path).headers["content-type"])
        self.assertEqual(len(self.state(self.manager)["archive"]), 2)

    def test_live_upload_needs_public_rights_even_when_link_is_known(self):
        headers = {"Content-Type": "application/octet-stream"}
        upload = self.manager.post(
            "/api/admin/photo",
            content=(storage.BASE / "public/img/rome.webp").read_bytes(),
            headers=headers,
        )
        photo = upload.json()["image"]
        path = "/media/" + photo
        with patch.object(storage, "DEMO", False):
            self.assertIn("image/svg", self.guest.get(path).headers["content-type"])
            self.assertIn("image/webp", self.manager.get(path).headers["content-type"])
            self.manager.post(
                "/api/trip/license",
                json={
                    "photo": photo,
                    "holder": "Отель",
                    "channel": "public",
                    "expires": service.now() + 120,
                },
            ).raise_for_status()
            self.assertEqual(self.guest.get(path).headers["content-type"], "image/webp")

    def test_batch_rejects_late_result_after_tour_edit(self):
        self.manager.post(
            "/api/trip/batch", json={"tours": [self.t["id"]]}
        ).raise_for_status()

        def stale(t):
            with storage.db(True) as c:
                c.execute("UPDATE tours SET version=version+1 WHERE id=?", (t["id"],))
            return "Устаревший текст"

        with patch.object(service, "draft_text", stale):
            self.assertTrue(service.process_batch())
        self.assertIn(
            "изменилась", self.state(self.manager)["batches"][0]["drafts"][0]["content"]
        )

    def test_meeting_for_participants_only_replacement_revokes_roster(self):
        code = self.confirmed()
        tour, start = self.t["id"], self.t["dates"][0]
        new = self.add_user(self.new_client(), "guide@example.org")
        url = f"/api/trip/{code}/meeting"
        roster = f"/api/trip/group/{tour}/{start}"
        card = {
            "email": "other@example.org",
            "representative": "Ольга",
            "moment": start + "T10:00+05:00",
            "place": "У входа",
            "backup": "Стойка 12",
        }
        self.assertEqual(self.guest.post(url, json=card).status_code, 403)
        self.manager.post(url, json=card).raise_for_status()
        self.assertIn("Ольга", self.state()["orders"][0]["meeting"]["representative"])
        self.assertNotIn("Ольга", str(self.state(new)))
        self.assertEqual(self.other.get(roster).json()[0]["people"], 1)
        self.assertNotIn("Анна", self.other.get(roster).text)
        self.assertEqual(self.guest.get(roster).status_code, 404)
        self.manager.post(
            url, json=dict(card, email="guide@example.org", representative="Егор")
        ).raise_for_status()
        self.assertEqual(self.other.get(roster).status_code, 404)
        self.assertNotIn("Егор", str(self.state(self.other)))
        self.assertEqual(self.state()["orders"][0]["meeting"]["representative"], "Егор")
        self.assertEqual(new.get(roster).status_code, 200)
        self.assertNotIn("Ольга", str(self.state()))

    def test_cancellation_revokes_contacts_and_no_stale_meeting_on_new_order(self):
        code = self.confirmed()
        tour, start = self.t["id"], self.t["dates"][0]
        roster = f"/api/trip/group/{tour}/{start}"
        card = {
            "email": "other@example.org",
            "representative": "Леонид",
            "moment": start + "T10:00+05:00",
            "place": "Лобби",
            "backup": "Стойка 10",
        }
        self.manager.post(f"/api/trip/{code}/meeting", json=card).raise_for_status()
        another = self.add_user(self.new_client(), "next@example.org")
        second = self.book(another, people=1)
        self.change(second, "confirmed").raise_for_status()
        self.assertEqual(len(self.other.get(roster).json()), 2)
        self.change(code, "cancelled", version=2).raise_for_status()
        self.assertNotIn("Леонид", str(self.state()))
        self.assertEqual(
            self.guest.post(
                f"/api/trip/{code}/urgent", json={"topic": "meeting"}
            ).status_code,
            409,
        )
        self.assertIn("Леонид", str(self.state(another)))
        self.assertEqual(len(self.other.get(roster).json()), 1)
        self.change(second, "cancelled", version=2).raise_for_status()
        self.assertEqual(self.other.get(roster).status_code, 404)
        third = self.book(people=1)
        self.change(third, "confirmed").raise_for_status()
        self.assertIsNone(self.state()["orders"][0]["meeting"])
        self.assertEqual(self.other.get(roster).status_code, 404)


if __name__ == "__main__":
    unittest.main()
