"""Room assignments for one departure. Each booking represents one party."""
import secrets
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

SCHEMA = """
CREATE TABLE IF NOT EXISTS room_assignment(
 code TEXT PRIMARY KEY REFERENCES orders(code) ON DELETE CASCADE,
 tour INTEGER NOT NULL, start TEXT NOT NULL, room TEXT NOT NULL,
 kind TEXT NOT NULL, beds INTEGER NOT NULL,
 UNIQUE(tour,start,room));
CREATE TABLE IF NOT EXISTS room_exchange(
 ref TEXT PRIMARY KEY,
 a TEXT NOT NULL REFERENCES room_assignment(code) ON DELETE CASCADE,
 b TEXT NOT NULL REFERENCES room_assignment(code) ON DELETE CASCADE,
 a_yes INTEGER, b_yes INTEGER,
 state TEXT NOT NULL DEFAULT 'pending',
 proposed_by INTEGER NOT NULL REFERENCES accounts,
 decided_by INTEGER REFERENCES accounts,
 created INTEGER NOT NULL DEFAULT (unixepoch()), closed INTEGER, CHECK(a<>b));
CREATE INDEX IF NOT EXISTS rooms_a ON room_exchange(a,state);
CREATE INDEX IF NOT EXISTS rooms_b ON room_exchange(b,state);
CREATE TRIGGER IF NOT EXISTS release_room AFTER UPDATE OF state,start,nights,tour_id,people ON orders
 WHEN NEW.state<>'confirmed' OR OLD.start<>NEW.start OR OLD.nights<>NEW.nights OR
      OLD.tour_id<>NEW.tour_id OR OLD.people<>NEW.people BEGIN
 DELETE FROM room_assignment WHERE code=OLD.code;
END;
CREATE TRIGGER IF NOT EXISTS stop_transfer AFTER UPDATE OF guest,user_id ON orders
 WHEN OLD.guest IS NOT NEW.guest OR OLD.user_id IS NOT NEW.user_id BEGIN
 UPDATE room_exchange SET state='declined',closed=unixepoch()
 WHERE (a=OLD.code OR b=OLD.code) AND state='pending';
END;
"""


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Assignment(Input):
    code: str = Field(min_length=1, max_length=64)
    room: str = Field(pattern=r"^[A-Za-zА-Яа-яЁё0-9-]{1,16}$")
    kind: Literal["Стандарт", "Семейный", "Люкс", "Доступный"]
    beds: int = Field(strict=True, ge=1, le=12)


class Proposal(Input):
    a: str = Field(min_length=1, max_length=64)
    b: str = Field(min_length=1, max_length=64)


class Decision(Input):
    ref: str = Field(pattern="^[a-f0-9]{32}$")
    accept: StrictBool


def require(ok, message="Обновите размещение и повторите действие.", status=409):
    if not ok:
        raise HTTPException(status, message)


def orders(c, identity=None):
    query = """SELECT o.code,o.user_id,o.guest,o.start,o.nights,o.title,o.tour_id,
                      o.people,r.room,r.kind,r.beds
               FROM orders o LEFT JOIN room_assignment r USING(code)
               WHERE o.state='confirmed'"""
    args = ()
    if identity is not None:
        query += " AND (o.user_id=? OR o.guest=?) AND r.room IS NOT NULL"
        args = identity["user_id"], identity["digest"]
    return {r["code"]: r for r in c.execute(query, args)}


def pending(c, code):
    return c.execute(
        "SELECT * FROM room_exchange WHERE (a=? OR b=?) AND state='pending'",
        (code, code),
    ).fetchone()


def pair(c, a, b, staff):
    rows = orders(c)
    require(a != b and a in rows and b in rows, "Выберите две подтверждённые заявки.")
    first, second = rows[a], rows[b]
    require(all(first[k] == second[k] for k in ("tour_id", "start", "nights")),
            "Нужны один тур и одинаковые даты размещения.")
    require(first["room"] and second["room"] and first["beds"] >= second["people"]
            and second["beds"] >= first["people"], "Сверьте размещение и число мест.")
    ids = {(r["user_id"], r["guest"]) for r in (first, second)}
    require(len(ids) == 2 and (None, None) not in ids and (staff, None) not in ids,
            "Нужны два разных владельца и независимый координатор.")
    return first, second


