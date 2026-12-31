"""Verified departure notes, family requests and subscriber snapshots."""

import io
import json
import subprocess
from threading import BoundedSemaphore
import time
from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, Request, Response
from PIL import Image
from pydantic import Field, model_validator

import storage
import supply
import travel_service

SCHEMA = """
CREATE TABLE IF NOT EXISTS favorite_views(
 uid INTEGER REFERENCES accounts ON DELETE CASCADE,tour_id INTEGER REFERENCES tours ON DELETE CASCADE,
 program TEXT NOT NULL, PRIMARY KEY(uid,tour_id));
INSERT OR IGNORE INTO favorite_views SELECT f.user_id,f.tour_id,t.program
 FROM favorites f JOIN tours t ON t.id=f.tour_id;
CREATE TABLE IF NOT EXISTS briefs(
 tour_id INTEGER REFERENCES tours ON DELETE CASCADE, departure TEXT,
 revision INTEGER NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(tour_id,departure));
CREATE TABLE IF NOT EXISTS departure_alerts(
 uid INTEGER REFERENCES accounts ON DELETE CASCADE,tour_id INTEGER REFERENCES tours ON DELETE CASCADE,
 departure TEXT, details TEXT NOT NULL, baseline TEXT NOT NULL, PRIMARY KEY(uid,tour_id,departure));
CREATE TABLE IF NOT EXISTS brief_queue(
  uid INTEGER, tour_id INTEGER, departure TEXT, kind TEXT NOT NULL,
  body TEXT NOT NULL, browser INTEGER NOT NULL,
  PRIMARY KEY(uid,tour_id,departure,kind),
  FOREIGN KEY(uid,tour_id,departure) REFERENCES departure_alerts(uid,tour_id,departure) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS ride_requests(
 booking INTEGER PRIMARY KEY REFERENCES orders ON DELETE CASCADE,
 revision INTEGER NOT NULL, details TEXT NOT NULL, state TEXT NOT NULL);
"""
Line = Annotated[str, Field(max_length=240)]
Text = Annotated[str, Field(max_length=240, min_length=1)]
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Count = Annotated[int, Field(strict=True, ge=0, le=10000)]
Hours = Annotated[int, Field(strict=True, ge=0, le=24)]
Day = Annotated[int, Field(strict=True, ge=1, le=100)]
Key = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,90}$")]
Rev = Annotated[int, Field(strict=True, ge=0, le=2147483647)]


class Stop(supply.Exact):
    day: Day
    title: Text
    first: Line = ""
    bring: Line = ""
    parallel: Line = ""
    reunion: Line = ""
    replacement: Line = ""
    address: Line = ""
    when: Clock | None = None
    bus: Hours | None = None
    visits: Hours | None = None
    free: Hours | None = None
    indoors: Line = ""
    city: Annotated[str, Field(max_length=80)] = ""
    phrase: Line = ""
    local: Line = ""
    task: Line = ""
    transcript: Line = ""
    back: Clock | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def checked(self):
        if (
            (self.lat is None) != (self.lon is None)
            or bool(self.parallel) != bool(self.reunion)
            or len({bool(x) for x in (self.replacement, self.address, self.when)}) > 1
            or sum(h or 0 for h in (self.bus, self.visits, self.free)) > 24
        ):
            raise ValueError()
        return self


class Picture(supply.Exact):
    day: Day
    media: Key
    alt: Text
    season: Literal["зима", "лето", "другое"]
    kind: Literal["пример номера", "номер", "панорама", "санузел", "маршрут"]
    angle: Line = ""
    threshold: Count | None = None
    rails: Line = ""
    turning: Count | None = None


