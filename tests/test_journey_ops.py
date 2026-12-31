"""Isolated shift, customer and ledger tests. No external providers."""

import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

import api
from fastapi.testclient import TestClient

import journey_ops as ops
import server
import storage


class Journeys(unittest.TestCase):
    login = api.TestTravel.login
    payload = api.TestTravel.payload
    book = api.TestTravel.book
    change = api.TestTravel.change

    def setUp(self):
        api.TestTravel.setUp(self)
        for actor, mail in [(self.guest, "tourist"), (self.other, "another")]:
            actor.post(
                "/api/auth",
                json={
                    "register": True,
                    "email": mail + "@example.org",
                    "password": secrets.token_hex(12),
                },
            ).raise_for_status()
        self.start = date.fromisoformat(self.t["dates"][0])
        self.departure = (
            int(datetime.combine(self.start, datetime.min.time(), UTC).timestamp())
            + 3600
        )
        self.code = self.book()
        self.change(self.code, "confirmed").raise_for_status()
        self.path = "/api/journey/"

    def open(self, actor=None, code=None):
        return (
            (actor or self.manager)
            .get(self.path + (code or self.code))
            .raise_for_status()
            .json()
        )

    def send(self, kind, *, actor=None, code=None, status=200, rev=None, **kw):
        code = code or self.code
        if rev is None:
            rev = self.open(code=code)["rev"]
        r = (actor or self.manager).post(
            self.path + code, json={"rev": rev, "data": {"kind": kind, **kw}}
        )
        self.assertEqual(r.status_code, status, r.text[:250])
        return r.json()

    def dashboard(self, actor=None):
        return (actor or self.manager).get("/api/journey").raise_for_status().json()

    def test_access_parallel_calls_handover_and_promises(self):
        self.assertEqual(self.other.get(self.path + self.code).status_code, 404)
        self.send("call", actor=self.guest, status=403)
        self.assertNotIn("metrics", self.dashboard(self.guest))
        storage.staff("second@example.org", self.password)
        colleague = TestClient(server.app, headers={"X-Mango": "1"})
        colleague.post(
            "/api/auth", json={"email": "second@example.org", "password": self.password}
        ).raise_for_status()
        with ThreadPoolExecutor(2) as pool:

            def attempt(actor):
                return actor.post(
                    self.path + self.code, json={"rev": 0, "data": {"kind": "call"}}
                ).status_code

            self.assertEqual(
                sorted(pool.map(attempt, [self.manager, colleague])), [200, 409]
            )
        self.send("call", status=409)
        with patch.object(ops, "now", return_value=ops.now() + 301):
            self.send("call")
            self.send("hangup", actor=colleague, status=409)
            self.send("hangup")
        self.send("cover", substitute="second@example.org")
        self.send("accept_cover", status=403)
        self.assertEqual(
            self.send("accept_cover", actor=colleague)["manager"], "second@example.org"
        )
        for kind in ["promise", "partner"]:
            target = self.send(
                kind, task="Уточнить заезд", due=ops.now() - 1, contact="agent"
            )["rev"]
            self.assertEqual(len(self.dashboard()["queue"]), 1)
            self.send("done", target=target)
            self.assertFalse(self.dashboard()["queue"])
        self.assertNotIn("agent", str(self.open(self.guest)))

    def test_hotel_early_bus_and_excluded_rebookings(self):
        self.send(
            "hotel",
            hotel="Берег",
            zone="Europe/Moscow",
            opens=8,
            closes=15,
            call=self.departure,
            status=409,
        )
        self.send(
            "hotel",
            hotel="Берег",
            zone="Europe/Moscow",
            opens=4,
            closes=15,
            call=self.departure,
        )
        self.send("hotel_ok")
        self.assertEqual(len(self.dashboard()["metrics"]["hotels"]), 1)
        values = {
            "flight": "SU99",
            "departure": self.departure,
            "office": "UTC",
            "opens": 7,
            "duty": "Дежурная линия",
            "arranged": False,
            "moved": False,
        }
        self.send("departure", **values)
        with patch.object(ops, "now", return_value=self.departure - 1000):
            self.assertEqual(self.dashboard()["queue"][0]["kind"], "early")
        self.send("departure", **(values | {"moved": True}))
        self.send("dispatch", codes=[self.code], text="Смена", status=409)
        self.send("departure", **values)
        self.send("dispatch", codes=[self.code], text="Смена")
        self.assertIn("Смена", str(self.open(self.guest)))
        values = {
            "number": "A1",
            "capacity": 3,
            "guides": 1,
            "child_need": 1,
            "child_capacity": 1,
            "bags": 2,
            "bag_capacity": 2,
        }
        for field in ["capacity", "child_capacity", "bag_capacity"]:
            self.send("bus", status=409, **(values | {field: 0}))
        self.send("bus", **values)
        for _ in range(2):
            self.assertEqual(
                self.send("board", rev=0, seats=[2, 1, 1])["boarded"], [1, 2]
            )
        self.send("board", seats=[3], status=409)
        self.send("adjust", reason="other", proposed=900, note="", status=409)
        self.send("adjust", reason="other", proposed=900, note="Иное условие")

    def test_payment_distribution_gift_and_early_payment(self):
        codes = [self.code, self.book(), self.book()]
        for code in codes[1:]:
            self.change(code, "confirmed").raise_for_status()
        self.send("topup", amount=500)
        batch = {
            "total": 4000,
            "ref": "contract-3",
            "items": [{"code": v, "amount": 1000} for v in codes],
        }
        self.send("allocate", status=409, **(batch | {"total": 2999}))
        self.assertEqual(self.open()["fin"]["applied"], 0)
        record = self.send("allocate", **batch)
        self.assertEqual(record["events"][-1]["left"], 1000)
        self.assertFalse(record["events"][0]["valid"])
        self.send("allocate", **batch, status=409)
        self.assertEqual(self.open(code=codes[-1])["fin"]["applied"], 1000)
        self.send("payment", ref="p1", amount=50)
        self.send("payment", ref="p1", amount=50, status=409)
        n = self.send("certificate", ref="g1", balance=700, amount=600)
        self.assertEqual(n["events"][-1]["remaining"], 100)
        self.assertEqual(n["fin"]["applied"], 1650)
        self.assertEqual(
            sum(v["due"] for v in n["schedule"]["dates"]), n["fin"]["balance"] * 100
        )
        self.send("certificate", ref="g2", balance=100, amount=101, status=409)
        self.send("exchange", source="Договор", stage="contract", per_unit=10200)
        self.send("exchange", source="Выписка", stage="settlement", per_unit=10221)
        transfer = self.send("transfer", price=300, settled=False)
        self.assertEqual(transfer["state"], "confirmed")
        self.assertFalse(transfer["paid"])
        plan = ops.schedule(
            {"people": 3, "created": 0, "start": "2028-01-01"},
            {"net": 10000, "applied": 0},
        )
        self.assertEqual(plan["shares"], [333334, 333333, 333333])

    def test_document_revisions_and_claims(self):
        self.send(
            "documents",
            seat=3,
            due=str(self.start),
            ticket=True,
            insurance=False,
            permit=False,
            status=409,
        )
        self.send(
            "documents",
            seat=2,
            due=str(self.start),
            ticket=True,
            insurance=False,
            permit=True,
            until=str(self.start - timedelta(days=2)),
        )
        voucher = {
            "hotel": "Пример",
            "address": "Берег 1",
            "contact": "Линия 1",
            "meeting": "08:00",
            "end": str(self.start + timedelta(days=8)),
            "policy_end": str(self.start + timedelta(days=5)),
        }
        old = self.send("voucher", **voucher)["rev"]
        self.send("accept", actor=self.other, target=old, status=404)
        self.send("accept", actor=self.guest, target=old)
        v = self.send("voucher", **(voucher | {"contact": "Линия 2"}))
        self.assertEqual(v["events"][-1]["missing_days"], 3)
        self.send("accept", actor=self.guest, target=old, status=409)
        self.send("courier", tracking="X1", contents=["tickets", "policy"])
        self.assertNotIn("X1", str(self.open(self.guest)))
        self.send(
            "luggage",
            actor=self.guest,
            search="PIR1",
            receipt="BAG2",
            evidence=["abc"],
            expenses=30,
        )
        self.send(
            "complaint", actor=self.guest, issue="room", hotel="Берег", text="Нет воды"
        )
        self.assertNotIn("PIR1", str(self.dashboard(self.other)))

    def test_cancellation_recalculates_and_stale_is_rejected(self):
        code = self.book()
        terms = {
            "free_until": ops.now() - 1,
            "zone": "Europe/Moscow",
            "fee": 100,
            "alternative": 800,
            "single": 300,
            "outward": "AB",
            "connection": "BC",
            "inbound": "CA",
        }
        original = self.send("terms", code=code, **terms)["quote"]
        self.send("terms", code=code, **(terms | {"fee": 120}))
        target = self.send(
            "dispute", actor=self.guest, code=code, fee=120, reason="Проверьте сумму"
        )["rev"]
        self.send("reply", code=code, target=target, reason="Пересмотр", adjusted=90)

        def cancel(q):
            return self.guest.post(
                f"/api/orders/{code}/change",
                json={"state": "cancelled", "version": 1, "cancellation": q},
            ).status_code

        self.assertEqual(cancel(None), 409)
        self.assertEqual(cancel(original), 409)
        fresh = self.guest.get(self.path + code + "/cancellation").json()["estimate"]
        self.assertEqual(cancel(fresh | {"fee": 0}), 409)
        self.assertEqual(cancel(fresh), 200)
        self.manager.post(
            "/api/trip/" + self.code + "/correction",
            json={"event": "excursion-1", "label": "Экскурсия", "amount": 500},
        ).raise_for_status()
        current = self.send("terms", **terms)
        self.assertEqual(current["quote"]["net"], current["total"] - 500)

    def test_share_scopes(self):
        path = self.path + self.code + "/grant"
        code = lambda scope: (
            self.manager.post(path, json=dict(scope=scope, seat=2))
            .raise_for_status()
            .json()["token"]
        )
        use = lambda token: self.other.post("/api/journey-share", json={"token": token})
        board = code("boarding")
        self.assertEqual(
            self.other.post(path, json=dict(scope="agent")).status_code, 403
        )
        grant = use(board).raise_for_status().json()[0]
        self.assertEqual(use(board).status_code, 403)
        self.assertNotIn("total", grant)
        self.assertEqual(self.other.get(self.path + self.code).status_code, 404)
        send = lambda i, seat: self.other.post(
            "/api/journey-share/" + str(i), json={"seats": [seat]}
        )
        self.assertEqual(send(grant["id"], 3).status_code, 403)
        for _ in range(2):
            send(grant["id"], 1).raise_for_status()
        self.assertEqual(self.open()["boarded"], [1])
        self.manager.post(
            path, json=dict(scope="boarding", revoke=True)
        ).raise_for_status()
        self.assertEqual(send(grant["id"], 1).status_code, 403)
        for i in [1, 2]:
            self.send(
                "documents",
                seat=i,
                due=str(self.start),
                ticket=i == 2,
                insurance=False,
                permit=True,
            )
        grant = use(code("passenger")).raise_for_status().json()[0]
        self.assertTrue(grant["packet"]["ticket"])
        self.assertNotIn("boarded", grant)
        self.assertEqual(send(grant["id"], 2).status_code, 403)
        with storage.db(True) as c:
            c.execute("UPDATE orders SET supplier='Example' WHERE code=?", (self.code,))
        self.send("economy", reward=1000, advance=200, relocation=250)
        self.change(self.code, "completed", 2).raise_for_status()
        grant = use(code("agent")).raise_for_status().json()[0]
        self.assertEqual(grant["balance"][:3], [1000, 200, 250])
        self.assertNotIn("code", grant)

    def test_private_scans(self):
        import io
        from PIL import Image

        out = io.BytesIO()
        Image.new("RGB", (120, 64), "green").save(out, "PNG")
        doc = self.send(
            "documents",
            seat=2,
            due=str(self.start),
            ticket=True,
            insurance=False,
            permit=True,
            until=str(self.start - timedelta(days=2)),
        )["rev"]
        claim = self.send(
            "luggage",
            actor=self.guest,
            search="PIR1",
            receipt="BAG2",
            evidence=["abc"],
            expenses=30,
        )["rev"]
        for eid in [doc, claim]:
            post = lambda user, body: user.post(
                self.path + self.code + "/scan/" + str(eid),
                files={"file": ("proof.png", body, "image/png")},
            )
            self.assertEqual(post(self.other, out.getvalue()).status_code, 403)
            self.assertEqual(post(self.guest, b"invalid").status_code, 422)
            photo = post(self.guest, out.getvalue()).raise_for_status().json()["id"]
            url = "/api/journey-scan/" + str(photo)
            self.assertEqual(
                self.manager.get(url).headers["content-type"], "image/jpeg"
            )
            self.assertEqual(self.other.get(url).status_code, 403)
            self.assertEqual(self.open()["photos"][0]["event"], eid)
            self.guest.post(url + "/remove", json={}).raise_for_status()
            self.assertEqual(self.manager.get(url).status_code, 403)

    def test_terms_and_contact(self):
        terms = dict(
            company="Компания",
            contract="AB1",
            first_share=3200,
            transit=10,
            lodging=20,
            free_until=ops.now() - 1,
            zone="UTC",
            fee=100,
            alternative=80,
            single=400,
            outward="AB",
            connection="CD",
            inbound="EF",
        )
        v = self.send("terms", **terms)["rev"]
        self.send("policy_ack", actor=self.guest, target=v)
        self.send("terms", **(terms | dict(first_share=500000000)), status=409)
        next_ver = self.send("terms", **(terms | dict(company="Компания 2")))
        self.assertEqual(next_ver["events"][-1]["changed"], ["company"])
        v = next_ver["rev"]
        self.send("segment", target=v, ref="T0", terms="В силе")
        chosen = self.send("replacement", actor=self.guest, target=v)["rev"]
        self.send("fulfil", ref="ABC", terms="Билет", target=chosen)
        self.send("fulfil", ref="ABC", terms="Билет", target=chosen, status=409)
        x = self.send("dispute", actor=self.guest, fee=100, reason="Почему?")["rev"]
        reply = dict(target=x, adjusted=50, transit=10, lodging=0, reason="Пересчёт")
        self.send("reply", **reply, status=409)
        self.send("reply", **reply, lodgingReason="Нет отеля")
        a = self.send("transfer", price=320, settled=False)
        self.assertEqual(a["state"], "confirmed")
        b = self.send("transfer", price=320, settled=True)
        self.assertEqual(a["events"][-1]["invoice"], b["events"][-1]["invoice"])
        self.send("transfer", price=320, settled=True, status=409)
        self.send("contact", via="чат", delivered=False)
        self.send("contact", via="письмо", delivered=True)
        self.send("contact", via="чат", delivered=False)
        self.change(self.code, "completed", 2).raise_for_status()
        self.assertEqual(self.dashboard()["metrics"]["all_contacts"], {"2": 1})

    def test_vacation(self):
        storage.staff("second@example.org", self.password)
        other = TestClient(server.app, headers={"X-Mango": "1"})
        other.post(
            "/api/auth", json=dict(email="second@example.org", password=self.password)
        ).raise_for_status()
        self.send(
            "departure",
            flight="AA1",
            departure=self.departure,
            office="UTC",
            opens=8,
            duty="Отдел",
            arranged=False,
            moved=False,
        )
        with patch.object(ops, "now", return_value=self.departure - 60):
            self.send("cover", substitute="second@example.org", vacation=True)
            self.assertEqual(self.dashboard(other)["vacation"][0]["flight"], "AA1")
            self.send("accept_cover", actor=other)
            self.assertFalse(self.dashboard(other)["vacation"])

    def test_training_uses_frozen_itinerary(self):
        v = self.open()
        with storage.db(True) as c:
            c.execute(
                "UPDATE tours SET program='Новая программа',place='Изменённый город' WHERE id=?",
                (v["tour_id"],),
            )
        frozen = self.open()["training"]
        self.assertEqual(frozen["days"], self.t["program"].splitlines())
        self.assertEqual(frozen["route"], self.t["country"] + " · " + self.t["place"])
        self.assertEqual(set(frozen), {"route", "days", "people", "start"})
        self.assertNotIn("training", self.open(self.guest))

    def test_overlap(self):
        self.manager.post(
            f"/api/trip/{self.code}/correction",
            json=dict(event="EXAMPLE1", amount=100, label="Экскурсия"),
        ).raise_for_status()
        with storage.db(True) as c:
            c.execute(
                "UPDATE orders SET refunded=150,cost=300,expense=20 WHERE code=?",
                (self.code,),
            )
        self.send(
            "economy", reward=12, advance=9, relocation=5, overlap=101, status=409
        )
        self.send("economy", reward=12, advance=9, relocation=5, overlap=80)
        self.change(self.code, "completed", 2).raise_for_status()
        a = self.dashboard()["metrics"]
        self.assertEqual(a["pending_overlap"], 0)
        self.assertEqual(
            list(a["agents"].values())[0][4],
            self.open()["total"] - 100 - 150 + 80 - 300 - 20 - 5,
        )
        with storage.db(True) as c:
            c.execute("UPDATE orders SET refunded=160 WHERE code=?", (self.code,))
        self.assertEqual(self.dashboard()["metrics"]["pending_overlap"], 1)

    def test_transfer_optional_bank_receipt(self):
        # Only the sandbox API. Simulate a lost response, rejection and a successful retry.
        import httpx
        import json
        import os

        client = httpx.Client
        calls = []
        reply = {}

        def bank(req):
            if req.method == "GET":
                external = req.url.path.split("/")[-1]
                calls.append(external)
                return httpx.Response(200, json=reply[external] | dict(status="paid"))
            body = json.loads(req.content)
            self.assertEqual(body["amount"], 34000)
            self.assertIn("трансфер", body["title"])
            key = body["external"]
            calls.append(key)
            reply.setdefault(
                key,
                dict(
                    mode="demo",
                    id=secrets.token_hex(16),
                    amount=34000,
                    external=key,
                    status="cancelled" if len(calls) <= 2 else "pending",
                ),
            )
            if len(calls) == 1:
                raise httpx.ReadTimeout("unknown")
            return httpx.Response(200, json=reply[key])

        with storage.db(True) as c:
            c.execute("UPDATE orders SET paid=1 WHERE code=?", (self.code,))
            order = dict(
                c.execute("SELECT * FROM orders WHERE code=?", (self.code,)).fetchone()
            )
        path = self.path + self.code + "/transfer/"
        old = self.send("transfer", price=340, settled=False, minutes=1)
        stale = path + str(old["rev"])
        self.assertEqual(self.other.post(stale, json={}).status_code, 404)
        with (
            patch.dict(
                os.environ,
                TRAVEL_PAYMENT_BACKEND="mango-demo",
                YOO_SECRET="",
                YOO_SHOP_ID="",
                MANGO_BANK_URL="https://example.invalid",
                MANGO_TRAVEL_TOKEN=secrets.token_hex(20),
            ),
            patch.object(
                httpx,
                "Client",
                side_effect=lambda **kw: client(
                    transport=httpx.MockTransport(bank), **kw
                ),
            ),
        ):
            with patch.object(ops, "now", return_value=ops.now() + 61):
                self.assertEqual(self.guest.post(stale, json={}).status_code, 409)
                self.assertEqual(self.open()["events"][-1]["state"], "expired")
            url = path + str(self.send("transfer", price=340, settled=False)["rev"])
            self.assertEqual(self.guest.post(stale, json={}).status_code, 409)
            self.assertEqual(self.guest.post(url, json={}).status_code, 502)
            self.send("transfer", price=340, settled=False, status=409)
            self.assertEqual(self.guest.post(url, json={}).json()["state"], "canceled")
            self.assertTrue(self.open()["paid"])
            self.assertEqual(self.open()["state"], "confirmed")
            new = path + str(self.send("transfer", price=340, settled=False)["rev"])
            for state in ("pending", "succeeded", "succeeded"):
                self.assertEqual(self.guest.post(new, json={}).json()["state"], state)
            self.send("transfer", price=340, settled=True, status=409)
        self.assertEqual(len(calls), 4)
        self.assertEqual(calls[0], calls[1])
        self.assertNotEqual(calls[1], calls[2])
        self.assertEqual(calls[2], calls[3])
        with storage.db() as c:
            self.assertEqual(
                dict(
                    c.execute(
                        "SELECT * FROM orders WHERE code=?", (self.code,)
                    ).fetchone()
                ),
                order,
            )

    def test_personal_ticket_isolation(self):
        import io
        from PIL import Image

        path = self.path + self.code
        details = dict(ticket=True, permit=False, insurance=False, due=str(self.start))
        versions = [self.send("documents", seat=i, **details)["rev"] for i in (1, 2)]
        for event, color in zip(versions, ("blue", "red"), strict=True):
            data = io.BytesIO()
            Image.new("RGB", (80, 80), color).save(data, "PNG")
            files = {"file": ("sample.png", data.getvalue(), "image/png")}
            url = f"{path}/packet/{event}/ticket"
            self.assertEqual(self.guest.post(url, files=files).status_code, 403)
            self.manager.post(url, files=files).raise_for_status()
        grant = path + "/grant"
        params = dict(scope="passenger", seat=2)
        token = self.manager.post(grant, json=params).raise_for_status().json()
        result = (
            self.other.post("/api/journey-share", json=token)
            .raise_for_status()
            .json()[0]
        )
        self.assertEqual(result["packet"]["files"], ["ticket"])

        def link(index):
            return f"/api/journey-share/{result['id']}/packet/{versions[index]}/ticket"

        self.assertEqual(self.other.get(link(0)).status_code, 403)
        self.assertEqual(self.guest.get(link(1)).status_code, 403)
        doc = self.other.get(link(1)).raise_for_status()
        self.assertIn("attachment", doc.headers["content-disposition"])
        self.assertGreater(Image.open(io.BytesIO(doc.content)).getpixel((1, 1))[0], 240)
        self.send("documents", seat=2, **details)
        self.assertEqual(self.other.get(link(1)).status_code, 403)
        self.manager.post(grant, json=params | dict(revoke=True)).raise_for_status()
        self.assertFalse(self.dashboard(self.other)["shares"])

    def test_archived_amount_and_segment_review(self):
        terms = dict(
            company="Оператор",
            contract="T1",
            free_until=ops.now(),
            zone="UTC",
            fee=100,
            alternative=5,
            single=0,
            outward="AB",
            connection="BC",
            inbound="Только с отметкой",
        )
        original = self.send("terms", **terms)["rev"]
        self.send("policy_ack", actor=self.guest, target=original)
        path = self.path + self.code + "/contract/"
        first = self.guest.get(path + str(original)).raise_for_status().json()
        self.assertTrue(first["acknowledged_at"])
        self.assertEqual(first["version"]["trip"]["people"], 2)
        self.assertNotIn("actor", first["version"])
        self.assertEqual(self.other.get(path + str(original)).status_code, 404)
        stale = self.send("segment", target=original, ref="T1", terms="Рейс остаётся")[
            "rev"
        ]
        changed = self.send("terms", **(terms | dict(company="Другой")))
        second = changed["rev"]
        diff = changed["events"][-1]["differences"]
        self.assertEqual(diff["company"], {"before": "Оператор", "after": "Другой"})
        self.assertEqual(self.guest.get(path + str(original)).json(), first)
        self.assertIsNone(self.guest.get(path + str(second)).json()["acknowledged_at"])
        self.send("segment_release", target=stale, ref="T2", reviewed=True, status=409)
        valid = self.send("segment", target=second, ref="X1", terms="Сохранён")["rev"]
        self.send("segment_release", target=valid, ref="X2", reviewed=False, status=409)
        self.send(
            "segment_release",
            actor=self.guest,
            target=valid,
            ref="X2",
            reviewed=True,
            status=403,
        )
        result = self.send("segment_release", target=valid, ref="X2", reviewed=True)
        self.assertEqual(result["state"], "confirmed")
        self.assertEqual(result["events"][-1]["connection"], "BC")
        self.assertEqual(result["events"][-1]["conditions"], "Сохранён")
        self.send("segment_release", target=valid, ref="X2", reviewed=True, status=409)
        self.send("replacement", actor=self.guest, target=second, status=409)

    def test_trip_relocation_only_latest_snapshot(self):
        self.send("economy", reward=10, advance=2, relocation=130)
        self.send("economy", reward=10, advance=2, relocation=90)
        self.assertEqual(self.dashboard()["metrics"]["departures"], [])
        self.change(self.code, "completed", 2).raise_for_status()
        with storage.db(True) as c:
            c.execute(
                "UPDATE orders SET cost=300,expense=20 WHERE code=?", (self.code,)
            )
        metrics = self.dashboard()["metrics"]
        (group,) = metrics["departures"]
        self.assertEqual(group["start"], str(self.start))
        self.assertEqual(group["tour"], self.t["id"])
        self.assertEqual(group["relocation"], 90)
        self.assertEqual(group["before"], self.open()["total"] - 320)
        self.assertEqual(group["after"], group["before"] - 90)
        self.assertEqual(group["after"], metrics["agents"][group["partner"]][4])
        with storage.db(True) as c:
            c.execute("UPDATE orders SET cost=NULL WHERE code=?", (self.code,))
        self.assertIsNone(self.dashboard()["metrics"]["departures"][0]["after"])

    def test_staff_statistics(self):
        self.send("forecast", seats=5)
        self.send("destination", reason="price")
        self.send("destination", reason="route")
        self.send("demand", adults=2, children=0, reason="rooms", status=409)
        self.send("demand", adults=2, children=1, reason="rooms")
        self.send("economy", reward=1000, advance=500, relocation=250)
        self.send("courier", tracking="POST", contents=["policy"])
        self.change(self.code, "completed", 2).raise_for_status()
        data = self.dashboard()["metrics"]
        self.assertEqual(data["demand"]["rooms"], 1)
        self.assertEqual(data["reasons"], {"route": 1})
        self.assertEqual(data["contacts"], {"0": 1})
        self.assertIsNone(data["forecast"][0]["actual"])
        with patch.object(ops, "now", return_value=self.departure + 86400):
            self.assertEqual(self.dashboard()["metrics"]["forecast"][0]["actual"], 2)


if __name__ == "__main__":
    unittest.main()
