"""Local supplier lifecycle. No external network, personal data or real payments."""

import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from unittest.mock import patch

import api

import storage
import supplier_safety as safe

BASE = "/api/admin/suppliers/"


class SupplierSafety(unittest.TestCase):
    setUp = api.TestTravel.setUp
    login = api.TestTravel.login
    payload = api.TestTravel.payload
    book = api.TestTravel.book
    change = api.TestTravel.change

    def post(self, path, payload=None, who=None, status=200):
        r = (who or self.manager).post(BASE + path, json=payload or {})
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def test_outcomes(self):
        self.partner()
        event={"supplier":"Лагуна","service":"AA-003","departure":date.today().isoformat(),"kind":"supplier","minutes":60}
        self.post("outcome",event,who=self.guest,status=403)
        for _ in range(5):
            status=self.post("outcome",event)
            self.assertEqual(status["missed"],1)
            self.assertIsNone(status["rating"])
        for i in range(9):
            status=self.post("outcome",event|{"service":str(i),"minutes":2,"kind":"customer" if not i else "complete"})
        self.assertEqual((status["delivered"],status["missed"],status["p90"]),(8,1,2))
        self.assertEqual(status["rating"],88.9)

    def test_quality_tasks_and_transfer(self):
        today=date.today()
        self.partner("Исток")
        event={"supplier":"Исток","service":"Отель","departure":(today-timedelta(days=1)).isoformat(),"minutes":2,"kind":"complete"}
        self.post("outcome",event)
        self.partner()
        self.post("outcome",{**event,"supplier":"Лагуна","departure":today.isoformat(),"kind":"supplier"})
        def act(action,**kw):
            return self.post("follow-up",{"supplier":"Лагуна","action":action,**kw})
        x=act("transfer",title="Исток",day=today.isoformat())
        self.assertEqual(x["missed"],1)
        self.assertEqual(x["delivered"],0)
        self.assertEqual(x["comparison"]["details"][0]["before"],100)
        self.assertEqual(x["comparison"]["details"][0]["after"],0)
        self.assertIsNone(x["contact_at"])
        self.assertTrue(act("ping")["contact_at"])
        for n in range(3):
            todo=act("task",title=str(n),day=today.isoformat())
        for t in todo["tasks"][:2]:
            done=act("done",amount=t["id"])
        self.assertEqual(done["open"],1)
        act("trial",amount=1)
        self.book(self.guest)
        with storage.db() as c:
            with self.assertRaises(safe.HTTPException):
                safe.check_trial(c,"Лагуна")
        act("trial",amount=0)
        with storage.db() as c:
            safe.check_trial(c,"Лагуна")

    def reviewer(self):
        password = secrets.token_hex(14)
        storage.staff("approver@example.org", password)
        self.assertEqual(
            self.other.post(
                "/api/auth",
                json={"email": "approver@example.org", "password": password},
            ).status_code,
            200,
        )

    def partner(self, name="Лагуна", *, check=True, revision=0):
        with storage.db(True) as c:
            c.execute("UPDATE tours SET supplier=? WHERE id=?", (name, self.t["id"]))
        payload = {
            "supplier": name,
            "revision": revision,
            "booking": "v1",
            "cancellation": "v2",
            "refund": "v3",
            "contact": "Диспетчер",
            "ceiling": 70000,
        }
        self.post("passport", payload, who=self.guest, status=403)
        version = self.post("passport", payload)["revision"]
        if check:
            self.post("check", {"supplier": name, "revision": version})
        return payload

    def approved(self, rev=0, recipient="Отель А"):
        d = {
            "supplier": "Лагуна",
            "revision": rev,
            "agreement": "Договор 15",
            "recipient": recipient,
        }
        revision = self.post("contracts", d)["revision"]
        check = {"supplier": "Лагуна", "revision": revision}
        self.post("approve", check, status=403)
        self.post("approve", check, who=self.other)

    def booked(self, **kwargs):
        code = self.book(**kwargs)
        r = self.manager.post(
            "/api/orders/" + code + "/change",
            json={"state": "confirmed", "reference": "EXT-" + code, "version": 1},
        )
        self.assertEqual(r.status_code, 200, r.text)
        return code

    def test_extra_requires_in_app_proposal_exact_amount_and_owner(self):
        code = self.booked()
        url = "/api/suppliers/" + code + "/confirm"
        self.assertEqual(self.guest.get(url).status_code, 405)
        fake = {"amount": 1500, "id": "b" * 32}
        self.assertEqual(self.guest.post(url, json=fake).status_code, 404)
        charge = {"amount": 1500, "reason": "Улучшение номера", "minutes": 10}
        self.post(code + "/extras", charge, self.other, 403)
        x = self.post(code + "/extras", charge)
        body = {"amount": 1500, "id": x["id"]}
        self.assertNotIn(x["id"], self.other.get("/api/suppliers").text)
        self.assertEqual(self.other.post(url, json=body).status_code, 403)
        self.assertEqual(
            self.guest.post(url, json=body | {"amount": 1499}).status_code, 409
        )
        first = self.guest.post(url, json=body)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json(), self.guest.post(url, json=body).json())
        expired = self.post(code + "/extras", charge)
        with patch.object(safe, "now", return_value=expired["until"]):
            self.assertNotIn(expired["id"], self.guest.get("/api/suppliers").text)
            self.assertEqual(
                self.guest.post(url, json=body | {"id": expired["id"]}).status_code, 409
            )
        with storage.db() as c:
            self.assertEqual(
                c.execute("SELECT count(invoice) FROM supplier_extras").fetchone()[0], 1
            )
            self.assertIsNone(c.execute("SELECT pay_key FROM orders").fetchone()[0])

    def test_cancel_reverses_only_paid_extras_once_and_preserves_receipts(self):
        code = self.booked()
        path = f"/api/suppliers/{code}/confirm"
        invoices = {}
        for amount in (1500, 3000, 4500):
            proposal = self.post(
                code + "/extras",
                {"amount": amount, "reason": "Трансфер", "minutes": 10},
            )
            body = {"amount": amount, "id": proposal["id"]}
            if amount != 4500:
                result = self.guest.post(path, json=body)
                self.assertEqual(result.status_code, 200)
                invoices[result.json()["invoice"]] = body

        # Invalid reserve fails after transition validation. No reversal may survive.
        failed = self.manager.post(
            f"/api/orders/{code}/change",
            json={"state": "cancelled", "version": 2, "reserve": True},
        )
        self.assertEqual(failed.status_code, 400)
        with storage.db() as c:
            self.assertFalse(
                c.execute("SELECT 1 FROM supplier_extra_reversals").fetchone()
            )
        self.assertEqual(self.change(code, "cancelled", 2).status_code, 200)
        self.assertEqual(self.change(code, "cancelled", 3).status_code, 200)
        for client in (self.guest, self.manager):
            orders = client.get("/api/suppliers").json()["orders"]
            extras = next(o for o in orders if o["code"] == code)["extras"]
            self.assertEqual({x["invoice"] for x in extras}, set(invoices))
            for x in extras:
                self.assertEqual(x["status"], "reversed")
                self.assertGreaterEqual(x["reversed_at"], x["paid_at"])
        for original in [*invoices.values(), body]:
            self.assertEqual(self.guest.post(path, json=original).status_code, 409)
        with storage.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM supplier_extra_reversals").fetchone()[
                    0
                ],
                2,
            )

    def test_payee_requires_two_distinct_employees_and_snapshot_survives_new_contract(
        self,
    ):
        self.partner()
        self.reviewer()
        code = self.booked()
        url = f"/api/orders/{code}/payment"
        with (
            patch.object(api.server.ext, "pay_ready", return_value=True),
            patch.object(
                api.server.ext,
                "payment",
                return_value=("pay1", None, "succeeded", True),
            ) as payment,
        ):
            self.assertEqual(self.guest.post(url, json={}).status_code, 409)
            payment.assert_not_called()
            self.approved()
            self.assertTrue(self.guest.post(url, json={}).json()["paid"])
            self.approved(1, "Отель Б")
            self.assertTrue(self.guest.post(url + "/check", json={}).json()["paid"])
            payment.assert_called_once()
        result = self.manager.get("/api/suppliers").json()
        self.assertEqual(result["orders"][0]["recipient"], "Отель А")
        self.assertEqual(result["partners"][0]["contract"]["recipient"], "Отель Б")
        self.assertNotIn("Отель А", self.guest.get("/api/suppliers").text)
        self.post(
            "contracts",
            {
                "supplier": "Лагуна",
                "revision": 1,
                "agreement": "Договор 14",
                "recipient": "Отель В",
            },
            status=409,
        )

    def test_cancelled_payment_cannot_reuse_old_payee_or_redirect_open_advance(self):
        self.partner()
        self.reviewer()
        self.approved()
        code = self.booked()
        path = f"/api/orders/{code}/payment"
        with (
            patch.object(api.server.ext, "pay_ready", return_value=True),
            patch.object(
                api.server.ext,
                "payment",
                side_effect=[
                    ("canceled-id", None, "canceled", False),
                    ("new-id", None, "succeeded", True),
                ],
            ) as payment,
        ):
            self.assertEqual(
                self.guest.post(path, json={}).json()["status"], "canceled"
            )
            with storage.db() as c:
                self.assertIsNone(c.execute("SELECT * FROM supplier_payees").fetchone())
            self.post(code + "/advance", {"amount": 2500, "revision": 1})
            self.approved(1, "Отель Б")
            self.assertEqual(self.guest.post(path, json={}).status_code, 409)
            self.assertEqual(payment.call_count, 1)
            self.post(code + "/return")
            self.assertTrue(self.guest.post(path, json={}).json()["paid"])
            row = self.manager.get("/api/suppliers").json()["orders"][0]
            self.assertEqual(row["recipient"], "Отель Б")

    def test_payment_return_does_not_initiate_and_voucher_issued_once(self):
        code = self.booked()
        url = f"/api/orders/{code}"
        with (
            patch.object(api.server.ext, "pay_ready", return_value=True),
            patch.object(
                api.server.ext,
                "payment",
                side_effect=[
                    ("pay2", "https://example.invalid", "pending", False),
                    ("pay2", None, "succeeded", True),
                ],
            ) as payment,
        ):
            self.assertEqual(
                self.guest.post(url + "/payment/check", json={}).json()["status"],
                "inactive",
            )
            payment.assert_not_called()
            self.assertEqual(
                self.guest.post(url + "/payment", json={}).json()["status"], "pending"
            )
            for _ in range(2):
                self.assertTrue(
                    self.guest.post(url + "/payment/check", json={}).json()["paid"]
                )
                self.assertEqual(self.guest.get(url + "/file/voucher").status_code, 200)
            self.assertEqual(payment.call_count, 2)
            self.assertEqual(
                self.other.post(url + "/payment/check", json={}).status_code, 403
            )
            self.assertEqual(self.other.get(url + "/file/voucher").status_code, 403)
        with storage.db() as c:
            for table in ("orders", "supplier_vouchers"):
                self.assertEqual(
                    c.execute("SELECT count(*) FROM " + table).fetchone()[0], 1
                )

    def test_lost_response_is_not_resubmitted_on_restart(self):
        self.partner()
        code = self.book()
        url = code + "/dispatch"
        initial = self.post(url, {"mode": "before"})
        self.assertEqual(initial["status"], "ready")
        with storage.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM supplier_demo_bookings").fetchone()[0],
                0,
            )
        lost = self.post(url, {"mode": "lost"})
        self.assertEqual(lost["request_id"], initial["request_id"])
        self.assertEqual(lost["status"], "unknown")
        self.assertEqual(self.change(code, "cancelled").status_code, 409)
        storage.setup()
        with patch.object(
            safe, "send_demo", side_effect=AssertionError("duplicate booking")
        ):
            reply = self.post(url, {"mode": "check"})
            self.assertEqual(reply, self.post(url, {"mode": "send"}))
        self.assertTrue(reply["reference"])
        self.assertEqual(reply["request_id"], initial["request_id"])
        with storage.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM supplier_demo_bookings").fetchone()[0],
                1,
            )
            self.assertEqual(
                tuple(
                    c.execute("SELECT reference,paid,pay_key FROM orders").fetchone()
                ),
                (reply["reference"], 0, None),
            )
        self.assertEqual(self.change(code, "confirmed", 2).status_code, 200)

    def test_proof_requires_completed_trip_and_contains_no_passenger_fields(self):
        code = self.booked(
            name="Секретный пассажир",
            phone="+7 000 123 1234",
            ages=[12],
            message="Private",
        )
        path = BASE + code + "/proof"
        self.assertEqual(self.guest.get(path).status_code, 403)
        self.assertEqual(self.manager.get(path).status_code, 409)
        self.assertEqual(
            self.guest.get(f"/api/orders/{code}/file/voucher").status_code, 200
        )
        self.assertEqual(self.change(code, "completed", 2).status_code, 200)
        self.assertEqual(self.manager.get(path).status_code, 409)
        with storage.db(True) as c:
            c.execute(
                "UPDATE orders SET start=? WHERE code=?",
                ((date.today() - timedelta(days=100)).isoformat(), code),
            )
        proof = self.manager.get(path)
        self.assertEqual(proof.status_code, 200, proof.text)
        for field in ("includes", "program", "issued", "response", "total", "agreed"):
            self.assertTrue(proof.json()[field])
        for secret in ("Секретный пассажир", "+7 000 123 1234", "Private", '"ages"'):
            self.assertNotIn(secret, proof.text)
        second = self.booked()
        self.assertEqual(self.change(second, "cancelled", 2).status_code, 200)
        self.assertEqual(self.manager.get(BASE + second + "/proof").status_code, 409)

    def test_emergency_drill_runs_without_changing_reservations_or_deliveries(self):
        code = self.booked()

        def snapshot():
            with storage.db() as c:
                return [
                    list(map(tuple, c.execute("SELECT * FROM " + table)))
                    for table in ("orders", "deliveries", "history", "tours")
                ]

        before = snapshot()
        drill = {
            "tour_id": self.t["id"],
            "start": self.t["dates"][0],
            "alternative": "Учебный отель Б",
            "places": 1,
        }
        self.post("drill", drill, self.guest, 403)
        self.post("drill", drill | {"alternative": self.t["title"]}, status=409)
        result = self.post("drill", drill)
        self.assertFalse(result["ready"])
        self.assertEqual(result["missing"], 1)
        self.assertEqual(
            date.fromisoformat(result["closed"]),
            date.fromisoformat(drill["start"]) - timedelta(days=1),
        )
        self.assertTrue(self.post("drill", drill | {"places": 2})["ready"])
        self.assertEqual(before, snapshot())
        self.assertIn(code, self.guest.get("/api/mine").text)

    def test_adjustment_and_advance_cannot_overcommit_in_either_order(self):
        self.partner()
        self.reviewer()
        self.approved()
        code = self.booked()
        original = self.guest.get("/api/mine").json()[0]["total"]
        path = f"/api/trip/{code}/correction"
        adjust = {
            "event": "activity-1",
            "label": "Экскурсия",
            "amount": original - 30000,
        }
        self.assertEqual(self.manager.post(path, json=adjust).status_code, 200)
        self.post(code + "/advance", {"amount": 40000, "revision": 1}, status=409)
        self.post(code + "/advance", {"amount": 30000, "revision": 1})
        next_change = dict(adjust, event="activity-2", amount=1000)
        self.assertEqual(self.manager.post(path, json=next_change).status_code, 409)
        self.post(code + "/return")
        self.assertEqual(
            self.manager.post(path, json=next_change).json()["total"], 29000
        )

    def test_concurrent_advance_limit_across_hotels_and_idempotent_full_return(self):
        self.partner()
        self.reviewer()
        self.approved()
        first = self.booked()
        second_tour = next(
            t
            for t in self.guest.get("/api/home").json()["tours"]
            if t["id"] != self.t["id"] and t["price"] >= 20000
        )
        with storage.db(True) as c:
            c.execute(
                "UPDATE tours SET supplier='ЛАГУНА' WHERE id=?", (second_tour["id"],)
            )
        self.t = second_tour
        second = self.booked()
        payload = {"amount": 40000, "revision": 1}

        def send(code):
            who = self.manager if code == first else self.other
            return who.post(BASE + code + "/advance", json=payload).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = list(pool.map(send, [first, second]))
        self.assertEqual(sorted(codes), [200, 409])
        winner, loser = (first, second) if codes[0] == 200 else (second, first)
        self.assertEqual(self.post(winner + "/return")["reserved"], 0)
        self.assertEqual(send(loser), 200)
        self.assertEqual(self.post(winner + "/return")["reserved"], 40000)

    def test_onboarding_blocks_only_unverified_partner_and_failed_cancellation(self):
        payload = self.partner(check=False)
        t = next(
            x
            for x in self.guest.get("/api/home").json()["tours"]
            if x["id"] == self.t["id"]
        )
        self.assertTrue(t["search_only"])
        self.assertEqual(
            self.guest.post("/api/orders", json=self.payload()).status_code, 409
        )
        row = next(
            x
            for x in self.guest.get("/api/home").json()["tours"]
            if x["id"] != self.t["id"]
        )
        self.book(tour_id=row["id"], start=row["dates"][0], version=row["version"])
        check = {"supplier": "Лагуна", "revision": 1}
        with patch.object(safe, "cancel_demo", return_value=0):
            self.post("check", check, status=409)
        self.assertEqual(
            self.guest.post("/api/orders", json=self.payload()).status_code, 409
        )
        self.post("check", check)
        self.book()
        self.post("passport", payload | {"revision": 1, "refund": "v4"})
        self.assertEqual(
            self.guest.post("/api/orders", json=self.payload()).status_code, 409
        )
        self.post("check", check, status=404)

    def test_demo_actions_unavailable_in_production(self):
        code = self.booked()
        with patch.object(safe, "DEMO", False):
            self.post(
                code + "/extras",
                {"reason": "Услуга", "amount": 500, "minutes": 1},
                status=403,
            )
            self.post(code + "/dispatch", {"mode": "send"}, status=403)
            self.post(code + "/advance", {"revision": 1, "amount": 1}, status=403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