class Venue(supply.Exact):
    day: Day
    name: Text
    area: Text
    kind: Literal[
        "музей", "парк", "крытый переход", "питьевой фонтанчик", "в помещении", "кафе"
    ]
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    work: Annotated[str, Field(pattern=r"^[1-7]{0,7}$")] = ""
    opens: Clock | None = None
    closes: Clock | None = None
    holidays: Line = ""
    checked: date
    source: Text

    @model_validator(mode="after")
    def valid(self):
        if (
            self.checked > date.today()
            or bool(self.opens) != bool(self.closes)
            or (self.opens and self.opens >= self.closes)
        ):
            raise ValueError()
        if self.kind in ("музей", "кафе") and not (self.work and self.opens):
            raise ValueError()
        if self.holidays:
            for item in self.holidays.split(","):
                if date.fromisoformat(item.strip()).isoformat() != item.strip():
                    raise ValueError()
        return self


class Brief(supply.Exact):
    rev: Rev
    source: Text
    checked: date
    zone: Text
    depart: Clock | None = None
    arrival: date | None = None
    checkout: Clock | None = None
    transfer: Line = ""
    region: Line = ""
    hotel: Line = ""
    address: Line = ""
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    block: Line = ""
    entry: Count | None = None
    canteen: Count | None = None
    windows: Line = ""
    road: Line = ""
    yard: Line = ""
    stage: Line = ""
    venues: list[Venue] = Field(default_factory=list, max_length=80)
    airport: Line = ""
    minimum: Count | None = None
    airportSource: Line = ""
    vehicle: Line = ""
    width: Count | None = None
    length: Count | None = None
    anchor: Line = ""
    exit: Line = ""
    beach: Hours | None = None
    days: list[Stop] = Field(default_factory=list, max_length=92)
    pictures: list[Picture] = Field(default_factory=list, max_length=40)
    contract: Line = ""
    release: datetime | None = None
    twin: Count | None = None
    rooms: Count | None = None

    @model_validator(mode="after")
    def valid(self):
        if any((self.minimum is not None, self.airport, self.airportSource)) and not (
            self.minimum and self.airport and self.airportSource
        ):
            raise ValueError()
        if self.checked > date.today() or len({s.day for s in self.days}) != len(
            self.days
        ):
            raise ValueError()
        try:
            ZoneInfo(self.zone)
        except (ValueError, ZoneInfoNotFoundError, OSError):
            raise ValueError() from None
        if self.release and (
            not self.release.tzinfo or not self.contract or self.rooms is None
        ):
            raise ValueError()
        if self.twin is not None and (self.rooms is None or self.twin > self.rooms):
            raise ValueError()
        if (self.lat is None) != (self.lon is None):
            raise ValueError()
        return self


class Follow(supply.Exact):
    people: Annotated[int, Field(strict=True, ge=1, le=12)]
    watch: bool = Field(strict=True)
    note: Line = ""
    parking: Line = ""
    journal: dict[str, Text] = Field(default_factory=dict, max_length=100)
    photos: list[Key] = Field(default_factory=list, max_length=40)
    quiet: Clock | None = None
    landingZone: Line = ""

    @model_validator(mode="after")
    def zone_ok(self):
        if self.landingZone:
            try:
                ZoneInfo(self.landingZone)
            except (ValueError, ZoneInfoNotFoundError, OSError):
                raise ValueError() from None
        if self.quiet and self.quiet >= "21:00":
            raise ValueError()
        return self

    browser: Literal["нет", "рейс", "программа", "всё"] = "нет"
    acknowledge: bool = Field(default=False, strict=True)
    remove: bool = Field(default=False, strict=True)


class Ride(supply.Exact):
    rev: Rev
    adjacent: bool = Field(strict=True)
    infant: Count
    child: Count
    booster: Count


class Decision(supply.Exact):
    rev: Rev
    state: Literal["подтверждено", "отказано"]


def ensure(test, msg="Проверьте данные.", code=422):
    if not test:
        raise HTTPException(code, msg)


def revision(row, rev):
    ensure(
        (row["revision"] if row else 0) == rev,
        "Запись изменилась. Обновите страницу.",
        409,
    )


