"""Integration tests on temporary data. Never contact external services."""

import os
import secrets
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
os.environ.update(
    TRAVEL_DEMO="1", COOKIE_SECURE="0", OPENAI_API_KEY="", TRAVEL_DB=":memory:"
)
import integrations  # noqa: E402
import server  # noqa: E402
import storage  # noqa: E402


class TestTravel(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        tmp = stack.enter_context(TemporaryDirectory())
        storage.DB = Path(tmp) / "test.db"
        storage.setup()
        self.password = secrets.token_hex(12)
        storage.staff("staff@example.org", self.password)
        self.manager, self.guest, self.other = [
            TestClient(server.app, headers={"X-Mango": "1"}) for _ in range(3)
        ]
        self.login()
        self.t = self.guest.get("/api/home").json()["tours"][0]

    def login(self):
        r = self.manager.post(
            "/api/auth", json=dict(email="staff@example.org", password=self.password)
        )
        self.assertEqual(r.status_code, 200)

    def payload(self, **fields):
        d = dict(
            tour_id=self.t["id"],
            version=self.t["version"],
            start=self.t["dates"][0],
            people=2,
            name="Анна",
            phone="+7 000 000-00-00",
            consent=True,
            key=secrets.token_hex(18),
        )
        return {**d, **fields}

    def book(self, who=None, **fields):
        r = (who or self.guest).post("/api/orders", json=self.payload(**fields))
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["code"]

    def change(self, code, state, version=1, actor=None):
        return (actor or self.manager).post(
            "/api/orders/" + code + "/change",
            json=dict(state=state, version=version, memo="для менеджера"),
        )

    def test_separation(self):
        code = self.book()
        self.assertEqual(self.other.get("/api/admin").status_code, 403)
        self.assertEqual(self.other.get("/api/mine").json(), [])
        self.assertEqual(
            self.change(code, "cancelled", actor=self.other).status_code, 403
        )
        self.assertEqual(
            self.change(code, "confirmed", actor=self.guest).status_code, 403
        )
        self.assertEqual(
            self.manager.post(
                "/api/logout", json={}, headers={"Origin": "https://wrong.example"}
            ).status_code,
            403,
        )
        self.assertEqual(self.change(code, "contact").status_code, 200)
        self.assertNotIn("для менеджера", self.guest.get("/api/mine").text)
        self.assertEqual(self.guest.get("/api/admin/history/" + code).status_code, 403)
        self.assertEqual(self.change(code, "cancelled", 2, self.guest).status_code, 200)
        self.assertEqual(self.change(code, "confirmed", 3).status_code, 400)
        storage.staff("staff@example.org", secrets.token_hex(12))
        self.assertEqual(self.manager.get("/api/admin").status_code, 403)

    def test_validation_idempotency(self):
        for fields in [
            dict(total=1),
            dict(people=13),
            dict(start="2000-01-01"),
            dict(version=99),
            dict(phone="абвгд123"),
            dict(consent=False),
            dict(email="abc"),
        ]:
            self.assertGreaterEqual(
                self.guest.post("/api/orders", json=self.payload(**fields)).status_code,
                400,
            )
        key = secrets.token_hex(20)
        first = self.book(key=key)
        self.assertEqual(first, self.book(key=key))
        self.assertEqual(
            self.other.post("/api/orders", json=self.payload(key=key)).status_code, 409
        )
        orders = self.manager.get("/api/admin").json()["orders"]
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0]["total"], self.t["price"] * 2)
        self.assertEqual(
            self.guest.post("/api/orders/" + first + "/payment", json={}).status_code,
            503,
        )

    def test_last_seats(self):
        a = self.book(people=12)
        b = self.book(self.other, people=12)
        with ThreadPoolExecutor(max_workers=2) as pool:
            answers = list(
                pool.map(
                    lambda code: self.change(code, "confirmed").status_code, [a, b]
                )
            )
        self.assertEqual(sorted(answers), [200, 409])
        slot = self.guest.get("/api/home").json()["tours"][0]["slots"][
            self.t["dates"][0]
        ]
        self.assertEqual(slot, 0)
        winner, loser = (a, b) if answers[0] == 200 else (b, a)
        self.assertEqual(self.change(winner, "cancelled").status_code, 409)
        self.assertEqual(self.change(winner, "cancelled", 2).status_code, 200)
        self.assertEqual(self.change(loser, "confirmed").status_code, 200)

    def test_tour_changes(self):
        code = self.book()
        self.change(code, "confirmed")
        d = {k: v for k, v in self.t.items() if k not in ("id", "slots")}
        d.update(active=True, featured=False)
        url = "/api/admin/tours/1"
        self.assertEqual(self.guest.post(url, json=d).status_code, 403)
        for patchdata in (dict(capacity=1), dict(dates=d["dates"][1:])):
            self.assertEqual(
                self.manager.post(url, json={**d, **patchdata}).status_code, 409
            )
        self.assertEqual(
            self.manager.post(url, json={**d, "active": False}).status_code, 200
        )
        self.assertEqual(self.manager.post(url, json=d).status_code, 409)
        self.assertNotIn(
            1, [t["id"] for t in self.guest.get("/api/home").json()["tours"]]
        )
        self.assertEqual(
            self.guest.post("/api/orders", json=self.payload()).status_code, 404
        )

    def test_backups(self):
        self.book()
        target = storage.DB.with_name("backup.db")
        subprocess.run(
            [sys.executable, "manage.py", "backup", target],
            cwd=root,
            env={**os.environ, "TRAVEL_DB": str(storage.DB)},
            check=True,
            capture_output=True,
        )
        storage.DB = target
        self.assertEqual(self.manager.get("/api/admin").status_code, 403)
        self.login()
        self.assertEqual(len(self.manager.get("/api/admin").json()["orders"]), 1)

    def test_payments_mock(self):
        code = self.book()
        url = f"/api/orders/{code}/payment"
        with (
            patch.object(integrations, "pay_ready", return_value=True),
            patch.object(
                integrations,
                "payment",
                side_effect=[
                    ("id", "https://example.org", "pending", False),
                    ("id", None, "succeeded", True),
                ],
            ) as create,
        ):
            self.assertEqual(self.guest.post(url, json={}).status_code, 400)
            self.change(code, "confirmed")
            self.assertEqual(self.other.post(url, json={}).status_code, 403)
            self.assertFalse(self.guest.post(url, json={}).json()["paid"])
            self.assertEqual(self.change(code, "cancelled", 2).status_code, 409)
            self.assertTrue(self.guest.post(url, json={}).json()["paid"])
            self.assertTrue(self.guest.post(url, json={}).json()["paid"])
            self.assertEqual(create.call_count, 2)
            self.assertEqual(
                create.call_args_list[0].args[0]["pay_key"],
                create.call_args_list[1].args[0]["pay_key"],
            )

    def test_ai_and_delivery(self):
        import json

        def choose(task, data):
            entry = data["каталог"][0]
            return json.dumps(
                {
                    "offers": [
                        {k: entry[k] for k in ("id", "start", "price", "services")}
                    ]
                }
            )

        with (
            patch.object(integrations, "ai_ready", return_value=True),
            patch.object(integrations, "generate", side_effect=choose) as generate,
        ):
            self.assertEqual(
                self.guest.post(
                    "/api/assistant", json=dict(query="Италия", draft=True)
                ).status_code,
                403,
            )
            answer = self.guest.post("/api/assistant", json=dict(query="Италия"))
            self.assertEqual(answer.status_code, 200, answer.text)
            self.assertIn("₽ за человека", answer.json()["text"])
            self.assertIn(
                generate.call_args.args[1]["каталог"][0]["title"], answer.json()["text"]
            )
            self.assertNotIn("phone", str(generate.call_args))
        with (
            patch.object(integrations, "DEMO", False),
            patch.dict(
                os.environ,
                TG_BOT_TOKEN="test",
                TG_CHAT_ID="group",
                VK_TOKEN="test",
                VK_PEER_ID="group",
            ),
            patch.object(integrations.httpx, "post") as send,
        ):
            send.return_value.status_code = 200
            integrations.notify("MT-1234567890")
            self.assertEqual(send.call_count, 2)
            self.assertNotIn("phone", str(send.call_args_list))

    def test_media(self):
        body = (root / "public/img/rome.webp").read_bytes()
        headers = {"content-type": "application/octet-stream"}

        def post(actor, content):
            return actor.post("/api/admin/photo", content=content, headers=headers)

        self.assertEqual(post(self.guest, body).status_code, 403)
        self.assertEqual(post(self.manager, b"unrecognized").status_code, 400)
        pic = post(self.manager, body).json()["image"]
        self.assertEqual(post(self.manager, body).json()["image"], pic)
        self.assertIn(pic, self.manager.get("/api/admin").json()["images"])
        self.assertEqual(
            self.guest.get("/media/" + pic).headers["content-type"], "image/webp"
        )

    def test_telegram(self):
        client = TestClient(server.app)
        update = {
            "update_id": 37,
            "message": {"chat": {"type": "private", "id": 123}, "text": "Турция"},
        }
        token = secrets.token_hex(18)
        with (
            patch.object(server, "DEMO", False),
            patch.dict(
                os.environ,
                TG_BOT_TOKEN="x",
                TG_WEBHOOK_SECRET=token,
                TRAVEL_ORIGIN="https://example.org",
            ),
            patch.object(integrations, "bot_reply", return_value=True) as reply,
        ):
            self.assertEqual(client.post("/api/telegram", json=update).status_code, 403)
            for _ in range(2):
                self.assertEqual(
                    client.post(
                        "/api/telegram",
                        json=update,
                        headers={"X-Telegram-Bot-Api-Secret-Token": token},
                    ).status_code,
                    200,
                )
            for msg in (
                "wrong",
                {"chat": "bad"},
                {"chat": {"type": "private"}, "text": "text"},
                {"chat": {"type": "private", "id": 123}, "text": ["bad"]},
            ):
                self.assertEqual(
                    client.post(
                        "/api/telegram",
                        json={"update_id": 38, "message": msg},
                        headers={"X-Telegram-Bot-Api-Secret-Token": token},
                    ).status_code,
                    200,
                )
            self.assertEqual(reply.call_count, 1)
            self.assertEqual(len(reply.call_args.args[1]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
