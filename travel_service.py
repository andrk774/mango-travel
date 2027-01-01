"""Trip documents, service changes and controlled release of trip information.

A cost allocation is a separate, append-only statement. It never mutates
the price of an accepted order, its payment intent or its original voucher.
"""

import base64
import hashlib
import json
import re
import secrets
import threading
import time
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from starlette.concurrency import run_in_threadpool

import storage
import supply
import trip_options
from storage import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS trip_split(
    code TEXT PRIMARY KEY REFERENCES orders(code),
    company INTEGER NOT NULL CHECK(company>0), upgrade INTEGER NOT NULL CHECK(upgrade>0),
    created INTEGER NOT NULL, company_by INTEGER REFERENCES accounts, personal_by INTEGER REFERENCES accounts);
CREATE TABLE IF NOT EXISTS trip_documents(
    id INTEGER PRIMARY KEY, code TEXT NOT NULL REFERENCES orders(code),
    event TEXT NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL, stamp INTEGER NOT NULL,
    amount INTEGER NOT NULL, total INTEGER NOT NULL, actor INTEGER NOT NULL REFERENCES accounts,
    UNIQUE(code,event));
CREATE TABLE IF NOT EXISTS demo_reimbursements(
 id INTEGER PRIMARY KEY, doc INTEGER NOT NULL REFERENCES trip_documents ON DELETE CASCADE,
 event TEXT UNIQUE NOT NULL, amount INTEGER NOT NULL, actor INTEGER REFERENCES accounts, stamp INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS trip_flights(
    id INTEGER PRIMARY KEY, code TEXT NOT NULL REFERENCES orders(code),
    previous TEXT NOT NULL, proposed TEXT NOT NULL, flight TEXT NOT NULL,
    excerpt TEXT NOT NULL, start_offset INTEGER NOT NULL, created INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('draft','proposed','accepted','declined')),
    manager INTEGER NOT NULL REFERENCES accounts, decided INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS one_trip_proposal ON trip_flights(code)
    WHERE status IN ('draft','proposed');
CREATE INDEX IF NOT EXISTS trip_flight_order ON trip_flights(code,id);
CREATE TABLE IF NOT EXISTS trip_handoff(
    digest TEXT PRIMARY KEY, owner INTEGER UNIQUE NOT NULL REFERENCES accounts ON DELETE CASCADE,
    route TEXT NOT NULL, departure TEXT NOT NULL, arrival TEXT NOT NULL,
    granted INTEGER NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS trip_batches(
    id INTEGER PRIMARY KEY, agency INTEGER NOT NULL REFERENCES accounts,
    created INTEGER NOT NULL, cancelled INTEGER);
CREATE TABLE IF NOT EXISTS trip_drafts(
    batch INTEGER NOT NULL REFERENCES trip_batches ON DELETE CASCADE,
    tour INTEGER NOT NULL REFERENCES tours, source_version INTEGER NOT NULL,
    content TEXT, PRIMARY KEY(batch,tour));
CREATE INDEX IF NOT EXISTS trip_pending ON trip_drafts(batch) WHERE content IS NULL;
CREATE TABLE IF NOT EXISTS trip_rights(
    id INTEGER PRIMARY KEY, photo TEXT NOT NULL, holder TEXT NOT NULL,
    channel TEXT NOT NULL, expires INTEGER NOT NULL, stamp INTEGER NOT NULL,
    actor INTEGER NOT NULL REFERENCES accounts);
CREATE INDEX IF NOT EXISTS trip_photo_history ON trip_rights(photo, id);
CREATE TABLE IF NOT EXISTS trip_meeting(
    tour INTEGER NOT NULL REFERENCES tours, departure TEXT NOT NULL,
    contact INTEGER NOT NULL REFERENCES accounts,
    representative TEXT NOT NULL, place TEXT NOT NULL, moment TEXT NOT NULL,
    backup TEXT NOT NULL, approved INTEGER NOT NULL REFERENCES accounts,
    changed INTEGER NOT NULL, PRIMARY KEY(tour,departure));
CREATE TRIGGER IF NOT EXISTS trip_end_meeting AFTER UPDATE OF state ON orders
WHEN OLD.state='confirmed' AND NEW.state<>'confirmed' BEGIN
    DELETE FROM trip_meeting WHERE tour=OLD.tour_id AND departure=OLD.start
    AND NOT EXISTS (SELECT 1 FROM orders WHERE tour_id=OLD.tour_id
                    AND start=OLD.start AND state='confirmed');
END;
"""


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Allocation(Input):
    company: int = Field(strict=True, gt=0, le=120_000_000)
    upgrade: int = Field(strict=True, gt=0, le=120_000_000)


class Reimburse(Input):
    event: str=Field(pattern=r"^[a-zA-Z0-9_-]{8,64}$")
    amount:int=Field(strict=True,gt=0,le=120_000_000)

class Correction(Input):
    event: str = Field(pattern=r"^[a-zA-Z0-9_-]{8,64}$")
    amount: int = Field(strict=True, gt=0, le=120_000_000)
    label: str = Field(min_length=2, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$")


class FlightLetter(Input):
    message: str = Field(min_length=3, max_length=6000)
    old: str = Field(default="", max_length=35)
    new: str = Field(default="", max_length=35)


class Decision(Input):
    accept: StrictBool


class Handoff(Input):
    tour: int = Field(strict=True, gt=0, le=2147483647)
    departure: date
    consent: StrictBool


class HandoffNumber(Input):
    number: str = Field(pattern=r"^[0-9]{16}$")


class Batch(Input):
    tours: list[Annotated[int, Field(strict=True)]] = Field(
        min_length=1, max_length=1000, strict=True
    )


class Question(Input):
    topic: Literal["departure", "price", "includes", "meeting"]


class Rights(Input):
    photo: str = Field(min_length=1, max_length=100)
    holder: str = Field(min_length=2, max_length=150)
    channel: Literal["public", "internal"]
    expires: int = Field(strict=True, ge=0, le=4102444800)


class Meeting(Input):
    email: str = Field(min_length=5, max_length=180)
    representative: str = Field(min_length=2, max_length=90)
    place: str = Field(min_length=2, max_length=200)
    moment: str = Field(max_length=35)
    backup: str = Field(min_length=4, max_length=100)


def now():
    return int(time.time())


def require(condition, message="Данные недоступны.", status=404):
    if not condition:
        raise HTTPException(status, message)


def row(c, sql, *args):
    obj = c.execute(sql, args).fetchone()
    require(obj)
    return dict(obj)


def account(s):
    require(s["role"] == "client", "Войдите в кабинет туриста.", 403)
    return s["user_id"]


def order(c, code):
    return row(c, "SELECT * FROM orders WHERE code=?", code)


def confirmed(o):
    require(o["state"] == "confirmed", "Нужна действующая подтверждённая бронь.", 409)


def clock(text):
    # Explicit offset is required even when the original and proposed zone match.
    require(
        re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d[+-](?:0\d|1[0-4]):[0-5]\d", text),
        "Укажите дату и местное время с часовым поясом, например 2030-06-10T09:30+03:00.",
        422,
    )
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise HTTPException(422, "Проверьте дату и время.") from exc
    require(abs(dt.utcoffset()) <= timedelta(hours=14), "Проверьте часовой пояс.", 422)
    return dt


def doc(c, code, event):
    return row(
        c,
        "SELECT id,code,event,kind,label,amount,total,stamp FROM trip_documents WHERE code=? AND event=?",
        code,
        event,
    )


def awaiting_payment(o):
    return o["pay_key"] is not None and not o["paid"]


def write_doc(c, o, event, kind, label, amount, total, actor):
    # The caller holds BEGIN IMMEDIATE across the read and insertion.
    # Replaying a previously committed document never reaches this check.
    if amount < 0:
        held = trip_options.hold(c, o["code"])
        require(not held or not held["settled"], "Учебный расчёт уже закрыт.", 409)
        require(
            not awaiting_payment(o),
            "Дождитесь сверки начатой оплаты перед изменением суммы.",
            409,
        )
        require(
            not c.execute(
                "SELECT 1 FROM supplier_advances WHERE code=? AND returned IS NULL AND amount>?",
                (o["code"], total),
            ).fetchone(),
            "Сначала сверьте аванс поставщику. Он превышает новую сумму брони.",
            409,
        )
    c.execute(
        """INSERT INTO trip_documents(code,event,kind,label,amount,total,stamp,actor)
        VALUES(?,?,?,?,?,?,?,?)""",
        (o["code"], event, kind, label, amount, total, now(), actor),
    )
    return doc(c, o["code"], event)


def net(c, o):
    return (
        o["total"]
        + c.execute(
            "SELECT coalesce(sum(amount),0) FROM trip_documents WHERE code=? AND amount<0",
            (o["code"],),
        ).fetchone()[0]
    )


# Two-character airline designators can contain either Latin or Cyrillic
# letters and at most one digit. Preserve original offsets across case changes.
_FLIGHT = re.compile(
    r"(?<!\w)([A-Za-zА-Яа-яЁё]{2}|[A-Za-zА-Яа-яЁё][0-9]|[0-9][A-Za-zА-Яа-яЁё])"
    r"[ \t\u00A0-]?([0-9]{1,4})(?!\w)"
)
# Some real airline codes also occur as words before dates in emails.
_DATE_WORDS = re.compile(
    r"TO|IN|ON|AT|BY|OR|OF|IS|AM|PM|AS|NO|IT|WE|US|DO|ОТ|НА|ДО|ИЗ|ПО|ЗА|ВО|СО|КО"
)
_DATE_SUFFIX = re.compile(
    r"[:./-][0-9]|\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|янв|фев|мар|апр|мая|июн|июл|авг|сен|окт|ноя|дек)",
    re.IGNORECASE,
)


def flight_excerpt(message):
    # Return only a literal fragment, never the body of a supplier email.
    matches = {}
    for match in _FLIGHT.finditer(message):
        airline, number = match[1].upper(), match[2]
        # "Flight on 17 Nov" is a date. Keep explicit designators
        # such as "TO 1245" and compact or hyphenated flight numbers.
        if (
            _DATE_WORDS.fullmatch(airline)
            and match[0][2].isspace()
            and (not match[1].isupper() or _DATE_SUFFIX.match(message, match.end()))
        ):
            continue
        matches.setdefault(airline + number, match)
    if len(matches) != 1:
        return None
    flight, m = next(iter(matches.items()))
    return {"flight": flight, "excerpt": m[0], "start_offset": m.start()}


def meeting_for(c, o):
    if o["state"] != "confirmed":
        return None
    view = c.execute(
        """SELECT m.representative,m.place,m.moment,m.backup,m.changed
    FROM trip_meeting m JOIN accounts a ON a.id=m.contact WHERE m.tour=?
    AND m.departure=? AND a.role='client'""",
        (o["tour_id"], o["start"]),
    ).fetchone()
    return dict(view) if view else None


def active_booking(c, s, code, owner):
    account(s)
    o = order(c, code)
    require(owner(s, o))
    confirmed(o)
    return o


def service_state(c, o, staff):
    code = o["code"]
    split = c.execute(
        """SELECT company,upgrade,company_by IS NOT NULL AS approved_company,
    personal_by IS NOT NULL AS approved_personal FROM trip_split WHERE code=?""",
        (code,),
    ).fetchone()
    docs = [
        dict(r)
        for r in c.execute(
            """SELECT id,event,kind,label,amount,total,stamp FROM trip_documents
        WHERE code=? ORDER BY id""",
            (code,),
        )
    ]
    if storage.DEMO:
        parts={}
        for p in c.execute("""SELECT a.id,a.amount,a.doc FROM demo_reimbursements a JOIN trip_documents d ON a.doc=d.id WHERE d.code=? ORDER BY a.id""",(code,)):
            parts.setdefault(p[2],[]).append({"id":p[0],"amount":p[1],"doc":p[2]})
        for x in docs:
            if x["kind"]=="adjust":
                x["parts"]=parts.get(x["id"],[])
    fields = "id,flight,previous,proposed,status"
    if staff:
        fields += ",excerpt,start_offset"
    changes = [
        dict(r)
        for r in c.execute(
            f"""SELECT {fields} FROM trip_flights WHERE code=?
      AND (decided IS NOT NULL OR ?) ORDER BY id DESC LIMIT 10""",
            (code, staff),
        )
    ]
    held = trip_options.hold(c, code)
    return {
        "code": code,
        "total": o["total"],
        "hold": held,
        "dialog_id":o["id"],
        "can_reserve": bool(
            storage.DEMO
            and not staff
            and o["state"] == "confirmed"
            and not (held or o["pay_key"] or o["payment"] or o["paid"])
            and not c.execute(
                "SELECT 1 FROM metadata WHERE key=?", ("route:" + code,)
            ).fetchone()
        ),
        "pause": trip_options.pause_view(c, o)
        if not staff and o["state"] == "confirmed"
        else None,
        "start": o["start"],
        "title": o["title"],
        "state": o["state"],
        "net": net(c, o),
        "allocation": dict(split) if split else None,
        "client_owned": bool(o["client_owned"]),
        "awaiting_payment": awaiting_payment(o),
        "documents": docs,
        "changes": changes,
        "meeting": meeting_for(c, o) if not staff else None,
    }


def agency_batches(c, actor):
    return [
        dict(
            b,
            drafts=[
                dict(d)
                for d in c.execute(
                    """SELECT tour,content FROM trip_drafts
        WHERE batch=? AND content IS NOT NULL ORDER BY tour""",
                    (b["id"],),
                )
            ],
        )
        for b in c.execute(
            """WITH batches AS (
                SELECT b.id,b.cancelled,count(*) AS size,count(d.content) AS done
                FROM trip_batches b JOIN trip_drafts d ON d.batch=b.id
                WHERE agency=? GROUP BY b.id
            )
            SELECT * FROM batches WHERE (cancelled IS NULL AND done<size)
                OR id IN (SELECT id FROM batches WHERE cancelled IS NOT NULL OR done=size
                          ORDER BY id DESC LIMIT 10)
            ORDER BY id DESC""",
            (actor,),
        )
    ]


def draft_text(tour):
    return f"{tour['title']} · {tour['place']}, {tour['country']}. {tour['nights']} ноч. {tour['includes'][:420]}"


def process_batch():
    # No DB lock across text preparation. Concurrent workers can compute the
    # same draft, but only one may store it and cancellation wins over a late result.
    with db() as c:
        task = c.execute("""SELECT t.*,d.batch,d.source_version FROM trip_drafts d JOIN tours t ON t.id=d.tour
          JOIN trip_batches b ON b.id=d.batch JOIN accounts a ON a.id=b.agency
          WHERE a.role='staff' AND b.cancelled IS NULL AND d.content IS NULL
          ORDER BY b.id,d.tour LIMIT 1""").fetchone()
    if not task:
        return False
    content = draft_text(task)
    with db(True) as c:
        c.execute(
            """UPDATE trip_drafts SET content=CASE
            WHEN source_version=(SELECT version FROM tours WHERE id=trip_drafts.tour) THEN ?
            ELSE 'Карточка изменилась. Создайте новый пакет.' END
            WHERE batch=? AND tour=? AND content IS NULL
        AND EXISTS(SELECT 1 FROM trip_batches b JOIN accounts a ON b.agency=a.id WHERE b.id=? AND b.cancelled IS NULL AND a.role='staff')""",
            (content, task["batch"], task["id"], task["batch"]),
        )
    return True


URGENT = threading.BoundedSemaphore(4)


def urgent_answer(c, o, topic):
    if topic == "meeting":
        details = meeting_for(c, o)
        return (
            " · ".join(
                details[k] for k in ("representative", "place", "moment", "backup")
            )
            if details
            else "Встречающий пока не назначен."
        )
    if topic == "departure":
        dt = c.execute(
            "SELECT flight,proposed FROM trip_flights WHERE code=? AND status='accepted' ORDER BY id DESC LIMIT 1",
            (o["code"],),
        ).fetchone()
        return (
            f"{dt['flight']} · {dt['proposed']}"
            if dt
            else f"{o['route']} · {o['start']}"
        )
    if topic == "price":
        return f"По договору {o['total']} ₽. По учётным документам {net(c, o)} ₽."
    return o["includes"]


PLACEHOLDER = "upload-unavailable"


def restricted_photos(c):
    latest = c.execute("""SELECT photo,channel,expires FROM trip_rights
        WHERE id IN (SELECT max(id) FROM trip_rights GROUP BY photo)""")
    records = {r["photo"]: r for r in latest}
    stamp = now()
    unavailable = {
        k
        for k, r in records.items()
        if r["channel"] != "public" or r["expires"] <= stamp
    }
    # Demo uploads and the bundled Unsplash images are pre-existing examples.
    # In a live catalogue new uploads require a rights record before publication.
    if not storage.DEMO:
        unavailable.update(
            r["id"] for r in c.execute("SELECT id FROM media") if r["id"] not in records
        )
    return unavailable


def fallback_photo():
    return FileResponse(
        storage.BASE / "public/logo.svg",
        media_type="image/svg+xml",
        headers={"Cache-Control": "no-store"},
    )


def hidden_from(c, request, session, key):
    return key in restricted_photos(c) and session(request, c)["role"] != "staff"


class LicensedStaticFiles(StaticFiles):
    def __init__(self, *, session, **kwargs):
        self.session = session
        super().__init__(**kwargs)

    async def get_response(self, path, scope):
        if not (path.startswith("img/") and path.endswith(".webp")):
            return await super().get_response(path, scope)

        def check():
            with db() as c:
                return hidden_from(c, Request(scope), self.session, path[4:-5])

        if await run_in_threadpool(check):
            return fallback_photo()
        response = await super().get_response(path, scope)
        # Minimal runtime images can lack the system MIME map for WebP.
        if isinstance(response, FileResponse):
            response.headers["Content-Type"] = "image/webp"
        response.headers["Cache-Control"] = "private, no-store"
        return response


def register(app, staff_only, session, owner):
    _register_documents(app, staff_only, session, owner)
    _register_service(app, staff_only, session, owner)
    _register_work(app, staff_only, session, owner)
    _register_options(app, staff_only, session, owner)


def vault_id(s):
    # Session-bound, public storage namespace. Never used for authentication.
    if s["role"] == "client":
        return hashlib.sha256(("travel-vault:" + s["digest"]).encode()).hexdigest()
    return None


def _register_options(app, staff_only, session, owner):
    @app.post("/api/trip/{code}/reserve")
    def reserve(request: Request, code: str, d: trip_options.ConfirmedAmount):
        require(storage.DEMO)
        require(d.consent, "Подтвердите учебный резерв.", 422)
        with db(True) as c:
            s = session(request, c)
            o = active_booking(c, s, code, owner)
            return trip_options.reserve(c, o, s["user_id"], d.amount, net(c, o))

    @app.post("/api/trip/{code}/settle")
    def settle(request: Request, code: str, d: trip_options.ConfirmedAmount):
        require(storage.DEMO)
        require(d.consent, "Подтвердите итоговую сумму.", 422)
        with db(True) as c:
            uid = staff_only(request, c)
            o = order(c, code)
            confirmed(o)
            return trip_options.settle(c, o, uid, d.amount, net(c, o))

    @app.post("/api/trip/{code}/pause")
    def pause(request: Request, code: str, d: trip_options.Pause):
        with db(True) as c:
            o = active_booking(c, session(request, c), code, owner)
            return trip_options.prepare_pause(c, o, d)

    @app.post("/api/trip/{code}/pause/remove")
    def forget(request: Request, code: str, d: trip_options.DraftVersion):
        with db(True) as c:
            o = active_booking(c, session(request, c), code, owner)
            trip_options.remove_pause(c, o, d)
            return {"ok": True}

    @app.post("/api/trip/{code}/offline")
    def offline(request: Request, code: str):
        from documents import pdf
        from supplier_safety import issue_voucher

        with db() as c:
            s = session(request, c)
            o = active_booking(c, s, code, owner)
        # PDF rendering is outside the write transaction. Revalidate the owner,
        # session and document version before releasing any data to the client.
        payload = pdf(o, "voucher")
        with db(True) as c:
            fresh = session(request, c)
            current = active_booking(c, fresh, code, owner)
            require(
                fresh["digest"] == s["digest"] and current["version"] == o["version"],
                "Сессия или бронь изменилась. Обновите страницу.",
                409,
            )
            issue_voucher(c, code)
            return {
                "vault": vault_id(fresh),
                "checked": now(),
                "code": code,
                "title": o["title"],
                "route": o["route"],
                "departure": urgent_answer(c, o, "departure"),
                "meeting": meeting_for(c, o),
                "support": o["support"],
                "pdf": base64.b64encode(payload).decode("ascii"),
            }


def _register_documents(app, staff_only, session, owner):
    @app.get("/api/trip")
    def overview(request: Request):
        with db() as c:
            s = session(request, c)
            employee = s["role"] == "staff"
            if not employee:
                account(s)
            orders = [
                service_state(c, o, employee)
                for o in c.execute(
                    """SELECT o.*, a.role='client' AS client_owned
              FROM orders o LEFT JOIN accounts a ON a.id=o.user_id
              WHERE (? OR o.user_id=?) AND o.state IN ('confirmed','completed') ORDER BY o.id DESC""",
                    (employee, s["user_id"]),
                )
            ]
            if employee:
                return {
                    "orders": orders,
                    "batches": agency_batches(c, s["user_id"]),
                    "photos": storage.IMAGES
                    + [x[0] for x in c.execute("SELECT id FROM media")],
                    "archive": [
                        dict(r)
                        for r in c.execute(
                            "SELECT photo,holder,channel,expires,stamp FROM trip_rights ORDER BY id DESC"
                        )
                    ],
                }
            groups = [
                dict(m)
                for m in c.execute(
                    """SELECT m.tour,m.departure,m.place,m.moment,t.title
               FROM trip_meeting m JOIN tours t ON m.tour=t.id
               WHERE contact=? AND departure>=? AND EXISTS(
               SELECT 1 FROM orders WHERE tour_id=m.tour AND start=m.departure AND state='confirmed')
               ORDER BY departure""",
                    (s["user_id"], date.today().isoformat()),
                )
            ]
            return {"orders": orders, "groups": groups}

    @app.post("/api/trip/{code}/allocation")
    def allocate(request: Request, code: str, d: Allocation):
        with db(True) as c:
            staff_only(request, c)
            o = order(c, code)
            confirmed(o)
            require(
                c.execute(
                    "SELECT 1 FROM accounts WHERE id=? AND role='client'",
                    (o["user_id"],),
                ).fetchone(),
                "Заказ должен принадлежать туристу с личным кабинетом.",
                409,
            )
            require(
                d.company + d.upgrade == o["total"] == net(c, o),
                "Доли должны соответствовать неизменной сумме брони.",
                409,
            )
            ready = c.execute(
                "SELECT * FROM trip_split WHERE code=?", (code,)
            ).fetchone()
            if ready:
                require(
                    (d.company, d.upgrade) == (ready["company"], ready["upgrade"]),
                    "Доли уже зафиксированы.",
                    409,
                )
            else:
                c.execute(
                    "INSERT INTO trip_split(code,company,upgrade,created) VALUES(?,?,?,?)",
                    (code, d.company, d.upgrade, now()),
                )
            return {"ok": True}

    @app.post("/api/trip/{code}/approve/{part}")
    def approve(request: Request, code: str, part: Literal["company", "personal"]):
        with db(True) as c:
            if part == "company":
                uid = staff_only(request, c)
                o = order(c, code)
                confirmed(o)
            else:
                s = session(request, c)
                uid = account(s)
                o = active_booking(c, s, code, owner)
            split = row(c, "SELECT * FROM trip_split WHERE code=?", code)
            field = part + "_by"
            if split[field] is not None:
                return doc(c, code, part)
            amount = split["company" if part == "company" else "upgrade"]
            label = (
                "Расходы компании" if part == "company" else "Личное улучшение номера"
            )
            c.execute(f"UPDATE trip_split SET {field}=? WHERE code=?", (uid, code))
            return write_doc(c, o, part, part, label, amount, amount, uid)

    @app.post("/api/trip/{code}/remove-upgrade")
    def cancel_upgrade(request: Request, code: str):
        with db(True) as c:
            s = session(request, c)
            o = active_booking(c, s, code, owner)
            split = row(c, "SELECT * FROM trip_split WHERE code=?", code)
            require(split["personal_by"], "Нет подтверждения личной доплаты.", 409)
            if c.execute(
                "SELECT 1 FROM trip_documents WHERE code=? AND kind='undo'", (code,)
            ).fetchone():
                return doc(c, code, "undo")
            return write_doc(
                c,
                o,
                "undo",
                "undo",
                "Отмена улучшения номера",
                -split["upgrade"],
                split["company"],
                s["user_id"],
            )

    @app.post("/api/trip/{code}/reimburse/{doc_id}")
    def reimburse(request:Request,code:str,doc_id:int,d:Reimburse):
        with db(True) as c:
            uid=staff_only(request,c)
            require(storage.DEMO and 0<doc_id<2**63,"Только учебное размещение.",403)
            doc=c.execute("SELECT -amount AS amount FROM trip_documents WHERE id=? AND code=? AND kind='adjust'",(doc_id,code)).fetchone()
            require(doc,"Нет корректировки услуги.",404)
            prior=c.execute("SELECT doc,amount FROM demo_reimbursements WHERE event=?",(d.event,)).fetchone()
            if prior:
                require(tuple(prior)==(doc_id,d.amount),"Номер возврата уже занят.",409)
                return {"repeated":True}
            count,amount=c.execute("SELECT count(*),coalesce(sum(amount),0) FROM demo_reimbursements WHERE doc=?",(doc_id,)).fetchone()
            require(count<12 and amount+d.amount<=doc["amount"],"Сверьте сумму и количество частей.",409)
            c.execute("INSERT INTO demo_reimbursements(doc,event,amount,actor,stamp) VALUES(?,?,?,?,?)",(doc_id,d.event,d.amount,uid,now()))
            return {"remaining":doc["amount"]-amount-d.amount}

    @app.post("/api/trip/{code}/correction")
    def correct(request: Request, code: str, d: Correction):
        with db(True) as c:
            uid = staff_only(request, c)
            o = order(c, code)
            confirmed(o)
            event = "adjust-" + d.event
            if c.execute(
                "SELECT 1 FROM trip_documents WHERE code=? AND event=?", (code, event)
            ).fetchone():
                previous = doc(c, code, event)
                require(
                    previous["amount"] == -d.amount and previous["label"] == d.label,
                    "Событие использовано с другими данными.",
                    409,
                )
                return previous
            require(
                not c.execute(
                    "SELECT 1 FROM trip_split WHERE code=?", (code,)
                ).fetchone(),
                "Для командировки используйте отмену личного улучшения.",
                409,
            )
            remaining = net(c, o) - d.amount
            require(remaining > 0, "Для полной отмены обратитесь к менеджеру.", 409)
            return write_doc(c, o, event, "adjust", d.label, -d.amount, remaining, uid)

    @app.get("/api/trip/{code}/documents/{number}")
    def download(request: Request, code: str, number: int):
        with db() as c:
            s = session(request, c)
            o = order(c, code)
            require(s["role"] == "staff" or owner(s, o))
            require(0 < number <= 2**63 - 1)
            item = row(
                c, "SELECT * FROM trip_documents WHERE id=? AND code=?", number, code
            )
        data = (
            f"Mango Travel · Учётный документ № {number}\nЗаказ {code}\n"
            f"{item['label']}\nДата UTC {datetime.fromtimestamp(item['stamp'], tz=UTC).isoformat()}\n"
            f"Сумма документа {item['amount']} ₽\nИтог {item['total']} ₽\n"
            "Не является подтверждением оплаты или возврата."
        )
        return Response(
            data,
            media_type="text/plain",
            headers={
                "Content-Disposition": f'attachment; filename="mango-trip-{number}.txt"'
            },
        )


def _register_service(app, staff_only, session, owner):
    @app.post("/api/trip/{code}/extract")
    def extract(request: Request, code: str, d: FlightLetter):
        with db(True) as c:
            actor = staff_only(request, c)
            o = order(c, code)
            confirmed(o)
            fragment = flight_excerpt(d.message)
            if not fragment:
                return {"draft": None}
            if not d.old and not d.new:
                times = re.findall(
                    r"(?<!\d)\d{4}-\d\d-\d\dT\d\d:\d\d[+-]\d\d:\d\d(?!\d)", d.message
                )
                if len(times) != 2:
                    return {"draft": None}
                d.old, d.new = times
            old, new = clock(d.old), clock(d.new)
            start = date.fromisoformat(o["start"])
            require(
                abs((old.date() - start).days) <= 1
                and abs((new.date() - start).days) <= 1
                and d.old != d.new,
                "Сверьте исходную дату, время и новое время вылета.",
                422,
            )
            previous = c.execute(
                "SELECT flight,proposed FROM trip_flights WHERE code=? AND status='accepted' ORDER BY id DESC LIMIT 1",
                (code,),
            ).fetchone()
            if not previous:
                require(old.date() == start, "Укажите исходную дату выезда.", 422)
            if previous:
                require(
                    previous["proposed"] == d.old
                    and previous["flight"] == fragment["flight"],
                    "Сверьте с последним согласованным изменением.",
                    409,
                )
            require(
                not c.execute(
                    "SELECT 1 FROM trip_flights WHERE code=? AND status IN ('draft','proposed')",
                    (code,),
                ).fetchone(),
                "Завершите согласование предыдущего изменения.",
                409,
            )
            cur = c.execute(
                """INSERT INTO trip_flights(code,previous,proposed,flight,excerpt,start_offset,created,status,manager)
                VALUES(?,?,?,?,?,?,?,'draft',?)""",
                (
                    code,
                    d.old,
                    d.new,
                    fragment["flight"],
                    fragment["excerpt"],
                    fragment["start_offset"],
                    now(),
                    actor,
                ),
            )
            return {"draft": dict(id=cur.lastrowid, **fragment)}

    @app.post("/api/trip/{code}/flight/{revision}")
    def decide(request: Request, code: str, revision: int, d: Decision):
        require(0 < revision <= 2**63 - 1)
        with db(True) as c:
            s = session(request, c)
            employee = s["role"] == "staff"
            if employee:
                confirmed(order(c, code))
            else:
                active_booking(c, s, code, owner)
            change = row(
                c,
                "SELECT status FROM trip_flights WHERE id=? AND code=?",
                revision,
                code,
            )
            require(
                change["status"] == ("draft" if employee else "proposed"),
                "Изменение недоступно или уже обработано.",
                409,
            )
            status = (
                ("proposed" if employee else "accepted") if d.accept else "declined"
            )
            # Only offers sent by staff may appear to the traveller.
            # A discarded draft stays in the staff audit with no release time.
            c.execute(
                "UPDATE trip_flights SET status=?,decided=? WHERE id=?",
                (status, None if employee and not d.accept else now(), revision),
            )
            return {"status": status}

    @app.post("/api/trip/handoff")
    def handoff(request: Request, d: Handoff):
        with db(True) as c:
            uid = account(session(request, c))
            require(d.consent, "Подтвердите передачу маршрута и дат.", 422)
            tour = row(c, "SELECT * FROM tours WHERE active=1 AND id=?", d.tour)
            day = d.departure.isoformat()
            require(
                day in json.loads(tour["dates"])
                and d.departure >= date.today()
                and not supply.stale(tour, now()),
                "Выберите действующий выезд.",
                409,
            )
            number = f"{secrets.randbelow(10**16):016}"
            digest = hashlib.sha256(number.encode()).hexdigest()
            stamp = now()
            c.execute(
                "DELETE FROM trip_handoff WHERE expires<=? OR owner=?", (stamp, uid)
            )
            until = d.departure + timedelta(days=tour["nights"])
            c.execute(
                "INSERT INTO trip_handoff VALUES(?,?,?,?,?,?,?)",
                (
                    digest,
                    uid,
                    tour["country"] + " · " + tour["place"],
                    day,
                    until.isoformat(),
                    stamp,
                    stamp + 600,
                ),
            )
            return {"number": number, "expires": stamp + 600}

    @app.post("/api/trip/redeem")
    def redeem(request: Request, d: HandoffNumber):
        with db(True) as c:
            staff_only(request, c)
            digest = hashlib.sha256(d.number.encode()).hexdigest()
            return row(
                c,
                "DELETE FROM trip_handoff WHERE digest=? AND expires>? RETURNING route,departure,arrival",
                digest,
                now(),
            )

    @app.post("/api/trip/{code}/meeting")
    def appoint(request: Request, code: str, d: Meeting):
        with db(True) as c:
            actor = staff_only(request, c)
            o = order(c, code)
            confirmed(o)
            contact = row(
                c,
                "SELECT id FROM accounts WHERE email=? AND role='client'",
                d.email.lower(),
            )
            require(
                clock(d.moment).date()
                == date.fromisoformat(o["start"])
                >= date.today(),
                "Дата встречи должна совпадать с предстоящим выездом.",
                422,
            )
            require(
                not c.execute(
                    "SELECT 1 FROM orders WHERE tour_id=? AND start=? AND state='confirmed' AND user_id=?",
                    (o["tour_id"], o["start"], contact["id"]),
                ).fetchone(),
                "Турист этого выезда не может быть встречающим.",
                409,
            )
            c.execute(
                """INSERT INTO trip_meeting VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(tour,departure)
            DO UPDATE SET contact=excluded.contact,representative=excluded.representative,place=excluded.place,
            moment=excluded.moment,backup=excluded.backup,approved=excluded.approved,changed=excluded.changed""",
                (
                    o["tour_id"],
                    o["start"],
                    contact["id"],
                    d.representative,
                    d.place,
                    d.moment,
                    d.backup,
                    actor,
                    now(),
                ),
            )
            return {"ok": True}

    @app.get("/api/trip/group/{tour}/{departure}")
    def group(request: Request, tour: int, departure: date):
        with db() as c:
            uid = account(session(request, c))
            require(0 < tour <= 2147483647 and departure >= date.today())
            row(
                c,
                "SELECT 1 FROM trip_meeting WHERE contact=? AND tour=? AND departure=?",
                uid,
                tour,
                departure.isoformat(),
            )
            return [
                {
                    "initial": r["name"].strip()[:1] + ".",
                    "people": r["people"],
                    "reference": r["code"][-4:],
                    "dialog_id":r["id"],
                }
                for r in c.execute(
                    "SELECT id,name,people,code FROM orders WHERE tour_id=? AND start=? AND state='confirmed' ORDER BY id",
                    (tour, departure.isoformat()),
                )
            ]


def _register_work(app, staff_only, session, owner):
    @app.post("/api/trip/batch")
    def enqueue(request: Request, d: Batch):
        with db(True) as c:
            agency = staff_only(request, c)
            require(
                len(set(d.tours)) == len(d.tours)
                and all(0 < n <= 2147483647 for n in d.tours),
                "Выберите разные карточки.",
                422,
            )
            count = c.execute(
                """SELECT count(*) FROM trip_drafts d JOIN trip_batches b ON b.id=d.batch
                WHERE b.agency=? AND b.cancelled IS NULL AND d.content IS NULL""",
                (agency,),
            ).fetchone()[0]
            require(count + len(d.tours) <= 1000, "Дождитесь завершения очереди.", 429)
            batch = c.execute(
                "INSERT INTO trip_batches(agency,created) VALUES(?,?)", (agency, now())
            ).lastrowid
            for tid in d.tours:
                t = row(c, "SELECT id,version FROM tours WHERE id=?", tid)
                c.execute(
                    "INSERT INTO trip_drafts VALUES(?,?,?,NULL)",
                    (batch, tid, t["version"]),
                )
            return {"batch": batch, "queued": len(d.tours)}

    @app.post("/api/trip/batch/{batch}/cancel")
    def cancel(request: Request, batch: int):
        with db(True) as c:
            agency = staff_only(request, c)
            require(0 < batch <= 2**63 - 1)
            require(
                c.execute(
                    "UPDATE trip_batches SET cancelled=coalesce(cancelled,?) WHERE id=? AND agency=?",
                    (now(), batch, agency),
                ).rowcount
            )
            return {"ok": True}

    @app.post("/api/trip/{code}/urgent")
    def answer(request: Request, code: str, d: Question):
        require(
            URGENT.acquire(blocking=False),
            "Повторите вопрос через несколько секунд.",
            429,
        )
        try:
            with db() as c:
                o = active_booking(c, session(request, c), code, owner)
                answer = urgent_answer(c, o, d.topic)
                if d.topic == "departure" and trip_options.pause_view(c, o)["review"]:
                    answer += ". Пересмотрите даты паузы домашнего интернета. Договор не менялся."
                return {"answer": answer}
        finally:
            URGENT.release()

    @app.post("/api/trip/license")
    def license_photo(request: Request, d: Rights):
        with db(True) as c:
            actor = staff_only(request, c)
            require(
                d.photo in storage.IMAGES
                or c.execute("SELECT 1 FROM media WHERE id=?", (d.photo,)).fetchone()
            )
            c.execute(
                "INSERT INTO trip_rights(photo,holder,channel,expires,stamp,actor) VALUES(?,?,?,?,?,?)",
                (d.photo, d.holder, d.channel, d.expires, now(), actor),
            )
            return {"ok": True}