def facts(c, tid, d):
    row = c.execute(
        "SELECT * FROM briefs WHERE tour_id=? AND departure=?", (tid, d)
    ).fetchone()
    return json.loads(row["payload"]) if row else {}


def snapshot(t, d, doc, used):
    available = (
        0
        if supply.stale(t, int(time.time()))
        else max(0, supply.rate(t, d)["capacity"] - used.get((t["id"], d), 0))
    )
    return {
        "available": available,
        "program": t["program"],
        "depart": doc.get("depart"),
        "zone": doc.get("zone"),
        "events": {
            str(s["day"]): [s["title"], s["replacement"], s["address"], s["when"]]
            for s in doc.get("days", [])
        },
    }


def notices(before, after, n):
    alerts = []

    def add(kind, s):
        alerts.append({"kind": kind, "text": s})

    if before["available"] < n <= after["available"]:
        add("места", f"Доступно мест — {after['available']}")
    if after["program"] != before["program"]:
        add("программа", before["program"] + " → " + after["program"])
    if (before["depart"] or after["depart"]) and (before["depart"], before["zone"]) != (
        after["depart"],
        after["zone"],
    ):

        def flight(x):
            return (
                (x["depart"] + " " + x["zone"]) if x["depart"] else "время не указано"
            )

        add("рейс", flight(before) + " → " + flight(after))
    for day in sorted(set(before["events"]) | set(after["events"]), key=int):

        def show(x, day=day):
            line = x["events"].get(day)
            return " · ".join(filter(None, line)) if line else "нет сведений"

        if show(before) != show(after):
            add("программа", f"День {day}. {show(before)} → {show(after)}")
    return alerts


def _events(d, p, baseline, nights, start, stamp):
    """Only the current programme version may occupy a delivery slot."""
    if not p.get("watch") or not d.get("zone"):
        return {}
    local = datetime.fromtimestamp(stamp, ZoneInfo(d["zone"]))
    n = (local.date() - date.fromisoformat(start)).days + 1
    out = {}
    if n > nights + 1:
        return out
    if (baseline.get("depart") or d.get("depart")) and (
        baseline.get("depart"),
        baseline.get("zone"),
    ) != (d.get("depart"), d.get("zone")):
        out["рейс"] = (
            ("Вылет · " + d["depart"] + " " + d["zone"])
            if d.get("depart")
            else "Время вылета отозвано"
        )
    today = next((s for s in d.get("days", []) if s["day"] == n), None)
    if local.hour >= 6 and today:
        out["утро"] = " · ".join(
            filter(
                None,
                [
                    local.date().isoformat(),
                    today["title"],
                    today.get("first"),
                    today.get("bring"),
                ],
            )
        )
    if local.hour >= 18 and n == nights and d.get("checkout"):
        out["вечер"] = " · ".join(
            filter(None, ["Завтра выселение", d["checkout"], d.get("transfer")])
        )
    t = datetime.fromtimestamp(
        stamp, ZoneInfo(p.get("landingZone") or d["zone"])
    ).strftime("%H:%M")
    quiet = p.get("quiet")
    mute = bool(quiet and (t >= "21:00" or t < quiet))
    return {
        k: (
            body,
            not mute
            and p.get("browser") in ("всё", "рейс" if k == "рейс" else "программа"),
        )
        for k, body in out.items()
    }


