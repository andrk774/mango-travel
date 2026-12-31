"""A replacement total only after a verified withdrawal of the old demo bill."""

from typing import Literal

from fastapi import Request, HTTPException
from pydantic import Field, StrictInt
import finance
import storage
import integrations
import supply
import trip_options
import travel_service

SCHEMA = """
CREATE TABLE IF NOT EXISTS replacement_totals(
 id INTEGER PRIMARY KEY,code TEXT NOT NULL REFERENCES orders(code),version INTEGER NOT NULL,
 before INTEGER NOT NULL,after INTEGER NOT NULL,reason TEXT NOT NULL,comment TEXT NOT NULL,
 issuer INTEGER NOT NULL REFERENCES accounts,state TEXT NOT NULL,created INTEGER NOT NULL,
 decided INTEGER,UNIQUE(code,version));
"""


class NewPrice(supply.Exact):
    version: StrictInt
    amount: StrictInt = Field(gt=0, le=1000000)
    reason: Literal["дата", "тариф", "скидка", "другое"]
    comment: str = Field(default="", max_length=240)


class Reply(supply.Exact):
    version: StrictInt
    offer: StrictInt
    choice: Literal["accept", "decline"]


def available(c, o, version):
    code = o["code"]
    if (
        not storage.DEMO
        or integrations.backend() != "mango-demo"
        or not integrations.pay_ready()
        or o["version"] != version
        or o["state"] != "confirmed"
        or o["paid"]
        or o["payment"]
        or o["pay_key"]
        or o["supplier"]
        or trip_options.hold(c, code)
        or travel_service.net(c, o) != o["total"]
        or not c.execute(
            "SELECT 1 FROM metadata WHERE key=?", ("requote:" + code,)
        ).fetchone()
        or not c.execute(
            "SELECT 1 FROM metadata WHERE key=?", ("withdrawn:" + code,)
        ).fetchone()
        or c.execute(
            "SELECT 1 FROM trip_documents WHERE code=? UNION ALL SELECT 1 FROM trip_split WHERE code=?",
            (code, code),
        ).fetchone()
    ):
        raise HTTPException(
            409,
            "Нужен подтверждённый отзыв учебного счёта и заявка без взаиморасчётов.",
        )


def latest(c, code):
    row = c.execute(
        "SELECT id,version,before,after,reason,comment,state FROM replacement_totals WHERE code=? ORDER BY id DESC LIMIT 1",
        (code,),
    ).fetchone()
    return dict(row) if row else None


def register(app, staff_only, session, owner, get, now):
    @app.post("/api/admin/orders/{code}/price")
    def propose(code: str, request: Request, d: NewPrice):
        with storage.db(True) as c:
            uid = staff_only(request, c)
            o = get(c, "SELECT * FROM orders WHERE code=?", code)
            available(c, o, d.version)
            if d.amount == o["total"] or (d.reason == "другое" and not d.comment):
                raise HTTPException(
                    422, "Укажите изменённую цену и поясните нестандартную причину."
                )
            c.execute(
                "UPDATE replacement_totals SET state='superseded',decided=? WHERE code=? AND state='pending'",
                (now(), code),
            )
            c.execute(
                """INSERT INTO replacement_totals(code,version,before,after,reason,comment,issuer,state,created)
            VALUES(?,?,?,?,?,?,?,'pending',?)""",
                (
                    code,
                    d.version + 1,
                    o["total"],
                    d.amount,
                    d.reason,
                    d.comment,
                    uid,
                    now(),
                ),
            )
            c.execute(
                "UPDATE orders SET version=version+1,updated=? WHERE code=?",
                (now(), code),
            )
            finance.audit(c, code, f"Предложена цена {d.amount} ₽ · {d.reason}", uid)
            return latest(c, code)

    @app.post("/api/orders/{code}/price")
    def decide(code: str, request: Request, d: Reply):
        with storage.db(True) as c:
            actor = session(request, c)
            o = get(c, "SELECT * FROM orders WHERE code=?", code)
            if not owner(actor, o) or actor["role"] == "staff":
                raise HTTPException(403, "Решение доступно туристу.")
            available(c, o, d.version)
            offer = latest(c, code)
            if (
                not offer
                or offer["id"] != d.offer
                or offer["state"] != "pending"
                or offer["version"] != o["version"]
                or offer["before"] != o["total"]
            ):
                raise HTTPException(409, "Предложение изменилось.")
            accept = d.choice == "accept"
            c.execute(
                "UPDATE replacement_totals SET state=?,decided=? WHERE id=?",
                ("accepted" if accept else "declined", now(), offer["id"]),
            )
            c.execute(
                "UPDATE orders SET total=?,version=version+1,updated=? WHERE code=?",
                (offer["after"] if accept else o["total"], now(), code),
            )
            if accept:
                c.execute(
                    "DELETE FROM metadata WHERE key IN (?,?)",
                    ("requote:" + code, "withdrawn:" + code),
                )
            finance.audit(
                c,
                code,
                "Цена подтверждена туристом"
                if accept
                else "Турист отклонил новую цену",
                actor["user_id"],
            )
            return latest(c, code)
