from unittest.mock import patch, MagicMock
import os
import unittest
import api
import integrations
import finance
import storage


class Money(unittest.TestCase):
    login = api.TestTravel.login
    book = api.TestTravel.book
    change = api.TestTravel.change
    payload = api.TestTravel.payload

    def setUp(self):
        api.TestTravel.setUp(self)
        self.code = self.book()
        self.change(self.code, "confirmed")
        self.url = "/api/orders/" + self.code + "/payment"
        self.ref = "/api/admin/refund/" + self.code
        self.total = self.t["price"] * 2
        self.pay = dict(
            id="p1",
            amount={"value": str(self.total) + ".00", "currency": "RUB"},
            metadata={"booking": self.code},
            paid=False,
            status="pending",
            confirmation={"confirmation_url": "https://example.org"},
        )
        self.http = MagicMock()
        self.http.return_value.__enter__.return_value = self.http
        self.http.post.return_value.json.return_value = self.pay
        for p in [
            patch.dict(
                os.environ,
                YOO_SHOP_ID="test",
                YOO_SECRET="test",
                TRAVEL_ORIGIN="https://travel.example.org",
                YOO_RECEIPT_MODE="yookassa",
                YOO_VAT_CODE="1",
                YOO_PAYMENT_MODE="full_prepayment",
            ),
            patch.object(integrations, "DEMO", False),
            patch.object(api.server, "DEMO", False),
            patch.object(finance.httpx, "Client", self.http),
        ]:
            p.start()
            self.addCleanup(p.stop)

    def test_mango_pin_and_verify(self):
        with (
            patch.dict(
                os.environ,
                TRAVEL_PAYMENT_BACKEND="mango-demo",
                YOO_SHOP_ID="",
                YOO_SECRET="",
                MANGO_TRAVEL_TOKEN="A" * 40,
                MANGO_BANK_URL="https://bank.example.org",
            ),
            patch.object(integrations, "DEMO", True),
            patch.object(api.server, "DEMO", True),
        ):
            self.http.post.side_effect = TimeoutError()
            self.assertEqual(self.guest.post(self.url, json={}).status_code, 502)
            payload = self.http.post.call_args.kwargs["json"]
            self.assertEqual(payload["amount"], self.total * 100)
            self.assertEqual(set(payload), {"amount", "title", "external"})
            with (
                patch.dict(
                    os.environ,
                    TRAVEL_PAYMENT_BACKEND="yookassa",
                    YOO_SECRET="direct",
                    YOO_SHOP_ID="test",
                ),
                patch.object(integrations, "DEMO", False),
            ):
                self.assertEqual(self.guest.post(self.url, json={}).status_code, 409)
                self.assertEqual(self.http.post.call_count, 1)
            bill = dict(**payload, id="a" * 32, mode="demo", status="pending")
            self.http.post.side_effect = None
            self.http.post.return_value.json.return_value = bill
            self.assertEqual(
                self.guest.post(self.url, json={}).json()["status"], "pending"
            )
            self.assertEqual(self.http.post.call_args.kwargs["json"], payload)
            self.assertEqual(self.hook().status_code, 404)
            self.http.get.return_value.json.return_value = dict(
                bill, status="paid", amount=1
            )
            self.assertEqual(
                self.guest.post(self.url + "/check", json={}).status_code, 502
            )
            self.http.get.return_value.json.return_value = dict(bill, status="paid")
            self.assertTrue(
                self.guest.post(self.url + "/check", json={}).json()["paid"]
            )
            self.assertEqual(self.http.post.call_count, 2)

    def test_withdraw_requote(self):
        with (
            patch.dict(os.environ, TRAVEL_PAYMENT_BACKEND="mango-demo", YOO_SHOP_ID="",
                       YOO_SECRET="", MANGO_TRAVEL_TOKEN="A" * 40,
                       MANGO_BANK_URL="https://bank.example.org"),
            patch.object(integrations, "DEMO", True), patch.object(api.server, "DEMO", True),
        ):
            def create(*args, json, **kwargs):
                self.bill = dict(**json, id="a" * 32, mode="demo", status="pending")
                return MagicMock(**{"json.return_value": self.bill})
            self.http.post.side_effect = create
            self.guest.post(self.url, json={}).raise_for_status()
            path = f"/api/admin/orders/{self.code}/requote"
            state = lambda: self.guest.get("/api/mine").json()[0]
            version = state()["version"]
            action = lambda: self.manager.post(path, json={"version": version})
            self.assertEqual(self.guest.post(path, json={"version":version}).status_code, 403)
            self.assertEqual(self.manager.post(path, json={"version":1}).status_code, 409)
            self.assertEqual(self.http.post.call_count, 1)
            self.http.post.side_effect = TimeoutError()
            self.assertEqual(action().status_code, 409)
            self.assertEqual(self.guest.post(self.url, json={}).status_code, 409)
            self.http.post.side_effect = None
            for result in [dict(status="paid"),dict(status="cancelled",amount=1)]:
                self.http.post.return_value.json.return_value = self.bill | result
                self.assertEqual(action().status_code, 409)
            self.http.post.return_value.json.return_value = dict(self.bill, status="cancelled")
            action().raise_for_status()
            self.assertTrue(self.http.post.call_args.args[0].endswith("/withdraw"))
            self.assertEqual(self.guest.post(self.url, json={}).status_code, 409)
            self.assertEqual(action().status_code, 409)
            self.assertEqual(state()["requote"], 1)
            self.assertEqual(state()["total"], self.total)
            offer_path=f"/api/admin/orders/{self.code}/price"
            offer=self.manager.post(offer_path,json={"version":state()["version"],"amount":self.total-500,"reason":"скидка"}).raise_for_status().json()
            decision={"offer":offer["id"],"choice":"accept","version":offer["version"]}
            p=f"/api/orders/{self.code}/price"
            self.assertEqual(self.other.post(p,json=decision).status_code,403)
            self.assertEqual(self.guest.post(self.url,json={}).status_code,409)
            self.guest.post(p,json=decision).raise_for_status()
            self.assertEqual(self.guest.post(p,json=decision).status_code,409)
            self.assertEqual(state()["total"],self.total-500)
            self.assertFalse(state()["requote"])
            old=self.bill["external"]
            self.http.post.side_effect=create
            self.guest.post(self.url,json={}).raise_for_status()
            self.assertNotEqual(old,self.bill["external"])
            self.assertEqual(self.bill["amount"],(self.total-500)*100)

    def hook(self, pid="p1", event="payment.succeeded"):
        return self.other.post(
            "/api/yookassa",
            headers={"X-Mango": ""},
            json={
                "event": event,
                "object": {"id": pid, "paid": True, "status": "succeeded"},
            },
        )

    def order(self):
        with storage.db() as c:
            return dict(
                c.execute("SELECT * FROM orders WHERE code=?", (self.code,)).fetchone()
            )

    def complete(self):
        self.assertEqual(self.guest.post(self.url, json={}).status_code, 200)
        self.http.get.return_value.json.return_value = {
            **self.pay,
            "paid": True,
            "status": "succeeded",
            "receipt_registration": "succeeded",
        }
        self.assertEqual(self.hook().status_code, 200)
        self.assertEqual(self.order()["fiscal"], "succeeded")

    def test_hook(self):
        self.complete()
        receipt = self.http.post.call_args.kwargs["json"]["receipt"]
        self.assertEqual(receipt["items"][0]["amount"], self.pay["amount"])
        self.assertEqual(self.hook().status_code, 200)
        self.assertEqual(self.http.get.call_count, 1)
        self.assertEqual(self.http.post.call_count, 1)
        self.assertEqual(self.hook("other").status_code, 200)
        self.assertEqual(self.http.get.call_count, 1)
        self.assertEqual(
            self.guest.post(self.url, headers={"X-Mango": ""}, json={}).status_code, 403
        )

    def test_mismatch(self):
        self.guest.post(self.url, json={})
        for k, v in [
            ("id", "p2"),
            ("amount", {"value": "1.00", "currency": "RUB"}),
            ("metadata", {"booking": "other"}),
        ]:
            self.http.get.return_value.json.return_value = {
                **self.pay,
                "status": "succeeded",
                "paid": True,
                k: v,
            }
            self.assertEqual(self.hook().status_code, 502)
            self.assertFalse(self.order()["paid"])
        self.http.get.return_value.json.return_value = self.pay
        self.assertEqual(self.hook().status_code, 200)
        self.assertFalse(self.order()["paid"])
        self.http.get.return_value.json.return_value = {
            **self.pay,
            "status": "succeeded",
            "paid": True,
        }
        finance.poll()
        self.assertTrue(self.order()["paid"])

    def test_check_never_starts_payment(self):
        check = self.url + "/check"
        self.assertEqual(self.other.post(check, json={}).status_code, 403)
        self.assertEqual(self.guest.post(check, json={}).json()["status"], "inactive")
        self.http.post.assert_not_called()
        self.assertEqual(self.guest.post(self.url, json={}).status_code, 200)
        self.http.get.return_value.json.return_value = {
            **self.pay,
            "status": "canceled",
        }
        self.assertEqual(self.guest.post(check, json={}).json()["status"], "canceled")
        self.assertIsNone(self.order()["pay_key"])
        self.assertEqual(self.guest.post(check, json={}).json()["status"], "inactive")
        self.assertEqual(self.http.post.call_count, 1)
        self.assertEqual(self.http.get.call_count, 1)

    def test_unknown_check(self):
        self.http.post.side_effect = TimeoutError()
        self.assertEqual(self.guest.post(self.url, json={}).status_code, 502)
        key = self.order()["pay_key"]
        self.assertEqual(
            self.guest.post(self.url + "/check", json={}).json()["status"], "unknown"
        )
        self.assertEqual(self.http.post.call_count, 1)
        self.assertEqual(self.order()["pay_key"], key)

    def test_bad_receipt_config(self):
        for vat in ("0", "13", "²", "invalid"):
            with patch.dict(os.environ, YOO_VAT_CODE=vat):
                self.assertFalse(integrations.pay_ready())
                self.assertEqual(self.guest.post(self.url, json={}).status_code, 503)
        self.http.post.assert_not_called()

    def test_all_pending_rows_polled(self):
        # The first 50 transactions stay pending for several cycles.
        with storage.db(True) as c:
            fields = [
                r[1]
                for r in c.execute("PRAGMA table_info(orders)")
                if r[1] not in ("id", "code", "request_key", "payment")
            ]
            cols = ",".join(fields)
            for i in range(51):
                code = f"test-{i}"
                c.execute(
                    f"INSERT INTO orders(code,request_key,payment,{cols}) SELECT ?,?,?,{cols} FROM orders WHERE code=?",
                    (code, code, code, self.code),
                )
                c.execute(
                    "INSERT INTO refunds(key,code,amount,note,created,external,status) VALUES(?,?,1,'test',1,?,'pending')",
                    (code, code, code),
                )
        with (
            patch.object(finance, "reconcile") as pay,
            patch.object(finance, "reconcile_refund") as refund,
        ):
            finance.poll()
            self.assertEqual(pay.call_count, 50)
            self.assertEqual(refund.call_count, 50)
            finance.poll()
            self.assertEqual(
                len({call.args[0]["code"] for call in pay.call_args_list}), 51
            )
            self.assertEqual(len({call.args[0] for call in refund.call_args_list}), 51)
            finance.poll()
            self.assertGreater(pay.call_count, 51)
            self.assertGreater(refund.call_count, 51)

    def test_unknown(self):
        self.http.post.side_effect = TimeoutError()
        self.assertEqual(self.guest.post(self.url, json={}).status_code, 502)
        key = self.order()["pay_key"]
        self.assertEqual(self.guest.post(self.url, json={}).status_code, 502)
        self.assertEqual(
            self.http.post.call_args.kwargs["headers"]["Idempotence-Key"], key
        )
        with storage.db(True) as c:
            c.execute("UPDATE orders SET payment_started=1")
        self.assertEqual(self.guest.post(self.url, json={}).status_code, 409)
        self.assertEqual(self.http.post.call_count, 2)

    def test_partial_full(self):
        self.complete()
        first = dict(
            amount=1000, note="Изменение тарифа", version=self.order()["version"]
        )
        self.assertEqual(self.other.post(self.ref, json=first).status_code, 403)
        result = dict(
            payment_id="p1",
            id="r1",
            amount=dict(value="1000.00", currency="RUB"),
            status="pending",
        )
        self.http.post.return_value.json.return_value = result
        self.assertEqual(self.manager.post(self.ref, json=first).status_code, 200)
        self.assertEqual(self.manager.post(self.ref, json=first).status_code, 409)
        self.http.get.return_value.json.return_value = {**result, "status": "succeeded"}
        for _ in range(2):
            self.assertEqual(self.hook("r1", "refund.succeeded").status_code, 200)
        self.assertEqual(self.order()["refunded"], 1000)
        version = self.order()["version"]
        self.assertEqual(self.change(self.code, "cancelled", version).status_code, 409)
        self.assertEqual(
            self.manager.post(
                self.ref, json={**first, "amount": self.total, "version": version}
            ).status_code,
            409,
        )
        rest = self.total - 1000
        self.http.post.return_value.json.return_value = {
            **result,
            "id": "r2",
            "status": "succeeded",
            "amount": dict(value=f"{rest}.00", currency="RUB"),
        }
        self.assertEqual(
            self.manager.post(
                self.ref, json={**first, "amount": rest, "version": version}
            ).status_code,
            200,
        )
        self.assertEqual(self.order()["refunded"], self.total)
        self.assertEqual(
            self.change(self.code, "cancelled", self.order()["version"]).status_code,
            200,
        )

    def test_unknown_refund(self):
        self.complete()
        self.http.post.side_effect = TimeoutError()
        self.assertEqual(
            self.manager.post(
                self.ref,
                json=dict(version=self.order()["version"], note="Возврат", amount=300),
            ).status_code,
            502,
        )
        key = self.http.post.call_args.kwargs["headers"]["Idempotence-Key"]
        self.http.post.side_effect = None
        self.http.post.return_value.json.return_value = dict(
            id="r1",
            payment_id="p1",
            amount=dict(value="300.00", currency="RUB"),
            status="succeeded",
        )
        self.assertEqual(
            self.manager.post(self.ref + "/check", json={}).status_code, 200
        )
        self.assertEqual(
            self.http.post.call_args.kwargs["headers"]["Idempotence-Key"], key
        )
        self.assertEqual(self.order()["refunded"], 300)

    def test_unknown_provider_status(self):
        for bad in (
            {"status": "rejected"},
            {"id": "bad/id"},
            {"confirmation": {"confirmation_url": "https:"}},
        ):
            self.http.post.return_value.json.return_value = {**self.pay, **bad}
            self.assertEqual(self.guest.post(self.url, json={}).status_code, 502)
            self.assertIsNone(self.order()["payment"])
        self.assertEqual(
            len(
                {
                    x.kwargs["headers"]["Idempotence-Key"]
                    for x in self.http.post.call_args_list
                }
            ),
            1,
        )

    def test_late_payment_url_persisted(self):
        self.http.post.return_value.json.return_value = {**self.pay, "confirmation": {}}
        self.assertEqual(self.guest.post(self.url, json={}).status_code, 200)
        self.http.get.return_value.json.return_value = self.pay
        self.assertEqual(self.guest.post(self.url + "/check", json={}).status_code, 200)
        self.assertEqual(self.order()["pay_url"], "https://example.org")
        self.http.get.return_value.json.return_value = {**self.pay, "confirmation": {}}
        self.assertEqual(
            self.guest.post(self.url, json={}).json()["url"], "https://example.org"
        )
        self.assertEqual(self.http.post.call_count, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
