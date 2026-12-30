"""Offline exports, consent and two-stage demo accounting on disposable orders."""

import base64
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from unittest.mock import patch

import test_travel_service as fixture

import integrations
import server
import storage
import trip_options


class TestOptions(unittest.TestCase):
    setUp = fixture.TestTripService.setUp
    login = fixture.TestTripService.login
    book = fixture.TestTripService.book
    payload = fixture.TestTripService.payload
    change = fixture.TestTripService.change
    add_user = fixture.TestTripService.add_user
    confirmed = fixture.TestTripService.confirmed
    state = fixture.TestTripService.state

    def prepare(self):
        self.code = self.confirmed(price=50000)
        self.path = f"/api/trip/{self.code}/"
        self.amount = {"amount": 50000, "consent": True}
        self.payment = f"/api/orders/{self.code}/payment"
        self.correction = {"event": "cancel-123", "label": "Экскурсия", "amount": 3000}

    def details(self):
        return self.state()["orders"][0]

    def test_reserve_correct_settle_replay_and_full_cancellation(self):
        self.prepare()
        reserve = self.path + "reserve"
        settle = self.path + "settle"
        for actor, route, status in [
            (self.manager, reserve, 403),
            (self.other, reserve, 404),
            (self.guest, settle, 403),
        ]:
            self.assertEqual(actor.post(route, json=self.amount).status_code, status)
        self.assertEqual(
            self.guest.post(
                reserve, json={**self.amount, "consent": False}
            ).status_code,
            422,
        )
        with patch.object(storage, "DEMO", False):
            self.assertEqual(
                self.guest.post(reserve, json=self.amount).status_code, 404
            )
        with ThreadPoolExecutor(2) as pool:
            holds = list(
                pool.map(
                    lambda _: self.guest.post(reserve, json=self.amount).json(),
                    range(2),
                )
            )
        self.assertEqual(holds[0], holds[1])
        self.assertEqual(holds[0]["reserved"], 50000)
        self.assertIsNone(holds[0]["settled"])
        self.assertEqual(self.change(self.code, "completed", 3).status_code, 409)
        with (
            patch.object(integrations, "pay_ready", return_value=True),
            patch.object(integrations, "payment") as remote,
        ):
            self.assertEqual(self.guest.post(self.payment, json={}).status_code, 409)
            self.assertEqual(
                self.guest.post(self.payment + "/check", json={}).json()["status"],
                "demo-hold",
            )
            remote.assert_not_called()
        for _ in range(2):
            self.manager.post(
                self.path + "correction", json=self.correction
            ).raise_for_status()
        self.assertEqual(self.manager.post(settle, json=self.amount).status_code, 409)
        current = {**self.amount, "amount": 47000}
        with ThreadPoolExecutor(2) as pool:
            receipts = list(
                pool.map(
                    lambda _: self.manager.post(settle, json=current).json(), range(2)
                )
            )
        self.assertEqual(receipts[0], receipts[1])
        r = receipts[0]
        self.assertEqual((r["captured"], r["released"]), (47000, 3000))
        self.assertEqual(r["captured"] + r["released"], r["reserved"])
        self.assertEqual(self.details()["hold"], r)
        self.assertEqual(
            self.manager.post(
                self.path + "correction",
                json={**self.correction, "event": "cancel-124"},
            ).status_code,
            409,
        )
        self.manager.post(
            self.path + "correction", json=self.correction
        ).raise_for_status()
        with storage.db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT count(*) FROM activity WHERE code=? AND detail LIKE 'Учебн%'",
                    (self.code,),
                ).fetchone()[0],
                2,
            )
        self.change(self.code, "cancelled", 4).raise_for_status()
        mine = self.guest.get("/api/mine").json()[0]
        self.assertTrue(mine["hold"]["returned"])
        self.assertFalse(mine["paid"])

    def test_cancellation_releases_uncaptured_reserve_and_invalidates_pause(self):
        self.prepare()
        self.guest.post(self.path + "reserve", json=self.amount).raise_for_status()
        self.guest.post(
            self.path + "pause", json=self.pause_payload()
        ).raise_for_status()
        self.change(self.code, "cancelled", 3).raise_for_status()
        row = self.guest.get("/api/mine").json()[0]["hold"]
        self.assertEqual((row["captured"], row["released"]), (0, 50000))
        with storage.db() as c:
            self.assertFalse(c.execute("SELECT 1 FROM trip_pauses").fetchone())

    def test_existing_unknown_payment_blocks_reserve(self):
        self.prepare()
        with storage.db(True) as c:
            c.execute(
                "UPDATE orders SET pay_key='travel-unknown' WHERE code=?", (self.code,)
            )
        self.assertFalse(self.details()["can_reserve"])
        self.assertEqual(
            self.guest.post(self.path + "reserve", json=self.amount).status_code, 409
        )

    def test_reserve_after_correction_uses_revised_price_without_double_release(self):
        self.prepare()
        self.manager.post(
            self.path + "correction", json=self.correction
        ).raise_for_status()
        reserve = self.path + "reserve"
        self.assertEqual(self.guest.post(reserve, json=self.amount).status_code, 409)
        self.assertIsNone(self.details()["hold"])
        amount = {"amount": 47000, "consent": True}
        self.guest.post(reserve, json=amount).raise_for_status()
        receipt = self.manager.post(self.path + "settle", json=amount).json()
        self.assertEqual(
            (receipt["reserved"], receipt["captured"], receipt["released"]),
            (47000, 47000, 0),
        )
        self.change(self.code, "completed", 4).raise_for_status()
        self.assertFalse(self.guest.get("/api/mine").json()[0]["paid"])

    def test_logging_out_while_rendering_discards_the_offline_pdf(self):
        self.prepare()

        def logout_during_pdf(*_):
            self.guest.post("/api/logout", json={}).raise_for_status()
            return b"discard"

        with patch("documents.pdf", side_effect=logout_during_pdf):
            response = self.guest.post(self.path + "offline", json={})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("pdf", response.json())

    def test_offline_export_authorization_and_freshness(self):
        self.prepare()
        path = self.path + "offline"
        for actor, status in [(self.manager, 403), (self.other, 404)]:
            self.assertEqual(actor.post(path, json={}).status_code, status)
        reply = self.guest.post(path, json={})
        self.assertEqual(reply.headers["cache-control"], "no-store")
        data = reply.json()
        self.assertEqual(data["vault"], self.guest.get("/api/home").json()["vault"])
        self.assertNotEqual(data["vault"], self.other.get("/api/home").json()["vault"])
        self.assertIsNone(data["meeting"])
        self.assertTrue(base64.b64decode(data["pdf"]).startswith(b"%PDF"))
        self.assertNotIn("phone", data)

        def cancel_during_pdf(*_):
            self.change(self.code, "cancelled", 2).raise_for_status()
            return b"discard"

        with patch("documents.pdf", side_effect=cancel_during_pdf):
            self.assertEqual(self.guest.post(path, json={}).status_code, 409)

    def pause_payload(self):
        view = self.details()["pause"]
        return dict(
            provider="Тестовый оператор",
            fee=89,
            exclusions="Аренда",
            consent=True,
            **{k: view[k] for k in ["departure", "resume", "revision"]},
            draft_version=view["draft_version"],
        )

    def test_stale_tab_cannot_replace_remove_or_revive_a_pause(self):
        self.prepare()
        path = self.path + "pause"
        first = self.pause_payload()
        first.pop("draft_version")
        self.guest.post(path, json=first).raise_for_status()
        self.assertEqual(
            self.guest.post(path, json={**first, "fee": 999}).status_code, 409
        )
        old = self.pause_payload()
        self.guest.post(path, json={**old, "fee": 139}).raise_for_status()
        remove = path + "/remove"
        stale = {"draft_version": old["draft_version"]}
        self.assertEqual(self.guest.post(remove, json=stale).status_code, 409)
        self.assertEqual(self.details()["pause"]["saved"]["fee"], 139)
        latest = self.pause_payload()
        version = {"draft_version": latest["draft_version"]}
        self.assertEqual(self.other.post(remove, json=version).status_code, 404)
        self.guest.post(remove, json=version).raise_for_status()
        for payload in [first, old, latest]:
            self.assertEqual(self.guest.post(path, json=payload).status_code, 409)
        self.assertIsNone(self.details()["pause"]["saved"])
        self.guest.post(path, json=self.pause_payload()).raise_for_status()

    def test_pause_requires_consent_and_reschedule_is_review_only(self):
        self.prepare()
        path = self.path + "pause"
        d = self.pause_payload()
        for override in [
            {"consent": False},
            {"consent": 1},
            {"fee": -1},
            {"fee": True},
            {"fee": 0.5},
            {"exclusions": " "},
        ]:
            self.assertEqual(
                self.guest.post(path, json={**d, **override}).status_code, 422
            )
        self.assertEqual(self.other.post(path, json=d).status_code, 404)
        self.assertIsNone(self.details()["pause"]["saved"])
        old = self.guest.post(path, json=d).json()["saved"]
        self.assertIsNone(self.state(self.manager)["orders"][0]["pause"])
        day = d["departure"]
        new = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
        msg = f"Рейс SU 101 с {day}T08:30+02:00 на {new}T08:30+02:00"
        revision = self.manager.post(
            self.path + "extract", json={"message": msg}
        ).json()["draft"]["id"]
        approve = self.path + "flight/" + str(revision)
        self.manager.post(approve, json={"accept": True}).raise_for_status()
        self.assertFalse(self.details()["pause"]["review"])
        self.guest.post(approve, json={"accept": True}).raise_for_status()
        view = self.details()["pause"]
        self.assertTrue(view["review"])
        reply = self.guest.post(self.path + "urgent", json={"topic": "departure"})
        self.assertIn("Пересмотрите даты", reply.json()["answer"])
        self.assertEqual(view["saved"], old)
        self.assertEqual((view["departure"], view["resume"]), (new, d["resume"]))
        self.assertEqual(self.guest.post(path, json=d).status_code, 409)
        with storage.db(True) as c:
            c.execute(
                "UPDATE accounts SET telegram_id='123' WHERE email='owner@example.org'"
            )
            self.assertTrue(trip_options.bot_reminder(c, 123))
            self.assertFalse(trip_options.bot_reminder(c, 456))
        with (
            patch.object(server, "DEMO", False),
            patch.dict(
                os.environ,
                TG_WEBHOOK_SECRET="t" * 24,
                TG_BOT_TOKEN="unused",
                TRAVEL_ORIGIN="https://example.test",
            ),
            patch("integrations.httpx.post") as post,
        ):
            post.return_value.status_code = 200
            post.return_value.json.return_value = {"ok": True}
            self.other.post(
                "/api/telegram",
                json={
                    "update_id": 17,
                    "message": {
                        "chat": {"id": 123, "type": "private"},
                        "text": "/start",
                    },
                },
                headers={"X-Telegram-Bot-Api-Secret-Token": "t" * 24},
            ).raise_for_status()
            body = post.call_args.kwargs["json"]
            self.assertIn("Проверьте даты", body["text"])
            self.assertNotIn(self.code, str(body))
            self.assertIn(
                "section=service",
                body["reply_markup"]["inline_keyboard"][0][0]["web_app"]["url"],
            )
        self.guest.post(path, json=self.pause_payload()).raise_for_status()
        self.assertFalse(self.details()["pause"]["review"])
        self.guest.post(
            path + "/remove",
            json={"draft_version": self.details()["pause"]["draft_version"]},
        ).raise_for_status()
        self.assertIsNone(self.details()["pause"]["saved"])


if __name__ == "__main__":
    unittest.main()
