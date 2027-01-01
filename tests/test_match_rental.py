import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from unittest.mock import patch

import test_travel_service as fixture
from matching import ranked, suggest_layout
import storage


def trip(place, country="Россия", desc=""):
    return dict(
        place=place,
        country=country,
        title=place,
        category="Тур",
        nights=4,
        description=desc,
        program="",
        price=100,
        capacity=2,
        slots={"2030-05-01": 2},
        rates={},
    )


class Match(unittest.TestCase):
    def test_unicode(self):
        catalog = [trip("Сочи"), trip("東京", "Япония")]
        self.assertEqual([t["title"] for t in ranked(catalog, "東京")], ["東京"])
        self.assertEqual(ranked(catalog, "!!!"), [])
        self.assertEqual(suggest_layout(catalog, "Cjxb"), "Сочи")
        self.assertEqual(suggest_layout(catalog, "Cjxb", budget=50), None)
        self.assertEqual(ranked(catalog, "Сочи", excluded=[("Россия", "Сочи")]), [])

    def test_order(self):
        catalog = [
            trip("Воронцовка", desc="Ялта горы"),
            trip("Ялта", desc="Белые скалы"),
            trip("Санкт-Петербург", desc="Белые снежные скалы"),
        ]
        self.assertEqual(ranked(catalog, "Ялта")[0]["place"], "Ялта")
        self.assertEqual(
            ranked(catalog, "Ялта горы"), ranked(catalog, "Ялта Ялта горы")
        )
        self.assertEqual(len(ranked(catalog, "«Белые скалы»")), 1)
        self.assertIn("Санкт-Петербург", ranked(catalog, "Ленинград")[0]["hints"][0])
        self.assertIn("белые", ranked(catalog, "белыи")[0]["hints"][0])

    def test_country(self):
        iraq = trip("Багдад", "Ирак")
        self.assertTrue(ranked([iraq], "Иран")[0]["confirm_country"])
        self.assertEqual(len(ranked([iraq, trip("Тегеран", "Иран")], "Иран")), 1)


