"""Departure data and isolated supplier tests. No calls to external providers."""

import os
import io
import wave
import shutil
import secrets
import time
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import api
from pydantic import ValidationError

import storage
import supply


class Briefing(unittest.TestCase):
    login = api.TestTravel.login
    payload = api.TestTravel.payload
    book = api.TestTravel.book

    def setUp(self):
        api.TestTravel.setUp(self)
        self.assertEqual(self.other.get("/api/brief").status_code, 401)
        for i, who in enumerate((self.guest, self.other)):
            who.post(
                "/api/auth",
                json={
                    "register": True,
                    "email": f"tour{i}@example.org",
                    "password": secrets.token_hex(12),
                },
            ).raise_for_status()
        self.tid = self.t["id"]
        self.day = self.t["dates"][0]
        self.path = f"/api/brief/{self.tid}/{self.day}"
        self.post = self.path.replace("/api/", "/api/admin/")
        self.media = storage.IMAGES[0]
        self.now = date.today().isoformat()
        self.doc = {
            "rev": 0,
            "source": "Тест",
            "checked": self.now,
            "zone": "Europe/Moscow",
            "depart": "19:30",
            "days": [{"day": 1, "title": "Водопад"}],
            "contract": "STAFFONLY",
            "rooms": 5,
            "twin": 1,
            "pictures": [
                {
                    "day": 1,
                    "media": self.media,
                    "alt": "Лестница",
                    "season": "лето",
                    "kind": "маршрут",
                }
            ],
        }

    def row(self, user):
        return next(
            r
            for r in user.get("/api/brief").raise_for_status().json()["results"]
            if r["id"] == self.tid and r["day"] == self.day
        )

    def test_release_board(self):
        from datetime import datetime, UTC

        t = datetime.now(UTC) + timedelta(hours=23)
        self.manager.post(
            self.post, json=self.doc | dict(release=t.isoformat())
        ).raise_for_status()
        self.assertEqual(
            self.manager.get("/api/admin").json()["returning"][0]["rooms"], 5
        )
        self.assertNotIn("returning", self.guest.get("/api/home").json())
        self.manager.post(
            self.post,
            json=self.doc | dict(rev=1, release=(t + timedelta(days=1)).isoformat()),
        ).raise_for_status()
        self.assertEqual(self.manager.get("/api/admin").json()["returning"], [])

    def test_inbox(self):
        import briefing
        from datetime import datetime
        from zoneinfo import ZoneInfo

        post = lambda d: self.manager.post(self.post, json=d).raise_for_status()
        self.doc["days"][0].update(first="Сбор на площади", bring="Зонт")
        self.doc.update(checkout="11:00", transfer="Автобус")
        post(self.doc)
        cfg = dict(
            people=2,
            watch=True,
            quiet="08:00",
            browser="программа",
            landingZone="Europe/London",
        )
        self.assertEqual(
            self.guest.post(
                self.path, json=cfg | dict(landingZone="wrong")
            ).status_code,
            422,
        )
        self.guest.post(self.path, json=cfg).raise_for_status()
        get = lambda who: who.get("/api/brief/inbox").raise_for_status().json()
        post(self.doc | dict(rev=1, depart="15:00"))
        post(self.doc | dict(rev=2, depart="18:00"))
        self.assertEqual(get(self.other), [])

        def tick(day, hour):
            stamp = datetime.fromisoformat(self.day).replace(
                tzinfo=ZoneInfo("Europe/Moscow"), hour=hour
            ) + timedelta(days=day)
            with storage.db(True) as c:
                briefing.sync_queue(c, stamp=stamp.timestamp())
            return {x["kind"]: x for x in get(self.guest)}

        a = tick(0, 7)
        self.assertIn("18:00", a["рейс"]["body"])
        self.assertNotIn("15:00", str(a))
        self.assertIn("Сбор на площади · Зонт", a["утро"]["body"])
        self.assertFalse(a["утро"]["browser"])
        a = tick(0, 12)
        self.assertTrue(a["утро"]["browser"])
        self.assertFalse(a["рейс"]["browser"])
        self.assertIn(
            "11:00 · Автобус", tick(self.t["nights"] - 1, 19)["вечер"]["body"]
        )
        self.guest.post(self.path, json=cfg | dict(remove=True)).raise_for_status()
        self.assertEqual(get(self.guest), [])

    def test_validation_media_rights_and_scope(self):
        self.assertEqual(self.other.post(self.post, json=self.doc).status_code, 403)
        for change in [
            {"twin": 6},
            {"days": [{"day": 1, "title": "test", "bus": 23, "free": 6}]},
            {"zone": "../root"},
            {"days": [{"day": 1, "title": "x", "parallel": "Test"}]},
            {"pictures": [{**self.doc["pictures"][0], "media": "unknown"}]},
        ]:
            self.assertEqual(
                self.manager.post(self.post, json={**self.doc, **change}).status_code,
                422,
                change,
            )
        self.manager.post(self.post, json=self.doc).raise_for_status()
        self.assertEqual(self.manager.post(self.post, json=self.doc).status_code, 409)
        self.assertNotIn("STAFFONLY", self.guest.get("/api/brief").text)
        self.assertEqual(self.row(self.manager)["doc"]["rooms"], 5)
        route = "/api/brief-thumb/" + self.media
        self.assertEqual(self.guest.get(route).headers["content-type"], "image/webp")
        with patch("travel_service.restricted_photos", return_value={self.media}):
            self.assertEqual(self.row(self.guest)["doc"]["pictures"], [])
            self.assertIn("svg", self.guest.get(route).headers["content-type"])

    def test_observations_private_and_ack(self):
        self.manager.post(self.post, json=self.doc).raise_for_status()

        def set_cap(n):
            with storage.db(True) as c:
                c.execute(
                    "UPDATE tours SET capacity=?,rates='{}' WHERE id=?", (n, self.tid)
                )

        set_cap(1)
        record = {
            "watch": True,
            "people": 3,
            "browser": "рейс",
            "quiet": "08:00",
            "journal": {"1": "SECRET"},
            "note": "SECRET",
            "photos": [self.media],
        }
        self.guest.post(self.path, json=record).raise_for_status()
        self.assertNotIn("SECRET", self.manager.get("/api/brief").text)
        self.assertNotIn("SECRET", self.other.get("/api/brief").text)
        self.assertEqual(self.row(self.guest)["details"]["journal"], {"1": "SECRET"})
        set_cap(2)
        self.assertFalse(self.row(self.guest)["alerts"])
        set_cap(3)
        for rev, hour in [(1, "21:00"), (2, "22:00")]:
            self.manager.post(
                self.post,
                json={
                    **self.doc,
                    "rev": rev,
                    "depart": hour,
                    "days": [
                        {
                            "day": 1,
                            "title": "Музей",
                            "replacement": "Галерея",
                            "address": "Садовая",
                            "when": "13:45",
                        }
                    ],
                },
            ).raise_for_status()
        alerts = {x["kind"]: x["text"] for x in self.row(self.guest)["alerts"]}
        self.assertEqual(set(alerts), {"места", "рейс", "программа"})
        self.assertNotIn("21:00", alerts["рейс"])
        self.assertIn("22:00", alerts["рейс"])
        for text in ["Садовая", "13:45", "Музей", "Водопад"]:
            self.assertIn(text, alerts["программа"])
        self.guest.post(
            self.path, json={**record, "acknowledge": True}
        ).raise_for_status()
        self.assertFalse(self.row(self.guest)["alerts"])
        self.guest.post(self.path, json={**record, "remove": True}).raise_for_status()
        self.assertEqual(self.row(self.guest)["details"], {})

    def test_family_request_owner_and_revision(self):
        code = self.book()
        path = "/api/ride/" + code
        body = {"rev": 0, "infant": 1, "child": 0, "booster": 1, "adjacent": True}
        self.assertEqual(self.other.post(path, json=body).status_code, 404)
        self.assertEqual(
            self.guest.post(path, json={**body, "child": 1}).status_code, 422
        )
        self.guest.post(path, json=body).raise_for_status()

        def status():
            return self.guest.get("/api/brief").json()["bookings"][0]["state"]

        self.assertEqual(status(), "запрошено")
        action = "/api/admin/ride/" + code
        d = {"rev": 1, "state": "подтверждено"}
        self.assertEqual(self.guest.post(action, json=d).status_code, 403)
        self.manager.post(action, json=d).raise_for_status()
        self.assertEqual(status(), "подтверждено")
        self.guest.post(path, json={**body, "rev": 2, "infant": 0}).raise_for_status()
        self.assertEqual(self.manager.post(action, json=d).status_code, 409)
        self.assertEqual(status(), "запрошено")

    def test_full_diff_partial_and_unbound(self):
        endpoint = "/api/admin/feed"
        with storage.db(True) as c:
            for i in [1, 2, 3]:
                c.execute(
                    "UPDATE tours SET supplier='X',feed_key=?,synced_at=? WHERE id=?",
                    (f"K{i}", int(time.time()) - 30, i),
                )
        rates = {
            (date.today() + timedelta(days=i)).isoformat(): {
                "price": 15000,
                "capacity": 4,
            }
            for i in range(148)
        }
        payload = {
            "currency": "RUB",
            "partial": True,
            "generated_at": int(time.time()),
            "offers": [{"key": key, "rates": rates} for key in ["K1", "unknown"]],
        }

        def preview(full=""):
            return (
                self.manager.post(endpoint + "/preview" + full, json=payload)
                .raise_for_status()
                .json()
            )

        self.assertEqual(preview()["remap"], [{"row": 2, "key": "unknown"}])
        payload["offers"][1]["key"] = "K2"
        sample = preview()
        self.assertEqual(len(sample["changes"]), 250)
        full = preview("?full=true")
        self.assertEqual(len(full["changes"]), full["changed"])
        self.assertEqual(full["token"], sample["token"])
        self.assertFalse(full["missing"])
        self.manager.post(
            endpoint + "?revision=" + full["token"], json=payload
        ).raise_for_status()
        with storage.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM price_observations").fetchone()[0], 0
            )

    def test_narration_and_stale_audio(self):
        self.manager.post(self.post, json=self.doc).raise_for_status()
        url = self.path + "/audio/1?rev=1"
        self.assertEqual(self.row(self.guest)["narration"]["1"], "Водопад")
        self.assertEqual(self.guest.get(url.replace("rev=1", "rev=2")).status_code, 409)
        self.assertEqual(
            self.guest.get(url.replace("audio/1", "audio/2")).status_code, 404
        )
        with patch("briefing.subprocess.run", side_effect=OSError):
            self.assertEqual(self.guest.get(url).status_code, 503)
        if shutil.which("espeak-ng"):
            data = self.guest.get(url).raise_for_status().content
            with wave.open(io.BytesIO(data)) as audio:
                pcm = audio.readframes(audio.getnframes())
                self.assertEqual(len(pcm), audio.getnframes() * 2)
                self.assertTrue(any(pcm))
        self.doc["days"][0].update(transcript="Шум воды")
        self.manager.post(self.post, json=self.doc | dict(rev=1)).raise_for_status()
        self.assertEqual(self.row(self.guest)["narration"]["1"], "Шум воды")
        self.assertEqual(self.guest.get(url).status_code, 409)

    def test_supplier_page_request(self):
        q = {
            "country": 1,
            "origin": 2,
            "start": date.today(),
            "nights": 4,
            "adults": 2,
            "ages": [5, 9],
        }
        with self.assertRaises(ValidationError):
            supply.SamoQuery(**q, page=101)
        with (
            patch.dict(
                os.environ,
                {"SAMO_TOKEN": "local", "SAMO_API_URL": "https://example.invalid"},
            ),
            patch.object(
                supply, "load_json", return_value={"SearchTour_PRICES": [{"id": 123}]}
            ) as stub,
        ):
            self.assertEqual(
                supply._samo_prices(supply.SamoQuery(**q, page=3))[0]["id"], "123"
            )
        args = stub.call_args.kwargs["params"]
        self.assertEqual(
            (args["PRICEPAGE"], args["ADULT"], args["AGES"]), (3, 2, "5,9")
        )


if __name__ == "__main__":
    unittest.main()
