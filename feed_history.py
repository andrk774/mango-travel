"""Operational records for accepted partner snapshots. Times are UTC."""

from datetime import date, datetime, timedelta, UTC
import time, json
from fastapi import Request, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from storage import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS feed_arrival(
 tour INTEGER REFERENCES tours ON DELETE CASCADE, source TEXT, stamp INTEGER, received INTEGER,
 PRIMARY KEY(tour,source,stamp));
CREATE TABLE IF NOT EXISTS feed_shift(
 id INTEGER PRIMARY KEY,tour INTEGER REFERENCES tours ON DELETE CASCADE,source TEXT,active_from INTEGER,
 minute INTEGER,paused TEXT NOT NULL,actor INTEGER);
CREATE INDEX IF NOT EXISTS feed_due ON feed_shift(tour,source,active_from);
CREATE TABLE IF NOT EXISTS rate_override(
 tour INTEGER REFERENCES tours ON DELETE CASCADE,source TEXT,departure TEXT,price INTEGER,
 until_at INTEGER,actor INTEGER,PRIMARY KEY(tour,source,departure));
"""


class Shift(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minute: StrictInt = Field(ge=0, lt=1440)
    paused: list[date] = Field(default_factory=list, max_length=366)
    version: StrictInt = Field(gt=0)


class Override(BaseModel):
    model_config = ConfigDict(extra="forbid")
    departure: date
    price: StrictInt | None = Field(default=None, ge=1, le=10000000)
    until: date | None = None
    version: StrictInt = Field(gt=0)


def public_prices(c, t, now):
    """Never modify the accepted feed, existing reservations or admin editor input."""
    if not t["feed_key"]:
        return
    rows = c.execute(
        "SELECT departure,price FROM rate_override WHERE tour=? AND source=? AND until_at>?",
        (t["id"], t["feed_key"], now),
    ).fetchall()
    if not rows:
        return
    raw = isinstance(t["rates"], str)
    rates = json.loads(t["rates"]) if raw else t["rates"]
    active = 0
    for row in rows:
        if row["departure"] in rates:
            rates[row["departure"]]["price"] = row["price"]
            active += 1
    if active:
        t["rates"] = json.dumps(rates) if raw else rates
        # A manual edit increments the stored revision. Expiry removes one or more
        # overlays even if no request was made at the exact boundary.
        t["version"] = 1000000000000 + t["version"] * 256 + active


def history(c, t, now):
    key = t["id"], t["feed_key"]
    schedules = c.execute(
        "SELECT * FROM feed_shift WHERE tour=? AND source=? ORDER BY active_from,id",
        key,
    ).fetchall()
    received = c.execute(
        "SELECT received FROM feed_arrival WHERE tour=? AND source=? AND received>=? ORDER BY received",
        (*key, now - 91 * 86400),
    ).fetchall()
    result = []
    midnight = now // 86400 * 86400
    for i in range(90):
        day = midnight - 86400 * i
        current = next(
            (r for r in reversed(schedules) if r["active_from"] <= day), None
        )
        if not current:
            continue
        label = datetime.fromtimestamp(day, UTC).date().isoformat()
        due = day + current["minute"] * 60
        arrival = next(
            (r[0] for r in received if day <= r[0] < day + 86400 and r[0] <= now), None
        )
        state = (
            "выходной"
            if label in json.loads(current["paused"])
            else ("вовремя" if arrival <= due else "опоздание")
            if arrival is not None
            else ("пропуск" if now > due else "ожидается")
        )
        result.append(dict(day=label, due=due, arrival=arrival, state=state))
    return result


def register(app, staff_only, get):
    def tour(c, tid):
        return get(c, "SELECT * FROM tours WHERE id=? AND feed_key<>''", tid)

    @app.get("/api/admin/feeds/{tid}/records")
    def records(tid: int, request: Request):
        with db() as c:
            staff_only(request, c)
            t = tour(c, tid)
            now = int(time.time())
            current = json.loads(t["rates"])
            price_rows = []
            for r in c.execute(
                "SELECT * FROM rate_override WHERE tour=? AND source=? ORDER BY departure",
                (tid, t["feed_key"]),
            ):
                price_rows.append(
                    dict(
                        day=r["departure"],
                        original=current.get(r["departure"], {}).get("price"),
                        manual=r["price"],
                        until=r["until_at"],
                        active=r["until_at"] > now and r["departure"] in current,
                    )
                )
            return {
                "version": t["version"],
                "overrides": price_rows,
                "days": history(c, t, now),
            }

    @app.post("/api/admin/feeds/{tid}/shift")
    def shift(tid: int, request: Request, d: Shift):
        with db(True) as c:
            actor = staff_only(request, c)
            t = tour(c, tid)
            if t["version"] != d.version:
                raise HTTPException(409, "Карточка изменилась.")
            start = (int(time.time()) // 86400 + 1) * 86400
            c.execute(
                "INSERT INTO feed_shift(tour,source,active_from,minute,paused,actor) VALUES(?,?,?,?,?,?)",
                (
                    tid,
                    t["feed_key"],
                    start,
                    d.minute,
                    json.dumps(sorted(set(map(str, d.paused)))),
                    actor,
                ),
            )
            c.execute("UPDATE tours SET version=version+1 WHERE id=?", (tid,))
            return {"start": start}

    @app.post("/api/admin/feeds/{tid}/override")
    def override(tid: int, request: Request, d: Override):
        with db(True) as c:
            actor = staff_only(request, c)
            t = tour(c, tid)
            if t["version"] != d.version:
                raise HTTPException(409, "Прайс изменился.")
            day = d.departure.isoformat()
            key = tid, t["feed_key"], day
            now = datetime.now(UTC).date()
            if d.price is not None:
                if (
                    day not in json.loads(t["rates"])
                    or d.departure < now
                    or d.until is None
                    or not now
                    < d.until
                    <= min(d.departure + timedelta(days=1), now + timedelta(days=366))
                ):
                    raise HTTPException(
                        422, "Проверьте дату выезда и дату возврата к прайсу."
                    )
                end = int(
                    datetime.combine(d.until, datetime.min.time(), UTC).timestamp()
                )
                c.execute(
                    "INSERT OR REPLACE INTO rate_override VALUES(?,?,?,?,?,?)",
                    (*key, d.price, end, actor),
                )
            else:
                c.execute(
                    "DELETE FROM rate_override WHERE tour=? AND source=? AND departure=?",
                    key,
                )
            c.execute("UPDATE tours SET version=version+1 WHERE id=?", (tid,))
            return {"ok": True}
