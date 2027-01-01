import unittest
from concurrent.futures import ThreadPoolExecutor

import api

import storage


class GuideSlots(unittest.TestCase):
    setUp = api.TestTravel.setUp
    login = api.TestTravel.login

    def test_parallel_guests_and_report(self):
        path = "/api/admin/guide-slots"
        data = {
            "ref": "G1",
            "guide": "One",
            "segment": "Pier",
            "begins": 1900000000,
            "ends": 1900003600,
            "travel": 15,
            "valid": 1900007200,
            "allowed": ["Pier"],
        }
        self.assertEqual(self.guest.post(path, json=data).status_code, 403)
        for changes in [{"valid": 1900000000}, {"allowed": ["Another"]}]:
            self.assertEqual(
                self.manager.post(path, json=data | changes).status_code, 422
            )
        with ThreadPoolExecutor(2) as pool:
            results = list(
                pool.map(
                    lambda key: self.manager.post(path, json=data | {"ref": key}),
                    ["G1", "G2"],
                )
            )
        self.assertEqual(sorted(r.status_code for r in results), [200, 409])
        good = next(r.json()["ref"] for r in results if r.status_code == 200)
        edit = {"ref": good, "guide": "One"}
        self.manager.post(
            path + "/update", json=edit | {"action": "cancel"}
        ).raise_for_status()
        self.manager.post(
            path, json=data | {"ref": "G3", "guide": "Two"}
        ).raise_for_status()
        self.manager.post(
            path + "/update",
            json={"ref": "G3", "guide": "Two", "action": "report", "duration": 42},
        ).raise_for_status()
        self.assertEqual(
            self.manager.post(
                path + "/update", json=edit | {"action": "report", "duration": 38}
            ).status_code,
            409,
        )
        self.assertIsNone(self.manager.get(path + "/report/G3").json()["delay"])
        with storage.db() as c:
            self.assertEqual(
                c.execute("SELECT duration FROM guide_slots WHERE ref='G3'").fetchone()[
                    0
                ],
                42,
            )

    def test_delayed_start_does_not_shorten_report(self):
        path = "/api/admin/guide-slots"
        data = {
            "ref": "shift",
            "guide": "Guide",
            "segment": "Pier",
            "begins": 1900000000,
            "ends": 1900003600,
            "valid": 1900007200,
            "travel": 0,
            "allowed": ["Pier"],
        }
        self.manager.post(path, json=data).raise_for_status()
        route = path + "/report/shift"
        self.assertEqual(self.manager.get(route).status_code, 404)
        report = {
            "ref": "shift",
            "guide": "Guide",
            "action": "report",
            "duration": 45,
            "delay": 12,
        }
        self.assertEqual(
            self.manager.post(
                path + "/update", json=report | {"delay": -1}
            ).status_code,
            422,
        )
        self.manager.post(path + "/update", json=report).raise_for_status()
        self.assertEqual(self.guest.get(route).status_code, 403)
        self.assertEqual(
            self.manager.post(
                path + "/update", json=report | {"duration": 33}
            ).status_code,
            409,
        )
        self.assertEqual(
            self.manager.get(route).json(),
            {"ref": "shift", "duration": 45, "delay": 12},
        )

    def test_team_and_restrictions(self):
        path = "/api/admin/guide-slots"
        data = {
            "ref": "G1",
            "guide": "One",
            "segment": "Pier",
            "begins": 1900000000,
            "ends": 1900003600,
            "travel": 0,
            "valid": 1900007200,
            "allowed": ["Pier"],
        }
        team = {
            "primary": data,
            "assistants": [
                data | {"ref": "M1", "guide": "Mentor", "ends": 1900001200},
                data | {"ref": "G2", "guide": "Other", "begins": 1900001800},
            ],
            "notice": "Ворота закрыты",
            "review": 1900100000,
        }
        self.manager.post(path + "/team", json=team).raise_for_status()
        for guide, begin, end, status in [
            ("Mentor", 1900001200, 1900001700, 200),
            ("Other", 1900000000, 1900001800, 200),
            ("Other", 1900001800, 1900002200, 409),
        ]:
            reply = self.manager.post(
                path,
                json=data
                | {
                    "ref": guide + str(begin),
                    "guide": guide,
                    "begins": begin,
                    "ends": end,
                },
            )
            self.assertEqual(reply.status_code, status)
        notes = path + "/restrictions?site=Pier&at=1900086400"
        self.assertEqual(self.manager.get(notes).json()[0]["body"], "Ворота закрыты")
        self.assertEqual(self.guest.get(notes).status_code, 403)
        self.manager.post(
            path + "/update", json={"ref": "G1", "guide": "One", "action": "cancel"}
        ).raise_for_status()
        self.assertEqual(self.manager.get(notes).json(), [])