def sync_queue(c, tid=None, start=None, stamp=None):
    query = """SELECT a.*, t.nights,t.dates,t.active,b.payload FROM departure_alerts a
             JOIN tours t ON t.id=a.tour_id LEFT JOIN briefs b ON b.tour_id=a.tour_id AND b.departure=a.departure"""
    params = ()
    if tid is not None:
        query += " WHERE a.tour_id=? AND a.departure=?"
        params = (tid, start)
    stamp = time.time() if stamp is None else stamp
    for row in c.execute(query, params):
        key = (row["uid"], row["tour_id"], row["departure"])
        pending = (
            _events(
                json.loads(row["payload"] or "{}"),
                json.loads(row["details"]),
                json.loads(row["baseline"]),
                row["nights"],
                row["departure"],
                stamp,
            )
            if row["active"] and key[2] in json.loads(row["dates"])
            else {}
        )
        existing = {
            r[0]: (r[1], r[2])
            for r in c.execute(
                "SELECT kind,body,browser FROM brief_queue WHERE uid=? AND tour_id=? AND departure=?",
                key,
            )
        }
        for k in existing.keys() - pending.keys():
            c.execute(
                "DELETE FROM brief_queue WHERE uid=? AND tour_id=? AND departure=? AND kind=?",
                (*key, k),
            )
        for k, v in pending.items():
            if existing.get(k) != v:
                c.execute(
                    "INSERT OR REPLACE INTO brief_queue VALUES(?,?,?,?,?,?)",
                    (*key, k, *v),
                )


def tick():
    with storage.db(True) as c:
        sync_queue(c)


PRIVATE = {"contract", "rooms", "release", "twin"}


def due_rooms(c, stamp):
    """Enumerate verified open contracts whose release falls in the next 24 hours."""
    items = []
    for row in c.execute(
        """SELECT b.*,t.title FROM briefs b JOIN tours t ON b.tour_id=t.id WHERE t.active=1
      AND EXISTS(SELECT 1 FROM json_each(t.dates) WHERE value=b.departure) AND json_extract(b.payload,'$.rooms')>0
      AND unixepoch(json_extract(b.payload,'$.release')) BETWEEN ? AND ? ORDER BY unixepoch(json_extract(b.payload,'$.release'))""",
        (stamp, stamp + 86400),
    ):
        d = json.loads(row["payload"])
        items.append(
            dict(
                id=row["tour_id"],
                day=row["departure"],
                title=row["title"],
                contract=d["contract"],
                rooms=d["rooms"],
                checked=d["checked"],
                release=d["release"],
            )
        )
    return items


_voice_slots = BoundedSemaphore(2)


def narration(stop):
    # Same string for the recording and accessible transcript. Never invent facts.
    return stop.get("transcript", "").strip() or stop["title"].strip()


