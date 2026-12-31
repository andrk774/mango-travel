"""Opt-in, single-order, private bot access. Never return itinerary files or contacts."""

import hashlib
import json
import os
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from storage import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS trip_guides(oid INTEGER PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE,
    rev INTEGER, tips TEXT, hotel INTEGER REFERENCES accounts(id), transfer INTEGER REFERENCES accounts(id));
CREATE TABLE IF NOT EXISTS trip_phrases(oid INTEGER PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE,selected TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS trip_chat_drafts(token TEXT PRIMARY KEY, owner INTEGER REFERENCES accounts(id) ON DELETE CASCADE,tour INTEGER REFERENCES tours(id) ON DELETE CASCADE,
    start TEXT, people INTEGER,until_ts INTEGER);
CREATE TABLE IF NOT EXISTS trip_hosts(oid INTEGER PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE,
    token TEXT UNIQUE,deadline INTEGER,chat INTEGER,notified INTEGER);
CREATE TABLE IF NOT EXISTS trip_chats(
 order_id INTEGER PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE,
 owner INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
 token TEXT UNIQUE, deadline INTEGER, telegram INTEGER UNIQUE,
 enabled INTEGER NOT NULL, rev INTEGER NOT NULL DEFAULT 1, meeting INTEGER, notified INTEGER,
 baggage TEXT, call_at INTEGER, call_zone TEXT, transfer INTEGER, hotel INTEGER, last_id INTEGER);
CREATE TABLE IF NOT EXISTS trip_chat_updates(update_id INTEGER PRIMARY KEY, until_ts INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS trip_updates_expiry ON trip_chat_updates(until_ts);
CREATE INDEX IF NOT EXISTS trip_chats_due ON trip_chats(meeting,notified);
"""


def key():
    value = os.getenv("TRIP_CHAT_SECRET", "")
    return (
        value
        if value.isascii()
        and len(value) >= 32
        and value.isprintable()
        and value.strip() == value
        else ""
    )


def fail(message="Поездка недоступна.", status=403):
    raise HTTPException(status, message)


def active(order):
    return order["state"] not in {
        "cancelled",
        "completed",
    } and date.today() <= date.fromisoformat(order["start"]) + timedelta(
        days=order["nights"]
    )


def digest(pin):
    return hashlib.sha256(pin.encode()).hexdigest()


def booking(c, code):
    row = c.execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()
    if not row or not row["user_id"]:
        fail()
    return row


def authorized(req):
    if not key() or not secrets.compare_digest(
        key().encode(), req.headers.get("x-trip-service", "").encode()
    ):
        fail()


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Consent(Model):
    action: Literal["enable", "disable", "show"]


class Desk(Model):
    revision: int = Field(ge=0, le=2**31)
    baggage: Literal["", "registered", "search", "found", "delivered"]
    meeting: int | None = Field(default=None, ge=1, le=2**32)


class Draft(Model):
    start: date = Field(strict=False)
    tour: int = Field(gt=0, lt=2**31)
    people: int = Field(ge=1, le=12)


class Companion(Model):
    action: Literal["read", "phrases", "invite", "revoke"]
    selected: list[Literal["airport", "hotel", "food", "doctor", "city"]] = Field(
        default_factory=list, max_length=5
    )


class Guide(Model):
    rev: int = Field(ge=0, lt=2**31)
    hotel: int = Field(gt=0, lt=2**31)
    transfer: int = Field(gt=0, lt=2**31)
    approved: bool = False
    tips: str = Field(default="", max_length=3200)


class Message(Model):
    people: int | None = Field(default=None, ge=1, le=12)
    chat: int = Field(gt=0, lt=2**53)
    update: int = Field(ge=0, lt=2**53)
    action: Literal[
        "link",
        "status",
        "stop",
        "call",
        "hotel",
        "transfer",
        "tips",
        "phrases",
        "host",
        "leave",
        "draft",
    ]
    token: str = Field(pattern="^[A-Za-z0-9_-]{0,64}$", default="")
    when: int | None = Field(default=None, ge=1, le=2**32)
    zone: str = Field(default="", max_length=64, pattern=r"^[A-Za-z0-9_+/-]*$")
    rating: int | None = Field(default=None, ge=1, le=5)


def register(app, session, staff_only):
    @app.post("/api/trips/{code}/bot")
    def access(code: str, d: Consent, request: Request):
        with db(True) as c:
            s = session(request, c)
            o = booking(c, code)
            if s["user_id"] != o["user_id"] or s["role"] != "client":
                fail()
            row = c.execute(
                "SELECT * FROM trip_chats WHERE order_id=? AND owner=?",
                (o["id"], s["user_id"]),
            ).fetchone()
            if d.action == "disable":
                c.execute(
                    "UPDATE trip_chats SET enabled=0,token=NULL,deadline=NULL,telegram=NULL,last_id=NULL WHERE order_id=?",
                    (o["id"],),
                )
                return dict(linked=False)
            if not key() or not active(o):
                fail()
            if d.action == "show":
                return dict(linked=bool(row and row["enabled"] and row["telegram"]))
            pin = secrets.token_urlsafe(24)
            c.execute(
                """INSERT INTO trip_chats(order_id,owner,token,deadline,enabled)
              VALUES(?,?,?,?,1) ON CONFLICT(order_id) DO UPDATE SET token=excluded.token,
              owner=excluded.owner,deadline=excluded.deadline,telegram=NULL,enabled=1,last_id=NULL""",
                (o["id"], s["user_id"], digest(pin), int(time.time()) + 300),
            )
            return dict(token=pin, linked=False)

    @app.get("/api/admin/trips/{code}/bot")
    def service(code: str, request: Request):
        with db() as c:
            staff_only(request, c)
            o = booking(c, code)
            row = c.execute(
                """SELECT rev,meeting,baggage,call_at,call_zone,transfer,hotel
                FROM trip_chats WHERE order_id=? AND owner=?""",
                (o["id"], o["user_id"]),
            ).fetchone()
            guide = c.execute(
                "SELECT * FROM trip_guides WHERE oid=?", (o["id"],)
            ).fetchone()
            result = dict(row) if row else dict(rev=0)
            result["staff"] = [
                dict(person)
                for person in c.execute(
                    "SELECT id,email FROM accounts WHERE role='staff' ORDER BY email"
                )
            ]
            result["guide"] = (
                dict(
                    rev=guide["rev"],
                    tips=json.loads(guide["tips"]),
                    hotel=guide["hotel"],
                    transfer=guide["transfer"],
                )
                if guide
                else dict(rev=0, tips=[])
            )
            return result

    @app.post("/api/admin/trips/{code}/bot")
    def update(code: str, d: Desk, request: Request):
        with db(True) as c:
            staff_only(request, c)
            o = booking(c, code)
            if not active(o):
                fail()
            if d.meeting:
                limit = date.fromisoformat(o["start"]) + timedelta(days=o["nights"] + 1)
                if datetime.fromtimestamp(d.meeting, timezone.utc).date() > limit:
                    fail("Время за пределами поездки.", 422)
            if not d.revision:
                c.execute(
                    "INSERT OR IGNORE INTO trip_chats(order_id,owner,enabled,rev) VALUES(?,?,0,0)",
                    (o["id"], o["user_id"]),
                )
            c.execute(
                "UPDATE trip_hosts SET notified=NULL WHERE oid=? AND NOT EXISTS(SELECT 1 FROM trip_chats WHERE order_id=? AND meeting IS ?)",
                (o["id"], o["id"], d.meeting),
            )
            changed = c.execute(
                """UPDATE trip_chats SET rev=rev+1,
                notified=CASE WHEN meeting IS ? THEN notified ELSE NULL END,
                meeting=?,baggage=? WHERE order_id=? AND rev=? AND owner=?""",
                (d.meeting, d.meeting, d.baggage, o["id"], d.revision, o["user_id"]),
            ).rowcount
            if not changed:
                fail("Версия изменилась. Откройте заявку повторно.", 409)
            return dict(rev=d.revision + 1)

    @app.post("/api/chat/trip")
    def chat(d: Message, request: Request):
        authorized(request)
        with db(True) as c:
            now = int(time.time())
            if d.action != "status":
                c.execute("DELETE FROM trip_chat_updates WHERE until_ts<=?", (now,))
                if not c.execute(
                    "INSERT OR IGNORE INTO trip_chat_updates VALUES(?,?)",
                    (d.update, now + 604800),
                ).rowcount:
                    fail("Уже обработано.", 409)
            if d.action == "draft":
                draft = c.execute(
                    """SELECT d.* FROM trip_chat_drafts d JOIN accounts a ON d.owner=a.id
                    JOIN tours t ON t.id=d.tour AND t.active=1 WHERE d.token=? AND d.until_ts>?
                    AND (a.telegram_id IS NULL OR a.telegram_id=?)""",
                    (digest(d.token), now, str(d.chat)),
                ).fetchone()
                if not draft:
                    fail()
                c.execute("DELETE FROM trip_chat_drafts WHERE token=?", (digest(d.token),))
                return dict(
                    result="draft",
                    tour=draft["tour"],
                    start=draft["start"],
                    people=d.people or draft["people"],
                )
            if d.action == "host":
                host = c.execute(
                    """SELECT o.* FROM trip_hosts h JOIN orders o ON h.oid=o.id
                    WHERE h.token=? AND h.deadline>?""",
                    (digest(d.token), now),
                ).fetchone()
                if not host or not active(host):
                    fail()
                c.execute(
                    "UPDATE trip_hosts SET token=NULL,chat=? WHERE oid=?",
                    (d.chat, host["id"]),
                )
                return dict(result="host")
            if d.action == "leave":
                c.execute("DELETE FROM trip_hosts WHERE chat=?", (d.chat,))
                return dict(result="stopped")
            if d.action == "link":
                if len(d.token) != 32:
                    fail()
                row = c.execute(
                    """SELECT t.order_id,o.*,a.telegram_id FROM trip_chats t
                    JOIN orders o ON o.id=t.order_id AND t.owner=o.user_id JOIN accounts a ON a.id=t.owner
                    WHERE t.enabled AND t.deadline>? AND t.token=?""",
                    (now, digest(d.token)),
                ).fetchone()
                if (
                    not row
                    or not active(row)
                    or (row["telegram_id"] and str(d.chat) != str(row["telegram_id"]))
                ):
                    fail()
                old = c.execute(
                    "SELECT o.* FROM trip_chats t JOIN orders o ON t.order_id=o.id WHERE t.telegram=?",
                    (d.chat,),
                ).fetchone()
                if old and active(old):
                    fail("Сначала отключите прежнюю поездку.", 409)
                c.execute(
                    "UPDATE trip_chats SET telegram=NULL,enabled=0 WHERE telegram=?",
                    (d.chat,),
                )
                c.execute(
                    """UPDATE trip_chats SET telegram=?,token=NULL,deadline=NULL,last_id=?
                    WHERE order_id=?""",
                    (d.chat, d.update, row["order_id"]),
                )
                return {"result": "linked"}
            row = c.execute(
                """SELECT o.*,t.meeting,t.baggage,t.last_id FROM trip_chats t JOIN orders o
                ON t.order_id=o.id AND t.owner=o.user_id WHERE t.telegram=? AND t.enabled""",
                (d.chat,),
            ).fetchone()
            if not row:
                fail()
            if d.action in {"tips", "phrases"}:
                if not active(row):
                    fail()
                if d.action == "tips":
                    data = c.execute(
                        "SELECT tips,rev FROM trip_guides WHERE oid=?", (row["id"],)
                    ).fetchone()
                    return dict(
                        result="tips",
                        tips=json.loads(data[0]) if data else [],
                        rev=data[1] if data else 0,
                        code=row["code"],
                    )
                selected = c.execute(
                    "SELECT selected FROM trip_phrases WHERE oid=?", (row["id"],)
                ).fetchone()
                return dict(
                    result="phrases",
                    selected=json.loads(selected[0]) if selected else [],
                )
            if d.action == "status":
                if not active(row):
                    fail()
                return dict(
                    result="status",
                    state=row["state"],
                    meeting=row["meeting"],
                    baggage=row["baggage"],
                )
            if d.action == "stop":
                c.execute(
                    "UPDATE trip_chats SET enabled=0,telegram=NULL,last_id=NULL WHERE telegram=?",
                    (d.chat,),
                )
                return dict(result="stopped")
            if not active(row):
                fail()
            if (
                row["last_id"] is not None
                and row["last_id"] > d.update
                and c.execute(
                    "SELECT 1 FROM trip_chat_updates WHERE update_id=?",
                    (row["last_id"],),
                ).fetchone()
            ):
                fail("Пришла более новая команда.", 409)
            if d.action == "call":
                try:
                    ZoneInfo(d.zone)
                except (ZoneInfoNotFoundError, ValueError):
                    fail("Неизвестный часовой пояс.", 422)
                if not d.when or not now < d.when <= now + 14 * 86400:
                    fail("Проверьте дату.", 422)
                c.execute(
                    "UPDATE trip_chats SET call_at=?,call_zone=?,rev=rev+1,last_id=? WHERE telegram=?",
                    (d.when, d.zone, d.update, d.chat),
                )
            elif d.action in ("hotel", "transfer") and d.rating:
                c.execute(
                    "UPDATE trip_chats SET "
                    + d.action
                    + "=?,rev=rev+1,last_id=? WHERE telegram=?",
                    (d.rating, d.update, d.chat),
                )
            else:
                fail("Нужно указать оценку.", 422)
            return dict(result="saved")

    @app.post("/api/chat/due")
    def due(request: Request):
        authorized(request)
        with db(True) as c:
            now = int(time.time())
            rows = c.execute(
                """SELECT o.*,t.telegram,t.meeting FROM trip_chats t JOIN orders o
                    ON t.order_id=o.id AND t.owner=o.user_id
                    WHERE t.enabled AND t.telegram IS NOT NULL AND t.notified IS NULL
                    AND t.meeting>? AND t.meeting<=? AND o.state='confirmed' ORDER BY t.meeting""",
                (now, now + 3600),
            )
            for row in rows:
                c.execute(
                    "UPDATE trip_chats SET notified=? WHERE order_id=?",
                    (now, row["id"]),
                )
                if active(row):
                    return dict(chat=row["telegram"], meeting=row["meeting"])
            for host in c.execute(
                """SELECT o.*,h.chat,t.meeting FROM trip_hosts h JOIN orders o ON h.oid=o.id JOIN trip_chats t ON h.oid=t.order_id
                WHERE h.chat IS NOT NULL AND o.state='confirmed' AND h.notified IS NULL AND t.meeting>? AND t.meeting<=? ORDER BY t.meeting""",
                (now, now + 3600),
            ):
                c.execute(
                    "UPDATE trip_hosts SET notified=? WHERE oid=?", (now, host["id"])
                )
                if active(host):
                    return dict(chat=host["chat"], meeting=host["meeting"], host=True)
            return {}

    @app.post("/api/trips/new-draft")
    def draft(request: Request, d: Draft):
        with db(True) as c:
            s = session(request, c)
            if not key() or s["role"] != "client":
                fail()
            if d.start < date.today():
                fail("Дата уже прошла", 422)
            t = c.execute(
                "SELECT dates FROM tours WHERE active=1 AND id=?", (d.tour,)
            ).fetchone()
            if not t or d.start.isoformat() not in json.loads(t[0]):
                fail("Выберите актуальную дату", 422)
            token = secrets.token_urlsafe(24)
            c.execute(
                "DELETE FROM trip_chat_drafts WHERE owner=? OR until_ts<=?",
                (s["user_id"], int(time.time())),
            )
            c.execute(
                "INSERT INTO trip_chat_drafts VALUES(?,?,?,?,?,?)",
                (
                    digest(token),
                    s["user_id"],
                    d.tour,
                    d.start.isoformat(),
                    d.people,
                    int(time.time()) + 300,
                ),
            )
            return dict(token=token)

    @app.post("/api/trips/{code}/companion")
    def companion(request: Request, code: str, d: Companion):
        with db(True) as c:
            owner = session(request, c)
            o = booking(c, code)
            if (
                not key()
                or owner["role"] != "client"
                or owner["user_id"] != o["user_id"]
                or not active(o)
            ):
                fail()
            oid = o["id"]
            if d.action == "phrases":
                c.execute(
                    "INSERT OR REPLACE INTO trip_phrases VALUES(?,?)",
                    (oid, json.dumps(sorted(set(d.selected)))),
                )
            elif d.action in {"invite", "revoke"}:
                c.execute("DELETE FROM trip_hosts WHERE oid=?", (oid,))
                if d.action == "invite":
                    token = secrets.token_urlsafe(24)
                    c.execute(
                        "INSERT INTO trip_hosts(oid,token,deadline) VALUES(?,?,?)",
                        (oid, digest(token), int(time.time()) + 300),
                    )
                    return dict(token=token)
            guide = c.execute(
                "SELECT tips,rev FROM trip_guides WHERE oid=?", (oid,)
            ).fetchone()
            row = c.execute(
                "SELECT selected FROM trip_phrases WHERE oid=?", (oid,)
            ).fetchone()
            return dict(
                tips=json.loads(guide[0]) if guide else [],
                rev=guide[1] if guide else 0,
                selected=json.loads(row[0]) if row else [],
                invited=bool(
                    c.execute(
                        "SELECT 1 FROM trip_hosts WHERE oid=? AND (chat IS NOT NULL OR deadline>?)",
                        (oid, int(time.time())),
                    ).fetchone()
                ),
            )

    @app.post("/api/admin/trips/{code}/guide")
    def publish(request: Request, code: str, d: Guide):
        with db(True) as c:
            staff_only(request, c)
            o = booking(c, code)
            if not active(o):
                fail()
            ids = [d.hotel, d.transfer]
            if any(
                not c.execute(
                    "SELECT 1 FROM accounts WHERE role='staff' AND id=?", (uid,)
                ).fetchone()
                for uid in ids
            ):
                fail("Назначьте действующего сотрудника", 422)
            paragraphs = [v.strip() for v in d.tips.splitlines() if v.strip()]
            if (
                len(paragraphs) > 10
                or any(len(v) > 300 for v in paragraphs)
                or (paragraphs and not d.approved)
            ):
                fail("Нужно подтверждение. До десяти строк по 300 символов.", 422)
            if d.rev == 0:
                c.execute(
                    "INSERT OR IGNORE INTO trip_guides(oid,rev,tips) VALUES(?,0,'[]')",
                    (o["id"],),
                )
            if not c.execute(
                """UPDATE trip_guides SET tips=?,hotel=?,transfer=?,rev=rev+1
                    WHERE oid=? AND rev=?""",
                (json.dumps(paragraphs), *ids, o["id"], d.rev),
            ).rowcount:
                fail("Откройте карточку заново", 409)
            return dict(saved=True)

    @app.get("/api/admin/stage-ratings")
    def ratings(request: Request):
        with db() as c:
            staff = staff_only(request, c)
            values = []
            for row in c.execute(
                """SELECT o.code,t.hotel,t.transfer,g.hotel AS h,g.transfer AS x
                FROM trip_guides g JOIN orders o ON o.id=g.oid JOIN trip_chats t ON t.order_id=o.id
                WHERE g.hotel=? OR g.transfer=? ORDER BY o.updated DESC""",
                (staff, staff),
            ):
                for col, target in [("hotel", "h"), ("transfer", "x")]:
                    if row[target] == staff and row[col] is not None:
                        values.append(
                            dict(code=row["code"], stage=col, rating=row[col])
                        )
            return values
