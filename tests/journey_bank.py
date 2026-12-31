"""Cross-repository check. Route Travel's HTTP calls into a local Bank ASGI app."""

import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import httpx
from test_journey_ops import Journeys
import storage


def check(bank_root):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(bank_root / "tests"))
    # Travel was imported first. Each project owns its own compare module.
    travel_compare = sys.modules.pop("compare")
    from test_release import Lab

    trip = Journeys()
    bank = Lab()
    try:
        with patch.dict(sys.modules, compare=travel_compare):
            trip.setUp()
        bank.setUp()
        token = secrets.token_hex(24)
        os.environ.update(
            BANK_PARTNERS_JSON=json.dumps(
                [dict(token=token, owner="owner", partner="travel")]
            ),
            TRAVEL_PAYMENT_BACKEND="mango-demo",
            YOO_SECRET="",
            YOO_SHOP_ID="",
            MANGO_BANK_URL="https://shop.example.org",
            MANGO_TRAVEL_TOKEN=token,
        )
        with storage.db(True) as c:
            c.execute("UPDATE orders SET paid=1 WHERE code=?", (trip.code,))
            order = dict(
                c.execute("SELECT * FROM orders WHERE code=?", (trip.code,)).fetchone()
            )
        requests = []
        bills = []
        client = httpx.Client

        def bridge(req):
            assert req.url.host == "shop.example.org"
            assert req.url.path.startswith("/api/partner/orders")
            requests.append(req.method)
            res = bank.b.request(
                req.method,
                req.url.path,
                headers={
                    "Authorization": req.headers["Authorization"],
                    "Content-Type": "application/json",
                },
                content=req.content,
            )
            res.raise_for_status()
            bills.append(res.json())
            return httpx.Response(res.status_code, json=res.json())

        with patch.object(
            httpx,
            "Client",
            side_effect=lambda **kw: client(
                transport=httpx.MockTransport(bridge), **kw
            ),
        ):
            bill = trip.send("transfer", price=320, settled=False)
            checkout = trip.path + trip.code + "/transfer/" + str(bill["rev"])
            call = lambda: (
                trip.guest.post(checkout, json={}).raise_for_status().json()["state"]
            )
            assert call() == "pending"
            assert bills[0]["amount"] == 32000
            assert bills[0]["title"] == "Mango Travel · учебный трансфер"
            bank.post(bank.a, "bills/" + bills[0]["id"] + "/simulate", result="paid")
            assert call() == "succeeded"
            assert call() == "succeeded"
            assert requests == ["POST", "GET"]
            assert bills[0]["id"] == bills[1]["id"]
        with storage.db() as c:
            assert (
                dict(
                    c.execute(
                        "SELECT * FROM orders WHERE code=?", (trip.code,)
                    ).fetchone()
                )
                == order
            )
        print(
            "PASS Mango Travel optional transfer → Mango Bank sandbox → Travel reconciliation"
        )
    finally:
        bank.doCleanups()
        trip.doCleanups()


if __name__ == "__main__":
    with (
        tempfile.TemporaryDirectory() as temp,
        patch.dict(
            os.environ, BANK_HOME=temp, PAYMENT_MODE="offline", ENABLE_LIVE_PAYMENTS="0"
        ),
    ):
        check(Path(sys.argv[1]).resolve(strict=True))