def register(app, db, staff_only, session, owner):
    @app.get("/api/admin/rooms")
    def roster(request: Request):
        with db() as c:
            staff_only(request, c)
            items = [{k: v for k, v in dict(r).items() if k not in ("user_id", "guest")}
                     for r in orders(c).values()]
            open_items = [dict(r) for r in c.execute(
                "SELECT ref,a,b,a_yes,b_yes FROM room_exchange WHERE state='pending'")]
            return dict(items=items, pending=open_items)

    @app.post("/api/admin/rooms/assign")
    def assign(request: Request, data: Assignment):
        with db(True) as c:
            staff_only(request, c)
            order = orders(c).get(data.code)
            require(order and data.beds >= order["people"], "Сверьте заявку и число мест.")
            require(not order["room"], "Этой заявке уже назначен номер.")
            changed = c.execute(
                "INSERT OR IGNORE INTO room_assignment VALUES(?,?,?,?,?,?)",
                (data.code, order["tour_id"], order["start"], data.room.upper(), data.kind, data.beds),
            ).rowcount
            require(changed, "Этот номер уже занят на данном выезде.")
            return {"ok": True}

    @app.post("/api/admin/rooms/propose")
    def propose(request: Request, data: Proposal):
        with db(True) as c:
            uid = staff_only(request, c)
            pair(c, data.a, data.b, uid)
            require(not pending(c, data.a) and not pending(c, data.b),
                    "Одна из сторон уже рассматривает предложение.")
            ref = secrets.token_hex(16)
            c.execute("INSERT INTO room_exchange(ref,a,b,proposed_by) VALUES(?,?,?,?)",
                      (ref, data.a, data.b, uid))
            return {"ref": ref}

    @app.get("/api/rooms")
    def mine(request: Request):
        with db() as c:
            result = []
            for code, room in orders(c, session(request, c)).items():
                item = {k: room[k] for k in ("code", "room", "kind", "beds", "start", "nights")}
                x = c.execute("""SELECT * FROM room_exchange WHERE a=? OR b=?
                                 ORDER BY rowid DESC LIMIT 1""", (code, code)).fetchone()
                if x:
                    item["state"] = x["state"]
                    if x["state"] == "pending":
                        # No address, room number, occupancy or identifier of the other party.
                        side = "a" if code == x["a"] else "b"
                        destination = x["b" if side == "a" else "a"]
                        target = c.execute("SELECT kind,beds FROM room_assignment WHERE code=?",
                                           (destination,)).fetchone()
                        item.update(ref=x["ref"], accepted=bool(x[side+"_yes"]), target=dict(target))
                result.append(item)
            return result

    @app.post("/api/rooms/reply")
    def reply(request: Request, data: Decision):
        with db(True) as c:
            who = session(request, c)
            x = c.execute("SELECT * FROM room_exchange WHERE ref=?", (data.ref,)).fetchone()
            mine = orders(c, who)
            sides = [k for k in ("a", "b") if x and x[k] in mine and owner(who, mine[x[k]])]
            require(len(sides) == 1, "Предложение не найдено.", 404)
            require(x["state"] == "pending")
            if data.accept:
                column = sides[0] + "_yes"
                c.execute(f"UPDATE room_exchange SET {column}=coalesce({column},unixepoch()) WHERE ref=?",
                          (data.ref,))
            else:
                c.execute("UPDATE room_exchange SET state='declined',closed=unixepoch() WHERE ref=?",
                          (data.ref,))
            return {"ok": True}

    @app.post("/api/admin/rooms/decide")
    def decide(request: Request, data: Decision):
        with db(True) as c:
            uid = staff_only(request, c)
            x = c.execute("SELECT * FROM room_exchange WHERE ref=?", (data.ref,)).fetchone()
            require(x and x["state"] == "pending")
            if data.accept:
                require(x["a_yes"] and x["b_yes"], "Дождитесь согласия обоих владельцев.")
                a, b = pair(c, x["a"], x["b"], uid)
                # A private sentinel preserves the unique room constraint inside BEGIN IMMEDIATE.
                c.execute("UPDATE room_assignment SET room='' WHERE code=?", (x["a"],))
                for source, dest in ((a, b), (b, a)):
                    c.execute("UPDATE room_assignment SET room=?,kind=?,beds=? WHERE code=?",
                              (source["room"], source["kind"], source["beds"], dest["code"]))
            status = "approved" if data.accept else "declined"
            c.execute("UPDATE room_exchange SET state=?,closed=unixepoch(),decided_by=? WHERE ref=?",
                      (status, uid, data.ref))
            return {"state": status}
