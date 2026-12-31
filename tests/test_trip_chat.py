"""Trip consent, separate stage ratings, replacement and expiry in an isolated database."""

import os
import time
import secrets
from unittest import TestCase
from unittest.mock import patch
import api
import storage


class Chat(TestCase):
    login = api.TestTravel.login
    book = api.TestTravel.book
    payload = api.TestTravel.payload
    change = api.TestTravel.change

    def setUp(self):
        self.key = secrets.token_hex(32)
        self.enterContext(patch.dict(os.environ, TRIP_CHAT_SECRET=self.key))
        api.TestTravel.setUp(self)
        self.headers = {"X-Trip-Service": self.key}
        for agent in (self.guest, self.other):
            agent.post(
                "/api/auth",
                json=dict(
                    register=True,
                    email=secrets.token_hex(6) + "@example.org",
                    password=secrets.token_hex(14),
                ),
            ).raise_for_status()
        self.code = self.book()
        self.url = "/api/trips/" + self.code + "/bot"
        self.office = self.url.replace("/api/", "/api/admin/")
        self.token = (
            self.guest.post(self.url, json=dict(action="enable"))
            .raise_for_status()
            .json()["token"]
        )

    def bot(self, action="status", chat=100, update=1, **kw):
        return self.other.post(
            "/api/chat/trip",
            headers=self.headers,
            json=dict(action=action, chat=chat, update=update, **kw),
        )

    def test_private(self):
        self.assertEqual(
            self.other.post(self.url, json=dict(action="enable")).status_code, 403
        )
        self.assertEqual(self.guest.get(self.office).status_code, 403)
        self.assertEqual(
            self.other.post(
                "/api/chat/trip", json=dict(action="status", chat=100, update=2)
            ).status_code,
            403,
        )
        self.bot("link", token=self.token).raise_for_status()
        self.assertEqual(
            self.bot("link", chat=200, update=200, token=self.token).status_code, 403
        )
        self.assertEqual(self.bot(chat=200).status_code, 403)
        self.assertNotIn("code", self.bot().json())
        self.bot("hotel", update=2, rating=4).raise_for_status()
        self.assertEqual(self.bot("hotel", update=2, rating=1).status_code, 409)
        self.bot("transfer", update=3, rating=5).raise_for_status()
        self.bot(
            "call", update=4, when=int(time.time()) + 1800, zone="Asia/Yekaterinburg"
        ).raise_for_status()
        info = self.manager.get(self.office).raise_for_status().json()
        self.assertEqual(
            [info[k] for k in ("hotel", "transfer", "call_zone")],
            [4, 5, "Asia/Yekaterinburg"],
        )
        self.guest.post(self.url, json=dict(action="disable")).raise_for_status()
        self.assertEqual(self.bot().status_code, 403)

    def test_due(self):
        self.change(self.code, "confirmed").raise_for_status()
        self.bot("link", token=self.token).raise_for_status()
        now = int(time.time())

        def meeting(rev, offset):
            return self.manager.post(
                self.office,
                json=dict(revision=rev, baggage="search", meeting=now + offset),
            )

        def due():
            return (
                self.manager.post("/api/chat/due", json={}, headers=self.headers)
                .raise_for_status()
                .json()
            )

        meeting(1, 900).raise_for_status()
        self.assertEqual(meeting(1, 1200).status_code, 409)
        meeting(2, 1500).raise_for_status()
        self.assertEqual(self.bot().json()["baggage"], "search")
        self.assertEqual(due(), dict(chat=100, meeting=now + 1500))
        self.assertFalse(due())
        meeting(3, 1500).raise_for_status()
        self.assertFalse(due())
        self.change(self.code, "completed", 2).raise_for_status()
        self.assertEqual(self.bot().status_code, 403)

    def test_expired(self):
        with storage.db(True) as c:
            c.execute("UPDATE trip_chats SET deadline=1")
        self.assertEqual(self.bot("link", token=self.token).status_code, 403)

    def test_smaller_stop_and_new_week(self):
        self.bot("link", token=self.token, update=1203).raise_for_status()
        self.assertEqual(self.bot("hotel", update=100, rating=4).status_code, 409)
        with storage.db(True) as c:
            c.execute("UPDATE trip_chat_updates SET until_ts=1")
        self.bot("hotel", update=2, rating=4).raise_for_status()
        self.bot("stop", update=1).raise_for_status()
        self.assertEqual(self.bot().status_code, 403)

    def test_guide_and_assignment(self):
        self.bot("link", token=self.token).raise_for_status()
        service = self.manager.get(self.office).raise_for_status().json()
        who = service["staff"][0]["id"]
        doc = dict(tips="First\nSecond", rev=0, approved=False, hotel=who, transfer=who)
        path = self.office.replace("/bot", "/guide")
        self.assertEqual(self.manager.post(path, json=doc).status_code, 422)
        doc["approved"] = True
        self.assertEqual(self.guest.post(path, json=doc).status_code, 403)
        self.manager.post(path, json=doc).raise_for_status()
        self.assertEqual(self.manager.post(path, json=doc).status_code, 409)
        self.assertEqual(self.bot("tips", update=2).json()["tips"], ["First", "Second"])
        companion = self.url.replace("/bot", "/companion")

        def edit(who):
            return who.post(companion, json={"action": "phrases", "selected": ["city"]})

        self.assertEqual(edit(self.other).status_code, 403)
        self.assertEqual(edit(self.guest).json()["rev"], 1)
        self.assertEqual(self.bot("phrases", update=3).json()["selected"], ["city"])
        self.bot("transfer", update=4, rating=4).raise_for_status()
        self.assertEqual(
            self.manager.get("/api/admin/stage-ratings").json(),
            [dict(code=self.code, stage="transfer", rating=4)],
        )
        self.assertEqual(self.guest.get("/api/admin/stage-ratings").status_code, 403)

    def test_companion_replace(self):
        self.change(self.code, "confirmed").raise_for_status()
        self.manager.post(
            self.office,
            json=dict(revision=1, baggage="", meeting=int(time.time()) + 2000),
        ).raise_for_status()

        def invite():
            return (
                self.guest.post(
                    self.url.replace("/bot", "/companion"), json={"action": "invite"}
                )
                .raise_for_status()
                .json()["token"]
            )

        old = invite()
        self.bot("host", chat=200, token=old).raise_for_status()
        self.assertEqual(self.bot("status", chat=200).status_code, 403)
        new = invite()
        self.assertEqual(
            self.bot("host", chat=201, token=old, update=2).status_code, 403
        )
        self.bot("host", chat=201, token=new, update=3).raise_for_status()
        due = lambda: (
            self.manager.post("/api/chat/due", json={}, headers=self.headers)
            .raise_for_status()
            .json()
        )
        self.assertEqual(due()["chat"], 201)
        self.assertFalse(due())

    def test_draft_transfer(self):
        start = self.t["dates"][0]
        response = self.guest.post(
            "/api/trips/new-draft", json=dict(tour=self.t["id"], start=start, people=1)
        )
        token = response.raise_for_status().json()["token"]
        reply = self.bot("draft", token=token, people=2).raise_for_status().json()
        self.assertEqual((reply["start"], reply["people"]), (start, 2))
        self.assertEqual(self.bot("draft", update=2, token=token).status_code, 403)
