import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import api
import storage
import finance


class Shared(unittest.TestCase):
    setUp = api.TestTravel.setUp
    login = api.TestTravel.login
    book = api.TestTravel.book
    payload = api.TestTravel.payload
    change = api.TestTravel.change

    def offer(self, **extras):
        tour = {k: v for k, v in self.t.items() if k not in ("id", "slots")}
        tour.update(
            active=True, featured=False, capacity=1, rates={}, quota_pool="room-2"
        )
        return self.manager.post("/api/admin/tours/0", json=tour | extras)

    def test_shared(self):
        a, b = [self.offer().raise_for_status().json()["id"] for _ in range(2)]
        self.assertEqual(self.offer(capacity=2).status_code, 409)
        self.assertEqual(self.offer(supplier="Other").status_code, 400)
        codes = [self.book(tour_id=i, people=1, version=1) for i in [a, b]]
        with ThreadPoolExecutor(2) as ex:
            results = list(
                ex.map(lambda code: self.change(code, "confirmed").status_code, codes)
            )
        self.assertEqual(sorted(results), [200, 409])

        def check(n):
            found = [
                t
                for t in self.guest.get("/api/home").json()["tours"]
                if t["id"] in [a, b]
            ]
            self.assertEqual(len(found), 2)
            for tour in found:
                self.assertNotIn("quota_pool", tour)
                self.assertEqual(tour["slots"][self.t["dates"][0]], n)
                self.assertEqual(tour["slots"][self.t["dates"][1]], 1)

        check(0)
        self.change(codes[results.index(200)], "cancelled", 2).raise_for_status()
        check(1)
        self.book(tour_id=a, people=1, version=1, reserve=True)
        check(0)

    def test_family(self):
        base = dict(source="Проверено", checked="2026-01-01")
        for extra in (
            dict(height=135),
            dict(from_time="09:00"),
            dict(beds=-1),
            dict(walks="2,-1"),
            dict(move="99"),
            dict(poolFrom="2027-10-01"),
            dict(pets="кошка"),
            dict(checked="9999-12-31"),
        ):
            self.assertEqual(self.offer(family=base | extra).status_code, 400, extra)
        props = dict(
            beds=2,
            extra=1,
            sofas=0,
            walks="10,20",
            pets="кошка",
            petCount=1,
            petKg=5,
            tripName="Парк",
            tripDay=2,
            height=110,
            age=5,
            sign="РЖЯ",
            sessions="2027-05-01",
        )
        tour = self.offer(family=base | props).raise_for_status().json()["id"]
        item = next(
            t for t in self.guest.get("/api/home").json()["tours"] if t["id"] == tour
        )
        self.assertEqual(item["family"], base | props)
        storage.setup()

    def test_route(self):
        entry = dict(status="ramp", width=85, source="Отель", checked="2025-01-01")
        self.assertEqual(
            self.offer(access_route={"entrance": {"status": "ramp"}}).status_code, 400
        )
        self.assertEqual(
            self.offer(
                access_route={"lift": entry | {"checked": "2099-05-01"}}
            ).status_code,
            400,
        )
        self.assertEqual(
            self.offer(access_route={"lift": entry | {"detour": "Вход Б"}}).status_code,
            400,
        )
        entry.update(detour="Вход Б",minutes=7,slope=4,detourSlope=5)
        self.assertEqual(self.offer(access_route={"entrance":entry}).status_code,400)
        entry.update(detourSlope=0)
        tour = (
            self.offer(access_route={"entrance": entry}).raise_for_status().json()["id"]
        )
        item = next(
            t for t in self.guest.get("/api/home").json()["tours"] if t["id"] == tour
        )
        self.assertNotIn("lift", item["access_route"])
        self.assertEqual(item["access_route"]["entrance"]["detourSlope"],0)
        self.assertEqual(item["access_route"]["entrance"]["width"], 85)
        storage.setup()

    def test_expired_late_payment(self):
        tid = self.offer().json()["id"]
        first = self.book(tour_id=tid, people=1, version=1, reserve=True)
        with storage.db(True) as c:
            c.execute(
                "UPDATE orders SET hold_until=1,payment='p1',pay_key='key' WHERE code=?",
                (first,),
            )
            order = dict(
                c.execute("SELECT * FROM orders WHERE code=?", (first,)).fetchone()
            )
        second = self.book(tour_id=tid, people=1, version=1)
        self.change(second, "confirmed").raise_for_status()
        with patch.object(
            finance.ext, "payment", return_value=("p1", None, "succeeded", True)
        ):
            for i in range(2):
                finance.reconcile(order)
        with storage.db() as c:
            self.assertEqual(
                c.execute(
                    "SELECT code FROM orders WHERE state='confirmed' AND tour_id=?",
                    (tid,),
                ).fetchone()[0],
                second,
            )
            self.assertEqual(
                c.execute(
                    "SELECT COUNT(*) FROM review_cases WHERE code=? AND reason='late_payment' AND closed IS NULL",
                    (first,),
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                c.execute("SELECT paid FROM orders WHERE code=?", (first,)).fetchone()[
                    0
                ],
                1,
            )
        self.assertEqual(self.change(first, "confirmed", 2).status_code, 409)


if __name__ == "__main__":
    unittest.main()
