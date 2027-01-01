"""Trip equipment, stored only at the agency. All decisions use a write transaction."""

import json
from datetime import datetime, timezone
from typing import Annotated

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from storage import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS gear(
 id INTEGER PRIMARY KEY, tour INTEGER NOT NULL REFERENCES tours, name TEXT NOT NULL,
 minimum INTEGER NOT NULL, maximum INTEGER NOT NULL, dry INTEGER NOT NULL,
 parts TEXT NOT NULL, damaged INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS gear_identity ON gear(tour,name);
CREATE TABLE IF NOT EXISTS rentals(
 id INTEGER PRIMARY KEY, gear INTEGER NOT NULL REFERENCES gear, code TEXT NOT NULL REFERENCES orders(code),
 starts INTEGER NOT NULL, ends INTEGER NOT NULL CHECK(ends>starts), until INTEGER NOT NULL CHECK(until>=ends),
 issued TEXT, cancelled INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS gear_route(
 gear INTEGER PRIMARY KEY REFERENCES gear,pickup TEXT NOT NULL, dropoff TEXT NOT NULL, fee INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rental_notes(
 rental INTEGER PRIMARY KEY REFERENCES rentals, marks TEXT NOT NULL, returned TEXT);
CREATE INDEX IF NOT EXISTS gear_slots ON rentals(gear,starts,until);
CREATE TRIGGER IF NOT EXISTS gear_release AFTER UPDATE OF state ON orders
 WHEN NEW.state='cancelled' BEGIN UPDATE rentals SET cancelled=1 WHERE code=NEW.code; END;
"""


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)


Label = Annotated[str, Field(min_length=1, max_length=60, pattern=r"^[^\x00-\x1f]+$")]
Positive = Annotated[int, Field(ge=1, le=2**53 - 1)]


class Kit(Input):
    pickup: Label = "Основной пункт"
    dropoff: Label = "Основной пункт"
    fee: int = Field(default=0, ge=0, le=100000)
    tour: Positive
    name: Label
    minimum: int = Field(ge=50, le=240)
    maximum: int = Field(ge=50, le=240)
    dry: int = Field(ge=0, le=1440)
    parts: list[Label] = Field(min_length=1, max_length=12)


class Check(Input):
    damaged: StrictBool


class Slot(Input):
    gear: Positive
    height: int = Field(ge=50, le=240)
    starts: int = Field(ge=1, le=253402300799)
    ends: int = Field(ge=1, le=253402300799)
    extend: Positive | None = None


class Return(Input):
    condition: Label


class Issue(Input):
    marks: list[Label] = Field(default_factory=list, max_length=12)
    parts: list[Label] = Field(min_length=1, max_length=12)
    condition: str = Field(max_length=200, pattern=r"^[^\x00-\x1f]*$")


def require(test, message, status=409):
    if not test:
        raise HTTPException(status, message)


def kits(c, tour):
    return [
        {**dict(r), "parts": json.loads(r["parts"])}
        for r in c.execute(
            """SELECT g.*, coalesce(r.pickup,'Основной пункт') pickup, coalesce(r.dropoff,'Основной пункт') dropoff,coalesce(r.fee,0) fee FROM gear g LEFT JOIN gear_route r ON r.gear=g.id WHERE g.tour=? ORDER BY g.id""",
            (tour,),
        )
    ]


def register(app, staff_only, session, owner):
    from travel_service import active_booking, order, confirmed

    @app.post("/api/gear")
    def create(request: Request, d: Kit):
        with db(True) as c:
            staff_only(request, c)
            require(
                d.minimum <= d.maximum and len(set(d.parts)) == len(d.parts),
                "Проверьте рост и отдельные обозначения деталей.",
                422,
            )
            require(
                c.execute("SELECT 1 FROM tours WHERE id=?", (d.tour,)).fetchone(),
                "Тур не найден.",
                404,
            )
            r = c.execute(
                """INSERT INTO gear(tour,name,minimum,maximum,dry,parts) VALUES(?,?,?,?,?,?)
                   ON CONFLICT(tour,name) DO NOTHING""",
                (d.tour, d.name, d.minimum, d.maximum, d.dry, json.dumps(d.parts)),
            )
            require(r.rowcount, "Такой комплект уже есть в этом туре.")
            require(
                not d.fee or d.pickup != d.dropoff,
                "Для доплаты укажите другой пункт.",
                422,
            )
            c.execute(
                "INSERT INTO gear_route VALUES(?,?,?,?)",
                (r.lastrowid, d.pickup, d.dropoff, d.fee),
            )
            return {"id": r.lastrowid}

    @app.post("/api/gear/{item}/inspection")
    def inspect(request: Request, item: int, d: Check):
        with db(True) as c:
            staff_only(request, c)
            require(
                c.execute(
                    "UPDATE gear SET damaged=? WHERE id=?", (d.damaged, item)
                ).rowcount,
                "Комплект не найден.",
                404,
            )
            return {"damaged": d.damaged}

    @app.get("/api/trip/{code}/gear")
    def inventory(request: Request, code: str):
        with db() as c:
            s = session(request, c)
            o = (
                order(c, code)
                if s["role"] == "staff"
                else active_booking(c, s, code, owner)
            )
            confirmed(o)
            return {
                "tour": o["tour_id"],
                "kits": kits(c, o["tour_id"]),
                "rentals": [
                    {**dict(r), "marks": json.loads(r["marks"] or "[]")}
                    for r in c.execute(
                        """SELECT r.id,r.gear,r.starts,r.ends,r.issued,n.marks,n.returned FROM rentals r LEFT JOIN rental_notes n ON r.id=n.rental WHERE code=? AND NOT cancelled ORDER BY starts,id""",
                        (code,),
                    )
                ],
            }

    @app.post("/api/trip/{code}/gear")
    def reserve(request: Request, code: str, d: Slot):
        with db(True) as c:
            o = active_booking(c, session(request, c), code, owner)
            start = datetime.fromisoformat(o["start"]).replace(tzinfo=timezone.utc)
            require(
                start.timestamp()
                <= d.starts
                < d.ends
                <= start.timestamp() + (o["nights"] + 1) * 86400,
                "Интервал должен находиться внутри поездки по UTC.",
                422,
            )
            require(
                d.ends > datetime.now(timezone.utc).timestamp(),
                "Интервал уже завершён.",
            )
            previous = None
            if d.extend is not None:
                previous = c.execute(
                    "SELECT * FROM rentals WHERE id=? AND gear=? AND code=? AND NOT cancelled",
                    (d.extend, d.gear, code),
                ).fetchone()
                require(
                    previous
                    and not c.execute(
                        "SELECT 1 FROM rental_notes WHERE rental=? AND returned IS NOT NULL",
                        (d.extend,),
                    ).fetchone()
                    and previous["starts"] == d.starts
                    and d.ends >= previous["ends"],
                    "Продлевается действующий интервал без переноса начала.",
                )
            else:
                require(
                    d.starts >= datetime.now(timezone.utc).timestamp(),
                    "Нельзя забронировать задним числом.",
                )
            repeated = c.execute(
                "SELECT id FROM rentals WHERE gear=? AND code=? AND starts=? AND ends=? AND NOT cancelled",
                (d.gear, code, d.starts, d.ends),
            ).fetchone()
            available = []
            for kit in kits(c, o["tour_id"]):
                if kit["damaged"] or not kit["minimum"] <= d.height <= kit["maximum"]:
                    continue
                if repeated and kit["id"] == d.gear:
                    return {"id": repeated[0]}
                until = d.ends + 60 * kit["dry"]
                if not c.execute(
                    """SELECT 1 FROM rentals WHERE gear=? AND NOT cancelled AND id<>?
                       AND starts<? AND until>? LIMIT 1""",
                    (kit["id"], d.extend or 0, until, d.starts),
                ).fetchone():
                    available.append(kit)
            selected = next((k for k in available if k["id"] == d.gear), None)
            if not selected:
                alternatives = ", ".join(k["name"] for k in available[:5])
                raise HTTPException(
                    409,
                    "Комплект недоступен. "
                    + (
                        "Для примерки · " + alternatives
                        if alternatives
                        else "Выберите другое время или рост."
                    ),
                )
            until = d.ends + selected["dry"] * 60
            if previous:
                c.execute(
                    "UPDATE rentals SET ends=?,until=? WHERE id=?",
                    (d.ends, until, d.extend),
                )
                return {"id": d.extend}
            key = c.execute(
                "INSERT INTO rentals(gear,code,starts,ends,until) VALUES(?,?,?,?,?)",
                (d.gear, code, d.starts, d.ends, until),
            ).lastrowid
            return {"id": key}

    @app.post("/api/trip/{code}/gear/{item}/issue")
    def issue(request: Request, code: str, item: int, d: Issue):
        with db(True) as c:
            staff_only(request, c)
            confirmed(order(c, code))
            row = c.execute(
                """SELECT r.*,g.parts,g.damaged FROM rentals r JOIN gear g ON g.id=r.gear
                   WHERE r.code=? AND r.id=? AND NOT r.cancelled""",
                (code, item),
            ).fetchone()
            require(row and not row["damaged"], "Проверьте состояние инвентаря.")
            require(
                row["starts"] <= datetime.now(timezone.utc).timestamp() < row["ends"],
                "Сейчас вне времени выдачи.",
            )
            require(not row["issued"], "Выдача уже оформлена.")
            require(
                sorted(d.parts) == sorted(json.loads(row["parts"])),
                "Сверьте все предметы комплекта.",
            )
            c.execute(
                "UPDATE rentals SET issued=? WHERE id=?",
                (d.condition or "Без замечаний", item),
            )
            require(set(d.marks) <= set(d.parts), "Замечание по неизвестной части", 422)
            c.execute(
                "INSERT INTO rental_notes(rental,marks) VALUES(?,?)",
                (item, json.dumps(sorted(set(d.marks)))),
            )
            return {"ok": True}

    @app.post("/api/trip/{code}/gear/{item}/return")
    def accept(request: Request, code: str, item: int, d: Return):
        with db(True) as c:
            staff_only(request, c)
            row = c.execute(
                """UPDATE rental_notes SET returned=? WHERE rental=? AND returned IS NULL AND EXISTS
            (SELECT 1 FROM rentals WHERE id=? AND code=? AND issued IS NOT NULL)""",
                (d.condition, item, item, code),
            )
            require(row.rowcount, "Выдача не найдена или комплект уже принят.")
            return {"ok": True}
