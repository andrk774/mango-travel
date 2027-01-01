"""Non-exclusive offers. Existing order creation is the sole allocator of seats."""

import json
import time
from datetime import date
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from storage import db
import supply

SCHEMA = """
CREATE TABLE IF NOT EXISTS tour_wait(
 id INTEGER PRIMARY KEY AUTOINCREMENT, tour INTEGER NOT NULL REFERENCES tours,
 departure TEXT NOT NULL, customer INTEGER NOT NULL REFERENCES accounts,
 size INTEGER NOT NULL, price INTEGER NOT NULL, position INTEGER NOT NULL, until_at INTEGER,
 UNIQUE(tour,departure,customer));
CREATE INDEX IF NOT EXISTS tour_wait_order ON tour_wait(tour,departure,position);
CREATE TABLE IF NOT EXISTS wait_choices(
 ticket INTEGER PRIMARY KEY REFERENCES tour_wait(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS wait_events(
 tour INTEGER NOT NULL, departure TEXT NOT NULL, event TEXT NOT NULL, stamp INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS wait_events_search ON wait_events(tour,departure,stamp);
CREATE TRIGGER IF NOT EXISTS tour_wait_booked AFTER INSERT ON orders
 WHEN NEW.user_id IS NOT NULL BEGIN
   INSERT INTO wait_events
     SELECT tour,departure,'accepted',CAST(strftime('%s','now') AS INTEGER) FROM tour_wait
     WHERE tour=NEW.tour_id AND departure=NEW.start AND customer=NEW.user_id
       AND until_at>CAST(strftime('%s','now') AS INTEGER) AND size=NEW.people;
   DELETE FROM tour_wait WHERE tour=NEW.tour_id AND customer=NEW.user_id
     AND id IN (SELECT ticket FROM wait_choices)
     AND EXISTS(SELECT 1 FROM wait_choices JOIN tour_wait w ON w.id=ticket
       WHERE w.tour=NEW.tour_id AND w.departure=NEW.start AND w.customer=NEW.user_id);
   DELETE FROM tour_wait WHERE tour=NEW.tour_id AND departure=NEW.start AND customer=NEW.user_id;
 END;
"""
WINDOW = 900


class Waiting(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["join", "status", "yield", "leave"]
    linked: StrictBool = False
    departure: date
    people: int = Field(ge=1, le=12, strict=True)


def register(app, session, get, limit):
    @app.post("/api/tours/{tour}/wait")
    def change(request: Request, tour: int, d: Waiting):
        limit(request, "tour_wait", 90, 60)
        with db(True) as c:
            s = session(request, c)
            if s["role"] != "client":
                raise HTTPException(403, "Войдите как турист.")
            t = get(c, "SELECT * FROM tours WHERE id=? AND active=1", tour)
            day = d.departure.isoformat()
            key = (tour, day, s["user_id"])
            if d.action == "leave":
                c.execute(
                    "DELETE FROM tour_wait WHERE tour=? AND departure=? AND customer=?",
                    key,
                )
                return {"ticket": None}
            now = int(time.time())
            if (
                d.departure < date.today()
                or day not in json.loads(t["dates"])
                or t["supplier"]
                or supply.stale(t, now)
            ):
                raise HTTPException(
                    409, "Ожидание доступно только для актуальных внутренних заездов."
                )
            rate = supply.rate(t, day)
            price = rate["price"]
            free = max(0, rate["capacity"] - supply.inventory(c).get((tour, day), 0))
            c.execute(
                """INSERT INTO wait_events SELECT tour,departure,'expired',until_at FROM tour_wait
                WHERE tour=? AND departure=? AND until_at<=?""",
                (tour, day, now),
            )
            c.execute(
                "DELETE FROM tour_wait WHERE tour=? AND departure=? AND until_at<=?",
                (tour, day, now),
            )
            accepted, expired = c.execute(
                """SELECT count(CASE WHEN event='accepted' THEN 1 END),count(CASE WHEN event='expired' THEN 1 END)
                FROM wait_events WHERE tour=? AND departure=? AND stamp>? AND stamp<=?""",
                (tour, day, now - 604800, now),
            ).fetchone()
            stats = {"accepted": accepted, "expired": expired}
            current = c.execute(
                "SELECT * FROM tour_wait WHERE tour=? AND departure=? AND customer=?",
                key,
            ).fetchone()
            pos = c.execute(
                "SELECT coalesce(max(position),0)+1 FROM tour_wait WHERE tour=? AND departure=?",
                (tour, day),
            ).fetchone()[0]
            if d.action == "join":
                if current and current["size"] != d.people:
                    raise HTTPException(
                        409, "Сначала снимите прежнюю запись на эту дату."
                    )
                if not current:
                    inserted = c.execute(
                        "INSERT INTO tour_wait(tour,departure,customer,size,price,position) VALUES(?,?,?,?,?,?)",
                        (*key, d.people, price, pos),
                    )
                    if d.linked:
                        c.execute(
                            "INSERT INTO wait_choices VALUES(?)", (inserted.lastrowid,)
                        )
            elif d.action == "yield":
                c.execute(
                    "UPDATE tour_wait SET position=?,until_at=NULL WHERE tour=? AND departure=? AND customer=?",
                    (pos, *key),
                )
            queue = c.execute(
                "SELECT * FROM tour_wait WHERE tour=? AND departure=? ORDER BY position,id",
                (tour, day),
            ).fetchall()
            # Pass groups that cannot fit. One notification window is active
            # per departure. It does not block direct reservations.
            active = next((r for r in queue if r["until_at"]), None)
            if not active:
                active = next((r for r in queue if r["size"] <= free), None)
                if active:
                    c.execute(
                        "UPDATE tour_wait SET until_at=? WHERE id=?",
                        (now + WINDOW, active["id"]),
                    )
            for i, row in enumerate(queue, 1):
                if row["customer"] == s["user_id"]:
                    return dict(
                        stats=stats,
                        linked=bool(
                            c.execute(
                                "SELECT 1 FROM wait_choices WHERE ticket=?",
                                (row["id"],),
                            ).fetchone()
                        ),
                        ticket=row["id"],
                        position=i,
                        people=row["size"],
                        missing=max(0, row["size"] - free),
                        previous=row["price"] * row["size"],
                        current=price * row["size"],
                        free=free,
                        until=(row["until_at"] or now + WINDOW)
                        if row == active and free >= row["size"]
                        else None,
                    )
            return {"ticket": None, "stats": stats}
