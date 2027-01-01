"""Booking-scoped messages and travel details. Never expose private stops to a group."""

import json
import secrets
from datetime import date
from time import time
from typing import Literal


from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from storage import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS trip_dialog(
 id INTEGER PRIMARY KEY AUTOINCREMENT, oid INTEGER NOT NULL REFERENCES orders, sender INTEGER NOT NULL REFERENCES accounts,
 role TEXT NOT NULL, kind TEXT NOT NULL, original TEXT NOT NULL, body TEXT NOT NULL,
 token TEXT NOT NULL, parent INTEGER REFERENCES trip_dialog, created INTEGER NOT NULL, edited INTEGER,
 UNIQUE(sender,token));
CREATE INDEX IF NOT EXISTS dialog_trip ON trip_dialog(oid,id);
CREATE TABLE IF NOT EXISTS trip_logistics(
 oid INTEGER PRIMARY KEY REFERENCES orders, room INTEGER NOT NULL, parking INTEGER NOT NULL,
 pickup TEXT NOT NULL, port TEXT NOT NULL, dock_ready INTEGER NOT NULL, revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS trip_walk(
 oid INTEGER PRIMARY KEY REFERENCES orders, data TEXT NOT NULL, revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS trip_meals(
 id INTEGER PRIMARY KEY AUTOINCREMENT, oid INTEGER NOT NULL REFERENCES orders,
 day INTEGER NOT NULL, meal TEXT NOT NULL, person INTEGER NOT NULL,
 used INTEGER, issued_by INTEGER REFERENCES accounts,
 UNIQUE(oid,day,meal,person));
CREATE TABLE IF NOT EXISTS trip_broadcast(
 mid INTEGER PRIMARY KEY REFERENCES trip_dialog ON DELETE CASCADE, batch TEXT NOT NULL,
 base INTEGER NOT NULL REFERENCES orders);
CREATE INDEX IF NOT EXISTS trip_audience ON trip_broadcast(batch);
CREATE TRIGGER IF NOT EXISTS trip_plan_ended AFTER UPDATE OF state ON orders
 WHEN NEW.state='cancelled' BEGIN
   DELETE FROM trip_walk WHERE oid=NEW.id;
   DELETE FROM trip_meals WHERE oid=NEW.id;
 END;
CREATE TRIGGER IF NOT EXISTS dialog_ended AFTER UPDATE OF state ON orders
 WHEN NEW.state='cancelled' BEGIN
   DELETE FROM trip_logistics WHERE oid=NEW.id;
   DELETE FROM trip_dialog WHERE oid=NEW.id;
 END;
"""


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)


class Marker(Strict):
    label: str = Field(min_length=1, max_length=48, pattern=r"^[^\x00-\x1f]+$")
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Walk(Strict):
    points: list[Marker] = Field(min_length=2, max_length=20)
    revision: int = Field(ge=0, le=2**31 - 1)


class Meal(Strict):
    day: int = Field(ge=1, le=91)
    meal: Literal["Завтрак", "Обед", "Ужин"]


class Broadcast(Strict):
    token: str = Field(pattern=r"^[0-9a-f]{32}$")
    body: str = Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f]+$")


class Logistics(Strict):
    room: StrictBool
    parking: StrictBool
    pickup: str = Field(max_length=160, pattern=r"^[^\x00-\x1f]*$")
    port: str = Field(max_length=80, pattern=r"^[^\x00-\x1f]*$")
    dock_ready: StrictBool
    revision: int = Field(ge=0, le=2**31 - 1)


class Message(Strict):
    token: str = Field(pattern=r"^[0-9a-f]{32}$")
    kind: Literal["notice", "question", "answer", "decision", "agree", "decline"]
    body: str = Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f]+$")
    parent: int | None = Field(default=None, ge=1, le=2**53 - 1)


class Correction(Strict):
    body: str = Field(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f]+$")


def details(c, oid):
    row = c.execute(
        "SELECT room,parking,pickup,port,dock_ready,revision FROM trip_logistics WHERE oid=?",
        (oid,),
    ).fetchone()
    return dict(row) if row else None


def register(app, session, owner, limit):
    from travel_service import confirmed, require, row

    def access(request, c, oid, allow_guide=False):
        s = session(request, c)
        require(0 < oid < 2**53 and s["role"] in ("client", "staff"))
        o = row(c, "SELECT * FROM orders WHERE id=?", oid)
        role = "staff" if s["role"] == "staff" else "client" if owner(s, o) else "guide"
        if role == "guide":
            require(
                allow_guide
                and o["start"] >= date.today().isoformat()
                and c.execute(
                    "SELECT 1 FROM trip_meeting WHERE contact=? AND tour=? AND departure=?",
                    (s["user_id"], o["tour_id"], o["start"]),
                ).fetchone()
            )
        confirmed(o)
        return s["user_id"], role

    @app.post("/api/trip/dialog/{oid}/logistics")
    def set_details(oid: int, d: Logistics, request: Request):
        with db(True) as c:
            _, role = access(request, c, oid)
            require(role == "staff")
            prior = details(c, oid)
            require(
                d.revision == (prior or {}).get("revision", 0),
                "Сведения изменились. Обновите поездку.",
                409,
            )
            changed = bool(prior and prior["port"] != d.port)
            ready = bool(d.port and d.dock_ready and not changed)
            c.execute(
                """INSERT OR REPLACE INTO trip_logistics VALUES(?,?,?,?,?,?,?)""",
                (oid, d.room, d.parking, d.pickup, d.port, ready, d.revision + 1),
            )
            # Invalidate a voucher concurrently being generated.
            c.execute(
                "UPDATE orders SET version=version+1,updated=? WHERE id=?",
                (int(time()), oid),
            )
            return details(c, oid)

    @app.post("/api/trip/dialog/{oid}/walk")
    def walk(oid: int, d: Walk, request: Request):
        with db(True) as c:
            require(access(request, c, oid)[1] == "staff")
            cur = c.execute(
                "SELECT revision FROM trip_walk WHERE oid=?", (oid,)
            ).fetchone()
            require((cur[0] if cur else 0) == d.revision, "Схема уже изменилась", 409)
            require(
                len({(p.lat, p.lon) for p in d.points}) > 1,
                "Укажите разные ориентиры.",
                422,
            )
            c.execute(
                "INSERT OR REPLACE INTO trip_walk VALUES(?,?,?)",
                (oid, json.dumps([p.model_dump() for p in d.points]), d.revision + 1),
            )
            return {"revision": d.revision + 1}

    @app.post("/api/trip/dialog/{oid}/meals")
    def coupons(oid: int, d: Meal, request: Request):
        with db(True) as c:
            require(access(request, c, oid)[1] == "staff")
            o = row(c, "SELECT people,nights FROM orders WHERE id=?", oid)
            require(
                d.day <= o["nights"] + 1, "Номер дня выходит за рамки поездки.", 422
            )
            for i in range(1, o["people"] + 1):
                c.execute(
                    "INSERT OR IGNORE INTO trip_meals(oid,day,meal,person) VALUES(?,?,?,?)",
                    (oid, d.day, d.meal, i),
                )
            return {"people": o["people"]}

    @app.post("/api/trip/dialog/{oid}/redeem/{item}")
    def redeem(oid: int, item: int, request: Request):
        with db(True) as c:
            actor, role = access(request, c, oid)
            require(role == "staff" and 0 < item < 2**53)
            c.execute(
                "UPDATE trip_meals SET used=?,issued_by=? WHERE oid=? AND id=? AND used IS NULL",
                (int(time()), actor, oid, item),
            )
            return dict(
                row(c, "SELECT id,used FROM trip_meals WHERE oid=? AND id=?", oid, item)
            )

    @app.post("/api/trip/dialog/{oid}/broadcast")
    def notify_group(oid: int, d: Broadcast, request: Request):
        limit(request, "trip_group", 30, 60)
        with db(True) as c:
            actor, role = access(request, c, oid)
            require(role == "staff")
            old = c.execute(
                "SELECT x.base,m.original FROM trip_dialog m LEFT JOIN trip_broadcast x ON m.id=x.mid WHERE sender=? AND token=?",
                (actor, d.token),
            ).fetchone()
            if old:
                require(
                    old["base"] == oid and old["original"] == d.body,
                    "Ключ уже использован",
                    409,
                )
                return {"ok": True}
            batch = secrets.token_hex(16)
            bookings = c.execute(
                """SELECT a.id FROM orders a JOIN orders b ON a.tour_id=b.tour_id AND a.start=b.start
              WHERE b.id=? AND a.state='confirmed' AND (a.user_id IS NOT NULL OR a.guest IS NOT NULL)""",
                (oid,),
            ).fetchall()
            require(any(r[0] == oid for r in bookings), "Нет получателя", 409)
            for (identity,) in bookings:
                record = c.execute(
                    """INSERT INTO trip_dialog(oid,sender,role,kind,original,body,token,created)
                 VALUES(?,?,'staff','decision',?,?,?,?)""",
                    (
                        identity,
                        actor,
                        d.body,
                        d.body,
                        d.token if identity == oid else secrets.token_hex(16),
                        int(time()),
                    ),
                )
                c.execute(
                    "INSERT INTO trip_broadcast VALUES(?,?,?)",
                    (record.lastrowid, batch, oid),
                )
            return {"ok": True}

    @app.get("/api/trip/dialog/{oid}")
    def messages(oid: int, request: Request):
        with db() as c:
            uid, role = access(request, c, oid)
            rows = [
                dict(r)
                for r in c.execute(
                    """SELECT id,role,kind,body,created,edited,parent,sender=? mine FROM trip_dialog
                WHERE oid=? ORDER BY id""",
                    (uid, oid),
                )
            ]
            walk = c.execute("SELECT * FROM trip_walk WHERE oid=?", (oid,)).fetchone()
            meals = [
                dict(r)
                for r in c.execute(
                    "SELECT id,day,meal,person,used FROM trip_meals WHERE oid=? ORDER BY day,id",
                    (oid,),
                )
            ]
            if role == "staff":
                for m in rows:
                    if m["kind"] != "decision":
                        continue
                    agg = c.execute(
                        """SELECT count(*) AS total,count(CASE WHEN r.kind='agree' THEN 1 END) AS yes,
                    count(CASE WHEN r.kind='decline' THEN 1 END) AS no FROM trip_broadcast b
                    LEFT JOIN trip_dialog r ON r.parent=b.mid AND r.kind IN ('agree','decline')
                    WHERE b.batch=(SELECT batch FROM trip_broadcast WHERE mid=?)""",
                        (m["id"],),
                    ).fetchone()
                    if agg["total"]:
                        m["votes"] = dict(agg)
            return dict(
                messages=rows,
                logistics=details(c, oid),
                staff=role == "staff",
                meals=meals,
                walk={"revision": walk["revision"], "points": json.loads(walk["data"])}
                if walk
                else None,
            )

    @app.post("/api/trip/dialog/{oid}")
    def send(oid: int, d: Message, request: Request):
        limit(request, "dialog", 90, 60)
        with db(True) as c:
            uid, role = access(request, c, oid, True)
            require(role != "guide" or (d.kind == "notice" and d.parent is None))
            require(d.kind != "decision" or role == "staff")
            require(
                (d.parent is None) == (d.kind in {"notice", "question", "decision"}),
                "Проверьте адресат ответа.",
                422,
            )
            existing = c.execute(
                "SELECT * FROM trip_dialog WHERE sender=? AND token=?", (uid, d.token)
            ).fetchone()
            if existing:
                require(
                    existing["oid"] == oid
                    and existing["kind"] == d.kind
                    and existing["parent"] == d.parent
                    and existing["original"] == d.body,
                    "Повторная отправка отличается от первой.",
                    409,
                )
                return {"id": existing["id"]}
            if d.parent:
                parent = row(
                    c, "SELECT * FROM trip_dialog WHERE oid=? AND id=?", oid, d.parent
                )
                if d.kind in {"agree", "decline"}:
                    require(role == "client" and parent["kind"] == "decision")
                    require(
                        not c.execute(
                            "SELECT 1 FROM trip_dialog WHERE parent=? AND kind IN ('agree','decline')",
                            (d.parent,),
                        ).fetchone(),
                        "Ответ на это решение уже принят.",
                        409,
                    )
            record = c.execute(
                """INSERT INTO trip_dialog(oid,sender,role,kind,original,body,token,parent,created)
                 VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    oid,
                    uid,
                    role,
                    d.kind,
                    d.body,
                    d.body,
                    d.token,
                    d.parent,
                    int(time()),
                ),
            )
            return {"id": record.lastrowid}

    @app.post("/api/trip/dialog/{oid}/{item}/correct")
    def correct(oid: int, item: int, d: Correction, request: Request):
        with db(True) as c:
            uid, role = access(request, c, oid)
            require(role == "staff" and 0 < item < 2**53)
            changed = c.execute(
                """UPDATE trip_dialog SET body=?,edited=? WHERE oid=? AND id=? AND sender=?
                    AND kind='notice' AND edited IS NULL""",
                (d.body, int(time()), oid, item, uid),
            )
            require(
                changed.rowcount,
                "Исправление недоступно. Опубликуйте новое сообщение.",
                409,
            )
            return {"ok": True}