def narrate(text):
    ensure(
        _voice_slots.acquire(blocking=False), "Озвучка занята, повторите позже.", 429
    )
    try:
        # Only prepublished short texts. No shell, SSML, filenames or network.
        wav = subprocess.run(
            ["espeak-ng", "-v", "ru", "-b", "1", "--stdout", "--stdin"],
            input=text.encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=6,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(503, "Синтез речи недоступен. Сохраните текст.") from None
    finally:
        _voice_slots.release()
    ensure(
        44 < len(wav) <= 8 * 1024 * 1024
        and wav[:4] == b"RIFF"
        and wav[8:12] == b"WAVE"
        and wav[36:40] == b"data",
        "Не удалось записать остановку.",
        422,
    )
    # stdout is non-seekable, so eSpeak writes placeholder chunk lengths.
    return (
        wav[:4]
        + (len(wav) - 8).to_bytes(4, "little")
        + wav[8:40]
        + (len(wav) - 44).to_bytes(4, "little")
        + wav[44:]
    )


def register(app, staff_only, session, owner, limit):
    def get_tour(c, tid, d):
        ensure(0 < tid < 2**63)
        t = c.execute("SELECT * FROM tours WHERE id=? AND active=1", (tid,)).fetchone()
        ensure(t and d in json.loads(t["dates"]), "Заезд не найден.", 404)
        return t

    @app.get("/api/brief/{tid}/{start}/audio/{number}")
    def audio(request: Request, tid: int, start: date, number: int, rev: int):
        with storage.db() as c:
            actor = session(request, c)
            ensure(actor["user_id"], "Войдите в кабинет.", 401)
            day = start.isoformat()
            get_tour(c, tid, day)
            if start < date.today() and actor["role"] != "staff":
                ensure(
                    c.execute(
                        "SELECT 1 FROM departure_alerts WHERE uid=? AND tour_id=? AND departure=?",
                        (actor["user_id"], tid, day),
                    ).fetchone(),
                    "Заезд не найден.",
                    404,
                )
            row = c.execute(
                "SELECT revision,payload FROM briefs WHERE tour_id=? AND departure=?",
                (tid, day),
            ).fetchone()
            ensure(row and row["revision"] == rev, "Обновите путевой лист.", 409)
            stop = next(
                (s for s in json.loads(row["payload"])["days"] if s["day"] == number),
                None,
            )
            ensure(stop and narration(stop), "Остановка не найдена.", 404)
        limit(request, "brief_audio", 120)
        return Response(narrate(narration(stop)), media_type="audio/wav")

    @app.post("/api/admin/brief/{tid}/{start}")
    def publish(request: Request, tid: int, start: date, d: Brief):
        with storage.db(True) as c:
            staff_only(request, c)
            day = start.isoformat()
            t = get_tour(c, tid, day)
            ensure(
                (
                    not d.arrival
                    or timedelta(days=t["nights"])
                    <= d.arrival - start
                    <= timedelta(days=t["nights"] + 3)
                )
                and all(
                    x.day <= t["nights"] + 1 for x in d.days + d.pictures + d.venues
                )
            )
            allowed = set(storage.IMAGES) | {
                r[0] for r in c.execute("SELECT id FROM media")
            }
            allowed -= travel_service.restricted_photos(c)
            ensure(
                all(x.media in allowed for x in d.pictures),
                "Проверьте права на снимки.",
            )
            revision(
                c.execute(
                    "SELECT revision FROM briefs WHERE tour_id=? AND departure=?",
                    (tid, day),
                ).fetchone(),
                d.rev,
            )
            d.rev += 1
            c.execute(
                "INSERT OR REPLACE INTO briefs VALUES(?,?,?,?)",
                (tid, day, d.rev, d.model_dump_json()),
            )
            sync_queue(c, tid, day)
        return {"rev": d.rev}

    @app.post("/api/favorites/{tid}/seen")
    def viewed(request: Request, tid: int, version: int):
        with storage.db(True) as c:
            uid = session(request, c)["user_id"]
            ensure(uid, "Войдите в кабинет.", 401)
            ensure(0 < tid < 2**63 and 0 < version < 2**63)
            row = c.execute(
                """SELECT t.program,t.version FROM tours t JOIN favorites f ON t.id=f.tour_id
                WHERE t.id=? AND t.active=1 AND f.user_id=?""",
                (tid, uid),
            ).fetchone()
            ensure(row, "Запись не найдена.", 404)
            ensure(row["version"] == version, "Обновите программу.", 409)
            c.execute(
                "INSERT OR REPLACE INTO favorite_views VALUES(?,?,?)",
                (uid, tid, row["program"]),
            )
            return {"ok": True}

    @app.get("/api/brief/inbox")
    def inbox(request: Request):
        with storage.db() as c:
            uid = session(request, c)["user_id"]
            ensure(uid, "Войдите в кабинет.", 401)
            return [
                dict(r)
                for r in c.execute(
                    """SELECT q.tour_id,q.departure,q.kind,q.body,q.browser,t.title
                FROM brief_queue q JOIN tours t ON t.id=q.tour_id JOIN departure_alerts a
                ON a.uid=q.uid AND a.tour_id=q.tour_id AND a.departure=q.departure
                WHERE q.uid=? AND t.active=1 AND EXISTS(SELECT 1 FROM json_each(t.dates) WHERE value=q.departure)
                ORDER BY q.departure,q.tour_id,q.kind""",
                    (uid,),
                )
            ]

    @app.get("/api/brief")
    def dashboard(request: Request):
        with storage.db() as c:
            s = session(request, c)
            staff = s["role"] == "staff"
            uid = s["user_id"]
            ensure(uid, "Войдите в кабинет.", 401)
            used = supply.inventory(c)
            hidden = travel_service.restricted_photos(c)
            photos = set(storage.IMAGES) | {
                r[0] for r in c.execute("SELECT id FROM media")
            }
            saved = {
                (r["tour_id"], r["departure"]): r
                for r in c.execute("SELECT * FROM departure_alerts WHERE uid=?", (uid,))
            }
            briefs = {
                (r["tour_id"], r["departure"]): r["payload"]
                for r in c.execute("SELECT * FROM briefs")
            }
            permitted = photos - hidden
            results = []
            for t in c.execute("SELECT * FROM tours WHERE active=1 ORDER BY title"):
                t = {**dict(t), "rates": json.loads(t["rates"])}
                for day in json.loads(t["dates"]):
                    if (
                        day < date.today().isoformat()
                        and (t["id"], day) not in saved
                        and not staff
                    ):
                        continue
                    doc = json.loads(briefs.get((t["id"], day), "{}"))
                    if doc:
                        doc["pictures"] = [
                            pic for pic in doc["pictures"] if pic["media"] in permitted
                        ]
                    old = saved.get((t["id"], day))
                    prev = json.loads(old["details"]) if old else {}
                    snap = snapshot(t, day, doc, used)
                    alerts = (
                        notices(json.loads(old["baseline"]), snap, prev["people"])
                        if prev.get("watch")
                        else []
                    )
                    if not staff:
                        for k in PRIVATE:
                            doc.pop(k, None)
                    cap = supply.rate(t, day)["capacity"]
                    reason = (
                        "тариф просрочен"
                        if supply.stale(t, int(time.time()))
                        else ("запрет поставщика" if t["feed_key"] else "квота закрыта")
                        if cap == 0
                        else "распродано или удерживается"
                        if not snap["available"]
                        else "открыто"
                    )
                    results.append(
                        {
                            "id": t["id"],
                            "title": t["title"],
                            "day": day,
                            "nights": t["nights"],
                            "available": snap["available"],
                            "details": prev,
                            "alerts": alerts,
                            "doc": doc,
                            "narration": {
                                s["day"]: narration(s) for s in doc.get("days", [])
                            },
                            "reason": reason if staff else "",
                        }
                    )
            bookings = []
            for row in c.execute(
                """SELECT o.code,o.title,o.start,o.people,o.id,r.details,r.revision,r.state AS answer FROM orders o LEFT JOIN ride_requests r ON o.id=r.booking WHERE o.state IN ('new','contact','confirmed') AND (o.user_id=? OR (? AND r.booking IS NOT NULL))""",
                (uid, staff),
            ):
                bookings.append(
                    {
                        "code": row["code"],
                        "title": row["title"],
                        "day": row["start"],
                        "people": row["people"],
                        "details": json.loads(row["details"]) if row["details"] else {},
                        "rev": row["revision"] or 0,
                        "state": row["answer"],
                    }
                )
            return {
                "staff": staff,
                "pictures": sorted(photos - hidden) if staff else [],
                "results": results,
                "bookings": bookings,
            }

    @app.post("/api/brief/{tid}/{start}")
    def follow(request: Request, tid: int, start: date, d: Follow):
        with storage.db(True) as c:
            uid = session(request, c)["user_id"]
            ensure(uid, "Войдите в кабинет.", 401)
            day = start.isoformat()
            ensure(0 < tid < 2**63)
            key = (uid, tid, day)
            if d.remove:
                c.execute(
                    "DELETE FROM departure_alerts WHERE uid=? AND tour_id=? AND departure=?",
                    key,
                )
                return {"removed": True}
            t = get_tour(c, tid, day)
            doc = facts(c, tid, day)
            ensure(
                all(k in {str(i) for i in range(1, t["nights"] + 2)} for k in d.journal)
            )
            d.photos = [
                k
                for k in d.photos
                if k in {p["media"] for p in doc.get("pictures", [])}
            ]
            old = c.execute(
                "SELECT * FROM departure_alerts WHERE uid=? AND tour_id=? AND departure=?",
                key,
            ).fetchone()
            prior = json.loads(old["details"]) if old else {}
            baseline = (
                old["baseline"]
                if not d.acknowledge
                and prior.get("watch")
                and d.watch
                and prior["people"] == d.people
                else json.dumps(snapshot(t, day, doc, supply.inventory(c)))
            )
            c.execute(
                "INSERT OR REPLACE INTO departure_alerts VALUES(?,?,?,?,?)",
                (*key, d.model_dump_json(exclude={"acknowledge", "remove"}), baseline),
            )
            sync_queue(c, tid, day)
        return {"saved": True}

    @app.post("/api/ride/{code}")
    def ride(request: Request, code: str, d: Ride):
        with storage.db(True) as c:
            s = session(request, c)
            o = c.execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()
            ensure(o and s["user_id"] and owner(s, o), "Заявка не найдена.", 404)
            ensure(
                o["state"] in ("new", "contact", "confirmed")
                and d.infant + d.child + d.booster <= o["people"]
                and (d.adjacent or d.infant + d.child + d.booster > 0)
            )
            revision(
                c.execute(
                    "SELECT revision FROM ride_requests WHERE booking=?", (o["id"],)
                ).fetchone(),
                d.rev,
            )
            c.execute(
                "INSERT OR REPLACE INTO ride_requests VALUES(?,?,?,'запрошено')",
                (o["id"], d.rev + 1, d.model_dump_json()),
            )
        return {"saved": True}

    @app.post("/api/admin/ride/{code}")
    def decision(request: Request, code: str, d: Decision):
        with storage.db(True) as c:
            staff_only(request, c)
            cur = c.execute(
                """UPDATE ride_requests SET state=?,revision=revision+1 WHERE booking=(SELECT id FROM orders WHERE code=? AND state IN ('new','contact','confirmed')) AND revision=? AND state='запрошено'""",
                (d.state, code, d.rev),
            )
            ensure(cur.rowcount == 1, "Запрос изменился. Обновите страницу.", 409)
        return {"saved": True}

    @app.get("/api/brief-thumb/{media}")
    def thumb(media: Key, request: Request):
        with storage.db() as c:
            ensure(session(request, c)["user_id"], "Войдите в кабинет.", 401)
            if media in travel_service.restricted_photos(c):
                return travel_service.fallback_photo()
            if media in storage.IMAGES:
                raw = (storage.BASE / "public/img" / (media + ".webp")).read_bytes()
            else:
                row = c.execute(
                    "SELECT content FROM media WHERE id=?", (media,)
                ).fetchone()
                ensure(row, "Фото не найдено.", 404)
                raw = row[0]
        with Image.open(io.BytesIO(raw)) as img:
            img.thumbnail((270, 180))
            out = io.BytesIO()
            img.save(out, format="WEBP", quality=65)
        return Response(
            out.getvalue(),
            media_type="image/webp",
            headers={"Cache-Control": "no-store"},
        )


def saved_updates(c, uid):
    if not uid:
        return {}
    rows = c.execute(
        """SELECT t.id,t.program AS current,v.program AS previous FROM favorite_views v
        JOIN favorites f ON f.user_id=v.uid AND f.tour_id=v.tour_id
        JOIN tours t ON t.id=v.tour_id WHERE v.uid=? AND t.active=1 AND t.program<>v.program""",
        (uid,),
    )
    return {r["id"]: r["previous"] for r in rows}


def sync_saved(c, uid):
    c.execute(
        """DELETE FROM favorite_views WHERE uid=? AND NOT EXISTS
         (SELECT 1 FROM favorites f WHERE f.user_id=uid AND f.tour_id=favorite_views.tour_id)""",
        (uid,),
    )
    c.execute(
        """INSERT OR IGNORE INTO favorite_views SELECT f.user_id,f.tour_id,t.program
        FROM favorites f JOIN tours t ON t.id=f.tour_id WHERE f.user_id=?""",
        (uid,),
    )
