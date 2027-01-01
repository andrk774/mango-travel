import secrets
import unittest
from datetime import date, timedelta

import api

import storage

PATH = "/api/admin/agencies/"
STAMP = (date.today() + timedelta(days=40)).isoformat()
TERMS = {
    "id": "company",
    "title": "Маршрут",
    "contact": "стойка",
    "brand": "М",
    "discount": 0,
    "fee": 5,
    "minimum": 8200,
    "until": STAMP,
}
QUOTE = {
    "ref": "V1",
    "delegation": "group",
    "agreement": TERMS,
    "guests": 5,
    "valid": STAMP,
    "services": [
        {"title": "Сбор", "amount": 100, "cost": 50, "fixed": False, "eligible": False},
        {
            "title": "Экскурсия",
            "amount": 8000,
            "cost": 5000,
            "fixed": True,
            "eligible": True,
        },
    ],
}


class AgencyVersions(unittest.TestCase):
    login = api.TestTravel.login
    book = api.TestTravel.book
    payload = api.TestTravel.payload

    def setUp(self):
        api.TestTravel.setUp(self)
        password = secrets.token_hex(12)
        storage.staff("agent@example.org", password)
        self.other.post(
            "/api/auth", json={"email": "agent@example.org", "password": password}
        ).raise_for_status()
        self.manager.post(PATH + "terms", json=TERMS).raise_for_status()

    def test_archive_and_recheck(self):
        self.assertEqual(self.other.get(PATH + "terms/company").json(), TERMS)
        self.assertEqual(self.guest.get(PATH + "terms/company").status_code, 403)
        self.assertEqual(self.guest.post(PATH + "quotes", json=QUOTE).status_code, 403)
        self.assertEqual(
            self.other.post(PATH + "quotes", json=QUOTE).json()["kopecks"], 850000
        )
        small = QUOTE | {"guests": 1}
        self.assertEqual(self.other.post(PATH + "quotes", json=small).status_code, 409)
        new = small | {"ref": "V2"}
        self.assertEqual(
            self.other.post(PATH + "quotes", json=new).json()["status"], "review"
        )
        self.assertEqual(self.other.get(PATH + "quotes/V1").json()["data"], QUOTE)
        self.assertEqual(self.guest.get(PATH + "quotes/V1").status_code, 403)
        self.assertEqual(
            self.other.post(PATH + "terms", json=TERMS | {"minimum": 0}).status_code,
            403,
        )
        decision = {"ref": "V2", "action": "approve"}
        confirm = {"ref": "V2", "action": "confirm"}
        self.assertEqual(
            self.other.post(PATH + "review", json=decision).status_code, 403
        )
        self.assertEqual(
            self.other.post(PATH + "review", json=confirm).status_code, 409
        )
        self.manager.post(PATH + "review", json=decision).raise_for_status()
        self.other.post(PATH + "review", json=confirm).raise_for_status()
        self.manager.post(
            PATH + "terms", json=TERMS | {"until": "2020-01-01"}
        ).raise_for_status()
        self.assertEqual(self.other.get(PATH + "quotes/V1").json()["kopecks"], 850000)
        self.assertEqual(
            self.other.post(PATH + "review", json=confirm | {"ref": "V1"}).status_code,
            409,
        )

    def test_batch(self):
        for i in range(9):
            ref = f"X{i}"
            self.other.post(
                PATH + "quotes", json=QUOTE | {"ref": ref}
            ).raise_for_status()
            self.manager.post(
                PATH + "review",
                json={"ref": ref, "action": "approve" if i < 7 else "dispute"},
            ).raise_for_status()
        result = self.manager.get(PATH + "review/group").json()
        self.assertEqual(len(result["agreed"]), 7)
        self.assertEqual(result["disputed"], ["X7", "X8"])
        self.assertEqual(self.guest.get(PATH + "review/group").status_code, 403)

    def test_rule_snapshot(self):
        rule = {
            "city": "A",
            "type": "Гостевой",
            "start": "2027-01-01",
            "end": "2027-12-31",
            "amount": 100,
            "currency": "RUB",
            "max": 7,
            "source": "Справочник",
            "checked": "2027-01-01",
            "priority": 1,
        }
        stay = {
            "city": "A",
            "hotel": "Б",
            "type": "Гостевой",
            "start": "2027-01-02",
            "end": "2027-01-04",
            "actual": "2027-01-04",
            "included": False,
            "exempt": "Нет",
            "reception": 200,
        }
        data = {"ref": "R1", "rules": [rule], "stays": [stay]}
        self.other.post(PATH + "taxes", json=data).raise_for_status()
        self.assertEqual(
            self.other.post(
                PATH + "taxes", json=data | {"rules": [rule | {"amount": 200}]}
            ).status_code,
            409,
        )
        self.assertEqual(self.other.get(PATH + "taxes/R1").json(), data)
        self.assertEqual(self.guest.get(PATH + "taxes/R1").status_code, 403)

    def test_outcome(self):
        for i, reason in enumerate([{}, {"outcome": "Цена"}]):
            code = self.book(name="Анна" + str(i))
            self.manager.post(
                f"/api/orders/{code}/change",
                json=reason | {"version": 1, "state": "cancelled"},
            ).raise_for_status()
        self.assertEqual(
            self.manager.get(PATH + "outcomes").json(), {"Без причины": 1, "Цена": 1}
        )
        self.assertEqual(self.guest.get(PATH + "outcomes").status_code, 403)