class Gear(unittest.TestCase):
    setUp = fixture.TestTripService.setUp
    login = fixture.TestTripService.login
    book = fixture.TestTripService.book
    payload = fixture.TestTripService.payload
    change = fixture.TestTripService.change
    add_user = fixture.TestTripService.add_user
    confirmed = fixture.TestTripService.confirmed

    def test_detail_api(self):
        p = self.guest.post(
            "/api/recommend/detail", json={"query": self.t["place"]}
        ).raise_for_status()
        self.assertEqual(p.json()["items"][0]["place"], self.t["place"])

    def test_private_dialog(self):
        code = self.confirmed()
        other = self.book(people=1)
        self.change(other, "confirmed").raise_for_status()
        rows = self.guest.get("/api/trip").raise_for_status().json()["orders"]
        ids = {r["code"]: r["dialog_id"] for r in rows}
        url, second = [f"/api/trip/dialog/{ids[k]}" for k in (code, other)]
        guide = {
            "email": "other@example.org",
            "representative": "Иван",
            "moment": self.t["dates"][0] + "T09:00+03:00",
            "place": "Вокзал",
            "backup": "Касса",
        }
        contact = f"/api/trip/{code}/meeting"
        self.manager.post(contact, json=guide).raise_for_status()
        body = {"token": "0" * 32, "kind": "notice", "body": "Встреча у платформы"}
        first = self.other.post(url, json=body).raise_for_status().json()
        self.assertEqual(self.other.post(url, json=body).json(), first)
        self.assertEqual(
            self.other.post(url, json=body | {"body": "Поменялось"}).status_code, 409
        )
        self.assertEqual(self.guest.get(second).json()["messages"], [])
        self.assertEqual(self.guest.get(url).json()["messages"][0]["role"], "guide")
        self.assertEqual(self.other.get(url).status_code, 404)
        new = self.add_user(fixture.TestTripService.new_client(self), "new@example.org")
        self.manager.post(
            contact, json=guide | {"email": "new@example.org"}
        ).raise_for_status()
        self.assertEqual(
            self.other.post(url, json=body | {"token": "e" * 32}).status_code, 404
        )
        new.post(url, json=body).raise_for_status()
        item = self.manager.post(url, json=body).raise_for_status().json()["id"]
        correction = url + f"/{item}/correct"
        self.manager.post(
            correction, json={"body": "Встреча перенесена"}
        ).raise_for_status()
        current = self.guest.get(url).json()["messages"][-1]
        self.assertTrue(current["edited"])
        question = (
            self.guest.post(url, json=body | {"kind": "question"})
            .raise_for_status()
            .json()["id"]
        )
        answer = body | {"kind": "answer", "parent": question, "token": "a" * 32}
        self.assertEqual(self.manager.post(second, json=answer).status_code, 404)
        self.manager.post(url, json=answer).raise_for_status()
        decision = (
            self.manager.post(url, json=body | {"kind": "decision", "token": "b" * 32})
            .raise_for_status()
            .json()["id"]
        )
        agree = body | {"kind": "agree", "parent": decision, "token": "c" * 32}
        before = len(self.guest.get(url).json()["messages"])
        self.assertEqual(len(self.guest.get(url).json()["messages"]), before)
        self.guest.post(url, json=agree).raise_for_status()
        self.assertEqual(
            self.guest.post(url, json=agree | {"token": "d" * 32}).status_code, 409
        )
        self.assertEqual(len(self.guest.get(url).json()["messages"]), before + 1)

    def test_group_and_meals(self):
        code = self.confirmed()
        second = self.book(people=1)
        self.change(second, "confirmed").raise_for_status()
        rows = self.guest.get("/api/trip").json()["orders"]
        oid = next(r["dialog_id"] for r in rows if r["code"] == code)
        path = f"/api/trip/dialog/{oid}"
        meal = {"day": 1, "meal": "Ужин"}
        self.assertEqual(self.guest.post(path + "/meals", json=meal).status_code, 404)
        for _ in range(2):
            count = (
                self.manager.post(path + "/meals", json=meal)
                .raise_for_status()
                .json()["people"]
            )
        data = self.guest.get(path).json()
        self.assertEqual(len(data["meals"]), count)
        end = path + "/redeem/" + str(data["meals"][0]["id"])
        for _ in range(2):
            self.manager.post(end, json={}).raise_for_status()
        self.assertEqual(
            sum(bool(t["used"]) for t in self.guest.get(path).json()["meals"]), 1
        )
        markers = [
            {"label": "Остановка", "lat": 55.73, "lon": 37.65},
            {"label": "Ворота № 2", "lat": 55.72, "lon": 37.63},
        ]
        message = {"points": markers, "revision": 0}
        self.manager.post(path + "/walk", json=message).raise_for_status()
        self.assertEqual(
            self.manager.post(path + "/walk", json=message).status_code, 409
        )
        self.assertEqual(self.guest.get(path).json()["walk"]["points"], markers)
        self.assertEqual(self.other.get(path).status_code, 404)
        for _ in range(2):
            self.manager.post(
                path + "/broadcast", json={"body": "Переезд", "token": "d" * 32}
            ).raise_for_status()
        (decision,) = self.guest.get(path).json()["messages"]
        self.assertNotIn("votes", decision)

        def stats():
            return self.manager.get(path).json()["messages"][0]["votes"]

        self.assertEqual(stats(), {"total": 2, "yes": 0, "no": 0})
        self.guest.post(
            path,
            json={
                "kind": "agree",
                "token": "c" * 32,
                "body": "Да",
                "parent": decision["id"],
            },
        ).raise_for_status()
        self.assertEqual(stats(), {"total": 2, "yes": 1, "no": 0})

    def test_voucher_logistics(self):
        import documents

        code = self.confirmed()
        row = self.guest.get("/api/trip").raise_for_status().json()["orders"][0]
        path = f"/api/trip/dialog/{row['dialog_id']}/logistics"
        body = {
            "revision": 0,
            "room": True,
            "parking": False,
            "pickup": "Личный адрес",
            "port": "Сочи",
            "dock_ready": True,
        }
        self.assertEqual(self.other.post(path, json=body).status_code, 404)
        self.manager.post(path, json=body).raise_for_status()
        self.assertNotIn(body["pickup"], self.guest.get("/api/home").text)
        self.assertEqual(self.manager.post(path, json=body).status_code, 409)
        updated = (
            self.manager.post(path, json=body | {"revision": 1, "port": "Новый"})
            .raise_for_status()
            .json()
        )
        self.assertFalse(updated["dock_ready"])
        with patch.object(
            documents, "Paragraph", wraps=documents.Paragraph
        ) as paragraph:
            self.guest.get(f"/api/orders/{code}/file/voucher").raise_for_status()
        text = " ".join(call.args[0] for call in paragraph.call_args_list)
        self.assertIn("Номер · подтверждён", text)
        self.assertIn("Парковка · не подтверждена", text)
        self.assertIn("Личный адрес", text)
        self.assertIn("нужно согласовать встречу", text)

    def test_season_and_errata(self):
        self.add_user(self.guest, "reader@example.org")
        payload = {k: v for k, v in self.t.items() if k not in {"id", "slots"}}
        payload.update(
            active=True,
            featured=False,
            description="Весенний фестиваль сирени",
            region="Пермский край",
            district="Уральский район",
        )
        url = f"/api/admin/tours/{self.t['id']}"
        self.manager.post(url, json=payload).raise_for_status()
        visible = next(
            t
            for t in self.guest.get("/api/home").json()["tours"]
            if t["id"] == self.t["id"]
        )
        self.assertEqual(visible["district"], payload["district"])
        selected = self.guest.post(
            "/api/recommend/detail", json={"query": payload["district"]}
        ).json()["items"][0]
        self.assertEqual(selected["region"], payload["region"])
        report = f"/api/tours/{self.t['id']}/report"
        d = {
            "version": visible["version"],
            "excerpt": "фестиваль сирени",
            "note": "Проверьте даты",
        }
        self.assertEqual(
            self.guest.post(report, json=d | {"excerpt": "фестиваль роз"}).status_code,
            409,
        )
        for _ in range(2):
            self.guest.post(report, json=d).raise_for_status()
        route = "/api/admin/editorial"
        self.assertEqual(self.guest.get(route).status_code, 403)
        name = {"preferred": "Театр кукол", "alias": "Кукольный театр"}
        self.manager.post(route + "/name", json=name).raise_for_status()
        event = {
            "title": "фестиваль сирени",
            "first": self.t["dates"][0],
            "last": self.t["dates"][0],
            "cancelled": False,
        }
        self.manager.post(route + "/event", json=event).raise_for_status()
        limited = next(
            t
            for t in self.guest.get("/api/home").json()["tours"]
            if t["id"] == self.t["id"]
        )
        self.assertEqual(limited["dates"], [event["first"]])
        self.assertEqual(
            self.manager.post(
                url, json=payload | {"version": visible["version"]}
            ).status_code,
            422,
        )
        self.manager.post(
            route + "/event", json=event | {"cancelled": True}
        ).raise_for_status()
        self.assertNotIn(
            self.t["id"], [t["id"] for t in self.guest.get("/api/home").json()["tours"]]
        )
        check = self.manager.get(route).json()
        self.assertEqual(check["names"][0]["preferred"], name["preferred"])
        self.assertEqual(check["issues"][0]["tour"], self.t["id"])
        self.assertEqual(len(check["reports"]), 1)
        self.assertEqual(check["reports"][0]["excerpt"], d["excerpt"])
        self.assertNotIn(d["note"], self.guest.get("/api/home").text)

    def test_editor_conflict(self):
        payload = {k: v for k, v in self.t.items() if k not in {"id", "slots"}}
        payload.update(active=True, featured=False)
        url = f"/api/admin/tours/{self.t['id']}"
        inconsistent = dict(
            description="Перелёт включён в цену тура.",
            includes="Перелёт оплачивается отдельно",
        )
        self.assertEqual(
            self.manager.post(url, json=payload | inconsistent).status_code, 422
        )
        self.assertEqual(self.guest.post(url, json=payload).status_code, 403)
        self.manager.post(
            url, json=payload | {"program": "Другая программа экскурсии"}
        ).raise_for_status()
        conflict = self.manager.post(url, json=payload)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(
            conflict.json()["current"]["program"], "Другая программа экскурсии"
        )

    def test_linked_dates(self):
        self.add_user(self.guest, "owner@example.org")
        tid = self.t["id"]
        first, second = self.t["dates"][:2]
        with storage.db(True) as c:
            c.execute(
                "UPDATE tours SET capacity=2,rates='{}',supplier='' WHERE id=?", (tid,)
            )
        path = f"/api/tours/{tid}/wait"

        def act(day, action):
            return (
                self.guest.post(
                    path,
                    json={
                        "action": action,
                        "departure": day,
                        "people": 1,
                        "linked": True,
                    },
                )
                .raise_for_status()
                .json()
            )

        for d in (first, second):
            self.assertTrue(act(d, "join")["linked"])
        self.guest.post(
            "/api/orders", json=self.payload(people=1, reserve=True)
        ).raise_for_status()
        self.assertIsNone(act(second, "status")["ticket"])
        self.assertEqual(act(second, "status")["stats"]["accepted"], 0)
        self.assertEqual(act(first, "status")["stats"]["accepted"], 1)

    def test_queue_race(self):
        self.add_user(self.guest, "owner@example.org")
        self.add_user(self.other, "other@example.org")
        tid = self.t["id"]
        with storage.db(True) as c:
            c.execute(
                "UPDATE tours SET capacity=1,rates='{}',supplier='' WHERE id=?", (tid,)
            )
        path = f"/api/tours/{tid}/wait"
        body = dict(action="join", departure=self.t["dates"][0], people=1)
        with ThreadPoolExecutor(2) as pool:
            both = list(
                pool.map(
                    lambda _: (
                        self.guest.post(path, json=body).raise_for_status().json()
                    ),
                    range(2),
                )
            )
        self.assertEqual(both[0], both[1])
        self.assertTrue(both[0]["until"])
        self.assertEqual(both[0]["position"], 1)

        def reserve(client):
            return client.post("/api/orders", json=self.payload(people=1, reserve=True))

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(reserve, [self.guest, self.other]))
        self.assertEqual(sorted(r.status_code for r in results), [200, 409])

    def test_queue_order(self):
        self.add_user(self.guest, "owner@example.org")
        self.add_user(self.other, "other@example.org")
        tid = self.t["id"]
        with storage.db(True) as c:
            c.execute(
                "UPDATE tours SET capacity=2,rates='{}',supplier='' WHERE id=?", (tid,)
            )
        path = f"/api/tours/{tid}/wait"

        def do(client, action="join", size=1):
            d = dict(action=action, departure=self.t["dates"][0], people=size)
            return client.post(path, json=d).raise_for_status().json()

        a = do(self.guest, size=3)
        self.assertEqual(a["missing"], 1)
        self.assertIsNone(a["until"])
        b = do(self.other)
        self.assertEqual(b["position"], 2)
        self.assertTrue(b["until"])
        self.assertEqual(do(self.guest, "yield")["position"], 2)
        with storage.db(True) as c:
            c.execute("UPDATE tours SET price=price+1000 WHERE id=?", (tid,))
        moved = do(self.guest, "status")
        self.assertEqual(moved["current"] - moved["previous"], 3000)
        with patch("waitlist.time.time", return_value=b["until"]):
            self.assertEqual(do(self.guest, "status")["position"], 1)
            self.assertIsNone(do(self.other, "status")["ticket"])
            self.assertEqual(do(self.other, "status")["stats"]["expired"], 1)
        self.assertIsNone(do(self.guest, "leave")["ticket"])

    def test_atomic_rental(self):
        code = self.confirmed()
        other = self.book(self.other, people=1)
        self.change(other, "confirmed").raise_for_status()
        kit = dict(
            tour=self.t["id"],
            name="Лыжи",
            pickup="Дом",
            dropoff="Спуск",
            fee=500,
            minimum=160,
            maximum=190,
            dry=60,
            parts=["Лыжи", "Палки"],
        )
        self.assertEqual(self.guest.post("/api/gear", json=kit).status_code, 403)
        number = (
            self.manager.post("/api/gear", json=kit).raise_for_status().json()["id"]
        )
        self.manager.post("/api/gear", json=kit | {"name": "Лыжи Б"}).raise_for_status()
        starts = int(
            datetime.fromisoformat(self.t["dates"][0] + "T10:00:00+00:00").timestamp()
        )
        slot = dict(gear=number, height=160, starts=starts, ends=starts + 7200)
        users = [
            (self.guest, f"/api/trip/{code}/gear"),
            (self.other, f"/api/trip/{other}/gear"),
        ]
        self.assertEqual(self.other.get(users[0][1]).status_code, 404)
        available = self.guest.get(users[0][1]).json()["kits"]
        self.assertEqual(
            len([x for x in available if x["minimum"] <= 160 <= x["maximum"]]), 2
        )
        self.assertEqual((available[0]["dropoff"], available[0]["fee"]), ("Спуск", 500))
        with ThreadPoolExecutor(2) as pool:
            res = list(pool.map(lambda pair: pair[0].post(pair[1], json=slot), users))
        self.assertEqual(sorted(r.status_code for r in res), [200, 409])
        i = [r.status_code for r in res].index(200)
        self.assertIn("Лыжи Б", res[1 - i].json()["detail"])
        client, path = users[i]
        key = res[i].json()["id"]
        self.assertEqual(client.post(path, json=slot).json(), {"id": key})
        next_slot = slot | dict(starts=starts + 10800, ends=starts + 14400)
        self.assertEqual(
            client.post(path, json=next_slot | {"starts": starts + 10799}).status_code,
            409,
        )
        client.post(path, json=next_slot).raise_for_status()
        self.assertEqual(
            client.post(
                path, json=slot | {"extend": key, "ends": starts + 7201}
            ).status_code,
            409,
        )
        inspect = f"/api/gear/{number}/inspection"
        self.manager.post(inspect, json={"damaged": True}).raise_for_status()
        late = slot | dict(starts=starts + 18000, ends=starts + 20000)
        self.assertEqual(client.post(path, json=late).status_code, 409)
        self.manager.post(inspect, json={"damaged": False}).raise_for_status()
        client.post(path, json=late).raise_for_status()
        issue = path + f"/{key}/issue"
        with patch("rental.datetime") as clock:
            clock.now.return_value = datetime.fromtimestamp(starts + 1, timezone.utc)
            self.assertEqual(
                self.manager.post(
                    issue, json={"parts": ["Лыжи"], "condition": ""}
                ).status_code,
                409,
            )
            self.manager.post(
                issue,
                json={
                    "parts": kit["parts"],
                    "condition": "Царапина",
                    "marks": ["Палки"],
                },
            ).raise_for_status()
        self.assertEqual(client.get(path).json()["rentals"][0]["issued"], "Царапина")
        endpoint = path + f"/{key}/return"
        for expected in (200, 409):
            self.assertEqual(
                self.manager.post(
                    endpoint, json={"condition": "Без новых повреждений"}
                ).status_code,
                expected,
            )
        r = client.get(path).json()["rentals"][0]
        self.assertEqual(
            (r["marks"], r["returned"]), (["Палки"], "Без новых повреждений")
        )
        storage.setup()


if __name__ == "__main__":
    unittest.main()
