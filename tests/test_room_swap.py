"""Use separate guest cookies and the real coordinator session on a fresh database."""
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor

import api


class RoomSwap(unittest.TestCase):
    setUp = api.TestTravel.setUp
    login = api.TestTravel.login
    book = api.TestTravel.book
    change = api.TestTravel.change
    payload = api.TestTravel.payload

    def assigned(self, who, label, kind="Стандарт", people=2, beds=2, **kwargs):
        code = self.book(who, people=people, **kwargs)
        self.change(code, "confirmed").raise_for_status()
        self.manager.post("/api/admin/rooms/assign", json=dict(
            room=label, code=code, kind=kind, beds=beds)).raise_for_status()
        return code

    def setup_pair(self):
        self.a = self.assigned(self.guest, "A101")
        self.b = self.assigned(self.other, "L404", "Люкс", name="Александра")
        self.ref = self.propose().raise_for_status().json()["ref"]

    def propose(self):
        return self.manager.post("/api/admin/rooms/propose", json=dict(a=self.a, b=self.b))

    def vote(self, who, accept=True):
        return who.post("/api/rooms/reply", json=dict(ref=self.ref, accept=accept))

    def finish(self, accept=True, who=None):
        return (who or self.manager).post("/api/admin/rooms/decide", json=dict(ref=self.ref, accept=accept))

    def rooms(self):
        return [who.get("/api/rooms").json()[0]["room"] for who in (self.guest, self.other)]

    def test_refusal_and_privacy(self):
        self.setup_pair()
        outsider = api.TestClient(api.server.app, headers={"X-Mango":"1"})
        self.assertEqual(outsider.get("/api/rooms").json(), [])
        self.assertEqual(self.vote(outsider).status_code, 404)
        self.assertEqual(self.guest.get("/api/admin/rooms").status_code, 403)
        self.assertEqual(self.finish(who=self.other).status_code, 403)
        info = self.guest.get("/api/rooms")
        for value in ("Александра", "L404", self.b, "phone", "email", "guest", "user_id"):
            self.assertNotIn(value, info.text)
        self.assertEqual(info.json()[0]["target"], dict(kind="Люкс",beds=2))
        self.vote(self.guest).raise_for_status()
        self.vote(self.guest).raise_for_status()
        self.assertEqual(self.finish().status_code, 409)
        self.vote(self.other, False).raise_for_status()
        self.assertEqual(self.finish().status_code, 409)
        self.assertEqual(self.vote(self.other).status_code, 409)
        self.assertEqual(self.rooms(), ["A101", "L404"])
        self.assertEqual(self.guest.get("/api/rooms").json()[0]["state"], "declined")

    def test_requires_both_then_coordinator_once(self):
        self.setup_pair()
        self.assertEqual(self.propose().status_code, 409)
        for guest in (self.guest,self.other):
            self.vote(guest).raise_for_status()
        self.assertEqual(self.rooms(), ["A101", "L404"])
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.finish().status_code, range(2)))
        self.assertEqual(sorted(results), [200,409])
        self.assertEqual(self.rooms(), ["L404", "A101"])
        self.assertEqual(self.other.get("/api/rooms").json()[0]["kind"], "Стандарт")

    def test_coordinator_decline_and_order_cancel(self):
        self.setup_pair()
        self.vote(self.guest).raise_for_status()
        self.vote(self.other).raise_for_status()
        self.finish(False).raise_for_status()
        self.assertEqual(self.rooms(), ["A101", "L404"])
        self.ref=self.propose().raise_for_status().json()["ref"]
        self.change(self.a, "cancelled", 2).raise_for_status()
        self.assertEqual(self.vote(self.other).status_code, 404)
        self.assertEqual(self.guest.get("/api/rooms").json(), [])
        self.assertEqual(self.other.get("/api/rooms").json()[0]["room"], "L404")

    def test_distinct_owners_dates_and_capacity(self):
        self.a = self.assigned(self.guest,"A1")
        self.b = self.assigned(self.guest,"A2")
        self.assertEqual(self.propose().status_code,409)
        self.b = self.assigned(self.other,"A2",start=self.t["dates"][1])
        self.assertEqual(self.propose().status_code,409)
        self.b = self.assigned(self.other,"A3",people=1,beds=1)
        self.assertEqual(self.propose().status_code,409)

    def test_interrupted_transaction_rolls_back(self):
        self.setup_pair()
        for guest in (self.guest,self.other):
            self.vote(guest).raise_for_status()
        with api.storage.db(True) as c:
            # Fail only the last write, after the other assignment has changed.
            c.execute("""CREATE TRIGGER inject_failure BEFORE UPDATE OF room ON room_assignment
                         WHEN OLD.room='' BEGIN SELECT RAISE(ABORT,'test failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.finish()
        self.assertEqual(self.rooms(), ["A101", "L404"])
        with api.storage.db(True) as c:
            c.execute("DROP TRIGGER inject_failure")
        self.finish().raise_for_status()
        self.assertEqual(self.rooms(), ["L404", "A101"])

    def test_transfer_ends_pending_request(self):
        self.setup_pair()
        self.vote(self.guest).raise_for_status()
        self.vote(self.other).raise_for_status()
        self.guest.post("/api/auth",json=dict(
            email="new@example.org",password=self.password,register=True)).raise_for_status()
        self.assertEqual(self.finish().status_code,409)
        self.assertEqual(self.rooms(), ["A101", "L404"])
