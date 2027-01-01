"""Departure desk, client communications and a separate educational ledger.

The desk never initiates a payment or marks a tour as paid. Every change is
scoped to a real order, stored under BEGIN IMMEDIATE and checked on replay.
"""

import json
import math
import secrets
import time
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from statistics import median
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

import integrations
import storage
import supply
import travel_service
import journey_share
import guide_slots
import agency_versions

SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS journey_events(
 id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL REFERENCES orders(code) ON DELETE CASCADE,
 actor INTEGER NOT NULL REFERENCES accounts(id), stamp INTEGER NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS journey_lookup ON journey_events(code,kind,id);
CREATE TABLE IF NOT EXISTS journey_transfers(
 event INTEGER PRIMARY KEY REFERENCES journey_events ON DELETE CASCADE,
 external TEXT NOT NULL UNIQUE, payment TEXT UNIQUE,
 state TEXT NOT NULL CHECK(state IN ('unknown','pending','succeeded','canceled')));
CREATE TABLE IF NOT EXISTS journey_boarding(
 code TEXT NOT NULL REFERENCES orders(code) ON DELETE CASCADE, seat INTEGER NOT NULL,
 stamp INTEGER NOT NULL, actor INTEGER NOT NULL REFERENCES accounts(id), PRIMARY KEY(code,seat));
CREATE TABLE IF NOT EXISTS journey_batches(
 ref TEXT PRIMARY KEY, amount INTEGER NOT NULL, actor INTEGER NOT NULL REFERENCES accounts(id),
 splits TEXT NOT NULL, stamp INTEGER NOT NULL);
"""
    + journey_share.SCHEMA
    + guide_slots.SCHEMA
    + agency_versions.SCHEMA
)

Rub = Annotated[int, Field(strict=True, ge=0, le=500_000_000)]
Positive = Annotated[int, Field(strict=True, ge=1, le=500_000_000)]
Id = Annotated[int, Field(strict=True, gt=0, lt=2**63)]
Count = Annotated[int, Field(strict=True, ge=0, le=500)]
Short = Annotated[str, Field(min_length=1, max_length=100)]
Ref = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{2,42}$")]
Seat = Annotated[int, Field(strict=True, ge=1, le=12)]
Zone = Annotated[str, Field(min_length=1, max_length=50)]
Moment = Annotated[int, Field(strict=True, ge=1, lt=4102444800)]
CLIENT = {"replacement", "accept", "luggage", "complaint", "dispute", "policy_ack"}
SHARED = {
    "documents",
    "accept",
    "luggage",
    "complaint",
    "dispute",
    "reply",
    "terms",
    "policy_ack",
    "replacement",
    "fulfil",
    "segment",
    "segment_release",
    "notice",
    "transfer",
    "voucher",
    "exchange",
    "payment",
    "certificate",
    "batch",
    "topup",
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Flight(Strict):
    kind: Literal["departure"]
    flight: Ref
    departure: Moment
    office: Zone
    opens: Annotated[int, Field(strict=True, ge=0, le=23)]
    duty: Short
    arranged: bool = Field(strict=True)
    moved: bool = Field(strict=True)


class Desk(Strict):
    kind: Literal["hotel"]
    hotel: Short
    zone: Zone
    opens: Annotated[int, Field(strict=True, ge=0, le=23)]
    closes: Annotated[int, Field(strict=True, ge=1, le=24)]
    call: Moment


class Cover(Strict):
    kind: Literal["cover"]
    substitute: Short
    vacation: bool = Field(default=False, strict=True)


class Step(Strict):
    kind: Literal["accept_cover", "call", "hangup", "hotel_ok"]


class Promise(Strict):
    kind: Literal["promise", "partner"]
    task: Short
    due: Moment
    contact: Short


class Complete(Strict):
    kind: Literal["done", "accept", "policy_ack", "replacement"]
    target: Id


class Boarding(Strict):
    kind: Literal["board"]
    seats: list[Seat] = Field(min_length=1, max_length=12)


class Bus(Strict):
    kind: Literal["bus"]
    number: Ref
    capacity: Count
    guides: Count
    child_capacity: Count
    child_need: Count
    bags: Count
    bag_capacity: Count


class Blast(Strict):
    kind: Literal["dispatch"]
    codes: list[Ref] = Field(min_length=1, max_length=150)
    text: Short


class Pricing(Strict):
    kind: Literal["adjust"]
    proposed: Positive
    reason: Literal["fare", "hotel", "service", "other"]
    note: str = Field(default="", max_length=140)


class Part(Strict):
    code: Ref
    amount: Positive


class Batch(Strict):
    kind: Literal["allocate"]
    ref: Ref
    total: Positive
    items: list[Part] = Field(min_length=1, max_length=3)


class Payment(Strict):
    kind: Literal["payment"]
    ref: Ref
    amount: Positive


class Gift(Strict):
    kind: Literal["certificate"]
    ref: Ref
    balance: Positive
    amount: Positive


class Topup(Strict):
    kind: Literal["topup"]
    amount: Positive


class Fulfil(Strict):
    kind: Literal["fulfil", "segment"]
    target: Id
    ref: Ref
    terms: Short


class SegmentRelease(Strict):
    kind: Literal["segment_release"]
    target: Id
    ref: Ref
    reviewed: bool = Field(strict=True)


class Communication(Strict):
    kind: Literal["contact"]
    via: Literal["письмо", "диалог", "встреча", "чат"]
    delivered: bool = Field(strict=True)


class Taxi(Strict):
    kind: Literal["transfer"]
    price: Positive
    settled: bool = Field(strict=True)
    minutes: int = Field(default=1440, strict=True, ge=1, le=1440)


class Rate(Strict):
    kind: Literal["exchange"]
    stage: Literal["contract", "settlement"]
    source: Short
    per_unit: Positive


class Earnings(Strict):
    kind: Literal["economy"]
    reward: Rub
    advance: Rub
    relocation: Rub
    overlap: Rub | None = None


class TripDocs(Strict):
    kind: Literal["documents"]
    seat: Seat
    due: date
    permit: bool = Field(strict=True)
    insurance: bool = Field(strict=True)
    ticket: bool = Field(strict=True)
    until: date | None = None


class Voucher(Strict):
    kind: Literal["voucher"]
    hotel: Short
    address: Short
    contact: Short
    meeting: Short
    end: date
    policy_end: date


class Courier(Strict):
    kind: Literal["courier"]
    tracking: Ref
    contents: list[Literal["voucher", "policy", "tickets", "itinerary"]] = Field(
        min_length=1, max_length=4
    )


class Terms(Strict):
    kind: Literal["terms"]
    free_until: Moment
    zone: Zone
    fee: Rub
    alternative: Rub
    single: Rub
    first_share: Rub | None = None
    transit: Rub = 0
    lodging: Rub = 0
    contract: str = Field(default="", max_length=100)
    company: str = Field(default="", max_length=100)
    outward: Short
    connection: Short
    inbound: Short


class Claim(Strict):
    kind: Literal["luggage"]
    search: Ref
    receipt: Ref
    evidence: list[Ref] = Field(min_length=1, max_length=8)
    expenses: Rub


class Complaint(Strict):
    kind: Literal["complaint"]
    issue: Literal["room", "food", "noise", "access"]
    hotel: Short
    text: Short


class Dispute(Strict):
    kind: Literal["dispute"]
    fee: Rub
    reason: Short


class Reply(Strict):
    kind: Literal["reply"]
    target: Id
    adjusted: Rub
    transit: Rub = 0
    lodging: Rub = 0
    transitReason: str = Field(default="", max_length=100)
    lodgingReason: str = Field(default="", max_length=100)
    reason: Short


class Forecast(Strict):
    kind: Literal["forecast"]
    seats: Count


class Shift(Strict):
    kind: Literal["destination"]
    reason: Literal["price", "dates", "rooms", "route", "other"]


class Demand(Strict):
    kind: Literal["demand"]
    adults: Seat
    children: Count
    reason: Literal["rooms", "price", "dates", "other"]


Action = Annotated[
    Flight
    | Desk
    | Cover
    | Step
    | Promise
    | Complete
    | Boarding
    | Bus
    | Blast
    | Pricing
    | Batch
    | Payment
    | Gift
    | Topup
    | Taxi
    | Fulfil
    | SegmentRelease
    | Communication
    | Rate
    | Earnings
    | TripDocs
    | Voucher
    | Courier
    | Terms
    | Claim
    | Complaint
    | Dispute
    | Reply
    | Forecast
    | Shift
    | Demand,
    Field(discriminator="kind"),
]


class Edit(Strict):
    rev: int = Field(strict=True, ge=0, lt=2**63)
    data: Action


class Consent(Strict):
    terms: Id
    expires: Moment
    fee: Rub
    net: Rub


def now():
    return int(time.time())


def require(test, msg, status=409):
    if not test:
        raise HTTPException(status, msg)


def local(stamp, zone):
    try:
        return datetime.fromtimestamp(stamp, ZoneInfo(zone))
    except (ValueError, ZoneInfoNotFoundError):
        raise HTTPException(422, "Проверьте часовой пояс.") from None


def booking(c, code):
    row = c.execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()
    require(row, "Заявка не найдена.", 404)
    return dict(row)


def events(c, code):
    return [
        dict(
            json.loads(r["payload"]),
            kind=r["kind"],
            id=r["id"],
            actor=r["actor"],
            stamp=r["stamp"],
        )
        for r in c.execute(
            "SELECT * FROM journey_events WHERE code=? ORDER BY id", (code,)
        )
    ]


def last(rows, kind):
    return next((r for r in reversed(rows) if r["kind"] == kind), None)


def add(c, code, uid, kind, payload):
    return c.execute(
        "INSERT INTO journey_events(code,actor,stamp,kind,payload) VALUES(?,?,?,?,?)",
        (code, uid, now(), kind, json.dumps(payload, ensure_ascii=False)),
    ).lastrowid


def passengers(o):
    return range(1, o["people"] + 1)


def due(c, o, rows):
    credit = sum(
        r["amount"] for r in rows if r["kind"] in ("batch", "certificate", "payment")
    )
    net = travel_service.net(c, o)
    return {
        "net": net,
        "applied": credit,
        "balance": max(0, net - credit),
        "over": max(0, credit - net),
    }


def schedule(o, fin):
    # Integer kopecks reconcile exactly, including both the group and instalment plans.
    def split(total, n):
        q, r = divmod(total * 100, n)
        return [q + int(i < r) for i in range(n)]

    start = date.fromisoformat(o["start"])
    first = min(datetime.fromtimestamp(o["created"], UTC).date(), start)
    due_dates = (first, first + (start - first) // 2, start)
    rest = fin["applied"] * 100
    parts = []
    for day, amount in zip(due_dates, split(fin["net"], 3), strict=True):
        paid = min(amount, rest)
        rest -= paid
        parts.append({"day": day, "amount": amount, "due": amount - paid})
    return {"dates": parts, "shares": split(fin["net"], o["people"])}


def quote(c, o, rows=None):
    if rows is None:
        rows = events(c, o["code"])
    terms = last(rows, "terms")
    if not terms:
        return None
    n = now()
    free = terms["free_until"] > n
    net = travel_service.net(c, o)
    fee = 0 if free else min(net, terms["fee"])
    return {
        "terms": terms["id"],
        "fee": fee,
        "net": net,
        "expires": min(n + 600, terms["free_until"]) if free else n + 600,
    }


def check_quote(c, o, consent):
    q = quote(c, o)
    if q:
        require(
            consent
            and now() < consent.expires <= q["expires"]
            and all(getattr(consent, k) == q[k] for k in ("terms", "net", "fee")),
            "Расчёт отмены изменился. Проверьте удержание заново.",
        )


def allowed_batch(c, flight):
    rows = c.execute("""SELECT o.code,e.payload FROM orders o JOIN journey_events e ON e.id=(
            SELECT max(id) FROM journey_events WHERE code=o.code AND kind='departure')
            WHERE o.state='confirmed' ORDER BY o.code""")
    codes = []
    for row in rows:
        f = json.loads(row["payload"])
        if (
            f["flight"] == flight["flight"]
            and f["departure"] == flight["departure"]
            and not f["moved"]
        ):
            codes.append(row["code"])
    return codes


def check_bus(c, o, d):
    require(
        d.capacity and d.guides < d.capacity and d.child_need <= o["people"],
        "Проверьте параметры автобуса.",
    )
    date_key = (o["tour_id"], o["start"])
    used = o["people"]
    seats, bags = d.child_need, d.bags
    for other in c.execute(
        """SELECT o.people,e.payload FROM orders o JOIN journey_events e ON e.id=(
        SELECT max(id) FROM journey_events WHERE code=o.code AND kind='bus')
        WHERE o.tour_id=? AND o.start=? AND o.code<>? AND o.state='confirmed'""",
        (*date_key, o["code"]),
    ):
        b = json.loads(other["payload"])
        if b["number"] != d.number:
            continue
        for k in ("capacity", "guides", "child_capacity", "bag_capacity"):
            require(getattr(d, k) == b[k], "Характеристики автобуса не совпадают.")
        used += other["people"]
        seats += b["child_need"]
        bags += b["bags"]
    require(
        used + d.guides <= d.capacity,
        "Не хватает пассажирских мест с учётом сопровождающих.",
    )
    require(bags <= d.bag_capacity, "Не хватает багажных мест.")
    require(seats <= d.child_capacity, "Не хватает детских кресел.")
    return {"assigned": used, "bags_used": bags, "seats_used": seats}


def active_call(rows):
    end = last(rows, "hangup")
    call = last(rows, "call")
    if call and call["stamp"] + 300 > now() and (not end or end["id"] < call["id"]):
        return call
    return None


def transfer_status(c, o, bill):
    if bill["settled"]:
        return "manual"
    attempt = c.execute(
        "SELECT state FROM journey_transfers WHERE event=?", (bill["id"],)
    ).fetchone()
    if attempt:
        return attempt[0]
    if (
        o["state"] != "confirmed"
        or o["refunded"] >= o["total"]
        or now() >= bill.get("expires", bill["stamp"] + 86400)
    ):
        return "expired"
    return "open"


def transfer_enabled():
    return (
        storage.DEMO
        and integrations.backend() == "mango-demo"
        and integrations.pay_ready()
    )


def transfer_payment(request, code, event, session, owner):
    # Dedicated training ledger. Never use the tour's pay_key, paid flag or totals.
    with storage.db(True) as c:
        actor = session(request, c)
        o = booking(c, code)
        require(
            actor["role"] == "client" and actor["user_id"] and owner(actor, o),
            "Заявка не найдена.",
            404,
        )
        require(transfer_enabled(), "Учебный Mango Bank не настроен.", 503)
        bill = last(events(c, code), "transfer")
        require(bill and bill["id"] == event, "Счёт изменён.")
        state = transfer_status(c, o, bill)
        if state in ("canceled", "succeeded"):
            return {"state": state}
        require(
            state in ("open", "unknown", "pending") and bill["price"] <= 1_000_000,
            "Этот счёт нельзя оплатить.",
        )
        if state == "open":
            c.execute(
                "INSERT INTO journey_transfers(event,external,state) VALUES(?,?,'unknown')",
                (event, "travel-" + secrets.token_hex(16)),
            )
        current = c.execute(
            "SELECT * FROM journey_transfers WHERE event=?", (event,)
        ).fetchone()
        if not current["payment"]:
            require(
                o["state"] == "confirmed" and o["refunded"] < o["total"],
                "Требуется сверка в Mango Bank.",
            )
        draft = dict(
            total=bill["price"],
            payment=current["payment"],
            pay_key=current["external"],
            transfer=True,
        )
    try:
        pid, _, state, paid = integrations.payment(draft)
        if (
            not pid
            or state not in ("pending", "canceled", "succeeded")
            or paid != (state == "succeeded")
        ):
            raise ValueError()
    except Exception:
        raise HTTPException(
            502, "Нет подтверждения Mango Bank. Проверьте этот же счёт."
        ) from None
    with storage.db(True) as c:
        current = c.execute(
            "SELECT * FROM journey_transfers WHERE event=?", (event,)
        ).fetchone()
        require(
            current
            and current["external"] == draft["pay_key"]
            and current["payment"] in (None, pid),
            "Требуется сверка счёта.",
        )
        if current["state"] in ("canceled", "succeeded"):
            return {"state": current["state"]}
        require(
            not c.execute(
                "SELECT 1 FROM journey_transfers WHERE payment=? AND event<>?",
                (pid, event),
            ).fetchone(),
            "Счёт относится к другой услуге.",
        )
        c.execute(
            "UPDATE journey_transfers SET payment=?,state=? WHERE event=?",
            (pid, state, event),
        )
        return {"state": state}


def contract_trip(o):
    return {k: o[k] for k in ("title", "start", "nights", "people", "route")}


def contract_current(version, o, fin):
    return (
        version
        and version.get("amount") == fin["net"]
        and version.get("trip", contract_trip(o)) == contract_trip(o)
    )


def save(c, o, actor, d, rows):
    uid = actor["user_id"]
    code = o["code"]
    k = d.kind
    payload = d.model_dump(mode="json", exclude={"kind"})
    n = now()
    start = date.fromisoformat(o["start"])
    fin = due(c, o, rows)
    if k == "transfer":
        require(
            o["state"] == "confirmed",
            "Трансфер доступен только для подтверждённой брони.",
        )
        bill = last(rows, k)
        status = transfer_status(c, o, bill) if bill else None
        require(
            status in (None, "open", "canceled", "expired"),
            "Счёт уже оплачен или ожидает подтверждения банка.",
        )
        if d.settled:
            require(
                status == "open" and d.price == bill["price"],
                "Выберите действующий счёт с прежней ценой.",
            )
        payload["invoice"] = (
            bill["invoice"]
            if d.settled and bill.get("invoice")
            else "T-" + secrets.token_hex(10).upper()
        )
        payload["expires"] = n + d.minutes * 60
    elif k == "economy":
        amounts = c.execute(
            "SELECT coalesce(sum(-amount),0) FROM trip_documents WHERE code=? AND amount<0",
            (code,),
        ).fetchone()[0]
        if d.overlap is not None:
            require(
                d.overlap <= min(amounts, o["refunded"]),
                "Пересечение превышает возврат или корректировки.",
            )
            payload["basis"] = [amounts, o["refunded"]]
        require(
            d.reward + d.advance <= fin["net"],
            "Вознаграждение и аванс превышают сумму заказа.",
        )
    elif k in ("call", "hangup"):
        call = active_call(rows)
        if k == "call":
            require(not call, "С этой заявкой уже работают. Обновите раздел.")
        else:
            require(call and call["actor"] == uid, "Нет вашего активного звонка.")
            payload["duration"] = n - call["stamp"]
    elif k == "departure":
        dt = local(d.departure, d.office)
        require(abs((dt.date() - start).days) <= 1, "Сверьте дату вылета с поездкой.")
        payload["early"] = dt.hour < d.opens
    elif k == "hotel":
        dt = local(d.call, d.zone)
        require(
            d.call >= n and d.opens <= dt.hour < d.closes,
            "Укажите будущее время в часы работы стойки.",
        )
        payload["local"] = dt.isoformat()
    elif k == "hotel_ok":
        desk = last(rows, "hotel")
        require(
            desk and not any(r.get("request") == desk["id"] for r in rows),
            "Нужен новый запрос в отель.",
        )
        payload.update(
            request=desk["id"], hotel=desk["hotel"], seconds=n - desk["stamp"]
        )
    elif k == "cover":
        row = c.execute(
            "SELECT id FROM accounts WHERE role='staff' AND email=?", (d.substitute,)
        ).fetchone()
        require(row and row[0] != uid, "Укажите другого сотрудника.")
        require(
            not o["manager"] or actor["email"] == o["manager"],
            "Передачу оформляет владелец заявки.",
            403,
        )
        if d.vacation:
            flight = last(rows, "departure")
            require(
                flight
                and n <= flight["departure"] < n + 86400
                and not flight["moved"]
                and o["state"] == "confirmed",
                "Укажите подтверждённый вылет ближайших суток.",
            )
            payload.update(
                flight=flight["flight"],
                departure=flight["departure"],
                version=flight["id"],
            )
        payload["target"] = row[0]
    elif k == "accept_cover":
        old = last(rows, "cover")
        require(old and old["target"] == uid, "Вы не назначены заместителем.", 403)
        require(
            not any(r.get("accepted") == old["id"] for r in rows),
            "Передача уже подтверждена.",
        )
        require(
            not o["manager"]
            or c.execute(
                "SELECT id FROM accounts WHERE email=? AND id=?",
                (o["manager"], old["actor"]),
            ).fetchone(),
            "Владелец изменился.",
        )
        if old.get("vacation"):
            flight = last(rows, "departure")
            require(
                flight
                and old["version"] == flight["id"]
                and o["state"] == "confirmed"
                and flight["departure"] >= n,
                "Данные вылета изменились. Повторите передачу.",
            )
        payload["accepted"] = old["id"]
        c.execute(
            "UPDATE orders SET manager=?,version=version+1,updated=? WHERE code=?",
            (actor["email"], n, code),
        )
    elif k == "done":
        require(
            any(
                r["id"] == d.target and r["kind"] in ("promise", "partner")
                for r in rows
            ),
            "Задача не найдена.",
        )
        require(
            not any(r["kind"] == "done" and r["target"] == d.target for r in rows),
            "Задача уже закрыта.",
        )
    elif k == "bus":
        require(o["state"] == "confirmed", "Нужна подтверждённая заявка.")
        payload.update(check_bus(c, o, d))
    elif k == "dispatch":
        f = last(rows, "departure")
        require(f, "Сначала укажите рейс.")
        possible = allowed_batch(c, f)
        require(
            len(d.codes) == len(set(d.codes)) and set(d.codes) <= set(possible),
            "Состав рейса изменился. Перепроверьте список.",
        )
        for item in d.codes:
            add(c, item, uid, "notice", {"flight": f["flight"], "text": d.text})
    elif k == "adjust":
        require(
            d.reason != "other" or len(d.note.strip()) >= 4,
            "Объясните ручную корректировку.",
        )
        payload["previous"] = fin["net"]
    elif k == "allocate":
        require(
            len({v.code for v in d.items}) == len(d.items)
            and code in {v.code for v in d.items},
            "Проверьте список броней.",
        )
        require(
            sum(v.amount for v in d.items) <= d.total, "Сумма долей превышает платёж."
        )
        require(
            not c.execute(
                "SELECT 1 FROM journey_batches WHERE ref=?", (d.ref,)
            ).fetchone(),
            "Платёж уже распределён.",
        )
        for item in d.items:
            other = booking(c, item.code)
            require(
                other["state"] == "confirmed"
                and item.amount <= due(c, other, events(c, item.code))["balance"],
                "Проверьте долг по каждой брони.",
            )
        c.execute(
            "INSERT INTO journey_batches VALUES(?,?,?,?,?)",
            (d.ref, d.total, uid, d.model_dump_json(), n),
        )
        for item in d.items:
            add(c, item.code, uid, "batch", {"amount": item.amount})
        payload["left"] = d.total - sum(v.amount for v in d.items)
    elif k in ("certificate", "payment", "topup"):
        require(o["state"] == "confirmed", "Нужна подтверждённая бронь.")
        require(d.amount <= fin["balance"], "Сумма больше учебного остатка.")
        if k == "topup":
            payload["basis"] = fin["balance"]
        else:
            require(
                not any(r["kind"] == k and r["ref"] == d.ref for r in rows),
                "Номер уже учтён.",
            )
        if k == "certificate":
            require(
                not c.execute(
                    """SELECT 1 FROM journey_events WHERE kind='certificate'
                    AND json_extract(payload,'$.ref')=?""",
                    (d.ref,),
                ).fetchone(),
                "Сертификат уже был применён.",
            )
            require(d.amount <= d.balance, "На сертификате недостаточно средств.")
            payload["remaining"] = d.balance - d.amount
    elif k == "documents":
        require(d.seat in passengers(o), "Такого места в заявке нет.")
        c.execute(
            """DELETE FROM journey_packets WHERE event IN (
            SELECT id FROM journey_events WHERE code=? AND kind='documents' AND json_extract(payload,'$.seat')=?)""",
            (code, d.seat),
        )
    elif k == "voucher":
        require(
            d.end >= start and d.policy_end >= start,
            "Проверьте даты окончания поездки и покрытия.",
        )
        payload["missing_days"] = max(0, (d.end - d.policy_end).days)
    elif k == "courier":
        require(len(set(d.contents)) == len(d.contents), "Проверьте состав пакета.")
        require(
            not any(r["kind"] == k and r["tracking"] == d.tracking for r in rows),
            "Квитанция уже сохранена.",
        )
    elif k == "terms":
        local(d.free_until, d.zone)
        require(
            d.fee <= fin["net"] and d.transit + d.lodging <= d.fee,
            "Сверьте удержание и его составляющие.",
        )
        require(
            d.first_share is None or o["people"] == 2 and d.first_share <= fin["net"],
            "Сверьте долю первого участника.",
        )
        require(
            bool(d.contract) == bool(d.company),
            "Укажите номер и реквизиты договора вместе.",
        )
        old = last(rows, "terms")
        payload.update(amount=fin["net"], trip=contract_trip(o))
        differences = {
            field: {"before": old.get(field), "after": value}
            for field, value in payload.items()
            if old and old.get(field) != value
        }
        payload.update(
            previous=old["id"] if old else None,
            changed=list(differences),
            differences=differences,
        )
    elif k == "segment_release":
        terms = last(rows, "terms")
        approval = last(rows, "segment")
        require(
            o["state"] == "confirmed"
            and contract_current(terms, o, fin)
            and approval
            and approval["id"] == d.target
            and approval["target"] == terms["id"],
            "Обновите условия и согласование поставщика.",
        )
        require(d.reviewed, "Проверьте пересадки и условия обратного билета.")
        require(
            not any(
                (r["kind"] == k and r["target"] == d.target)
                or (r["kind"] == "replacement" and r["target"] == terms["id"])
                for r in rows
            ),
            "Сегмент уже снят или идёт замена услуги.",
        )
        payload.update(
            version=terms["id"],
            outward=terms["outward"],
            connection=terms["connection"],
            inbound=terms["inbound"],
            conditions=approval["terms"],
            approval=approval["ref"],
        )
    elif k in ("replacement", "fulfil", "segment"):
        terms = last(rows, "terms")
        require(
            o["state"] == "confirmed" and contract_current(terms, o, fin),
            "Нужна действующая редакция условий.",
        )
        if k == "fulfil":
            request = last(rows, "replacement")
            require(
                request
                and request["id"] == d.target
                and request["target"] == terms["id"],
                "Согласуйте замену текущей редакции.",
            )
        else:
            require(terms["id"] == d.target, "Редакция устарела.")
        if k == "replacement":
            require(
                not any(
                    r["kind"] == "segment_release" and r["version"] == terms["id"]
                    for r in rows
                ),
                "После снятия сегмента нужна новая редакция условий.",
            )
            require(terms["alternative"] > 0, "Нет предложения о замене.")
            payload.update(quote=quote(c, o, rows), price=terms["alternative"])
        require(
            not any(r["kind"] == k and r["target"] == d.target for r in rows),
            "Уже зарегистрировано.",
        )

    elif k in ("accept", "policy_ack"):
        version = last(rows, "voucher" if k == "accept" else "terms")
        require(
            version and version["id"] == d.target,
            "Подтверждать можно только актуальную редакцию.",
        )
        if k == "policy_ack":
            require(
                contract_current(version, o, fin),
                "Сумма или маршрут изменились. Обновите договор.",
            )
        require(
            not any(r["kind"] == k and r["target"] == d.target for r in rows),
            "Уже принято.",
        )
    elif k == "dispute":
        q = quote(c, o, rows)
        require(q and d.fee == q["fee"], "Повторите расчёт.")
        payload["quote"] = q
        terms = last(rows, "terms")
        payload.update(
            transit=terms.get("transit", 0) if d.fee else 0,
            lodging=terms.get("lodging", 0) if d.fee else 0,
        )
        require(
            payload["lodging"] + payload["transit"] <= d.fee,
            "Обновите детализацию удержания.",
        )
    elif k == "reply":
        dispute = next(
            (r for r in rows if r["kind"] == "dispute" and r["id"] == d.target), None
        )
        require(
            dispute and d.adjusted <= dispute["quote"]["net"],
            "Сверьте спор и исходную сумму.",
        )
        require(d.transit + d.lodging <= d.adjusted, "Сверьте разбиение суммы.")
        require(
            all(
                getattr(d, k) == dispute.get(k, 0) or getattr(d, k + "Reason")
                for k in ("transit", "lodging")
            ),
            "Объясните изменения каждой суммы.",
        )
    elif k == "forecast":
        require(
            start > datetime.fromtimestamp(n, UTC).date(),
            "Прогноз сохраняется до дня выезда.",
        )
    elif k == "demand":
        require(
            d.adults + d.children <= 12 and (d.reason != "rooms" or d.children > 0),
            "Проверьте состав группы.",
        )
    return add(c, code, uid, k, payload)


def summary(o):
    return {
        k: o[k]
        for k in (
            "code",
            "start",
            "people",
            "title",
            "state",
            "tour_id",
            "nights",
            "total",
            "version",
        )
    }


def early_and_tasks(c):
    n = now()
    active = []
    for row in c.execute("""SELECT e.code,e.kind,e.payload,e.stamp FROM journey_events e
        JOIN orders o ON o.code=e.code WHERE o.state NOT IN ('completed','cancelled') AND
        ((e.kind IN ('promise','partner') AND NOT EXISTS(
           SELECT 1 FROM journey_events a WHERE a.code=e.code AND a.kind='done' AND json_extract(a.payload,'$.target')=e.id))
          OR (e.kind='departure' AND e.id=(SELECT MAX(id) FROM journey_events WHERE code=e.code AND kind='departure')))
        ORDER BY e.id DESC LIMIT 501"""):
        data = json.loads(row["payload"])
        if row["kind"] == "departure":
            if (
                not data["early"]
                or data["moved"]
                or data["arranged"]
                or not n <= data["departure"] < n + 86400
            ):
                continue
            active.append(
                {
                    "kind": "early",
                    "code": row["code"],
                    "flight": data["flight"],
                    "contact": data["duty"],
                    "due": data["departure"],
                }
            )
        else:
            active.append(dict(kind=row["kind"], code=row["code"], **data))
    return sorted(active, key=lambda r: r["due"])


def staff_metrics(c):
    trips = {}
    hotels = defaultdict(list)
    issues = defaultdict(set)
    counts = Counter()
    agents = defaultdict(lambda: [0, 0, 0, 0, 0, 0])
    departures = {}
    forecast = {}
    occupancy = Counter()
    contacts = Counter()
    all_contacts = Counter()
    pending_overlap = 0
    reasons = Counter()
    day = datetime.fromtimestamp(now(), UTC).date().isoformat()
    data = c.execute("""SELECT code,tour_id,start,supplier,state,expense,cost,total,refunded,created,
        (SELECT COALESCE(SUM(-amount),0) FROM trip_documents d WHERE d.code=orders.code AND d.amount<0) AS adjusted FROM orders""")
    for r in data:
        key = (r["tour_id"], r["start"])
        trips[r["code"]] = dict(r, key=key, calls=0, manual=0)
    # Only the latest financial snapshot, substitution reason, or forecast is authoritative.
    rows = c.execute("""SELECT e.id,e.kind,e.payload,e.code FROM journey_events e
        WHERE e.kind IN ('hotel_ok','forecast','complaint','destination','economy','call','demand','courier','contact')
        ORDER BY e.id""")
    for row in rows:
        trip = trips[row["code"]]
        k = row["kind"]
        p = json.loads(row["payload"])
        if k == "hotel_ok":
            hotels[p["hotel"].casefold()].append(p["seconds"])
        elif k == "complaint":
            issues[(p["hotel"].casefold(), trip["start"], p["issue"])].add(row["code"])
        elif k == "forecast":
            forecast[trip["key"]] = p["seats"]
        elif k == "call" and not trip.get("delivered"):
            trip["calls"] += 1
            trip["manual"] += 1
        elif k == "contact" and not trip.get("delivered"):
            trip["manual"] += 1
            trip["delivered"] = p["delivered"]
        elif k == "courier":
            trip["delivered"] = True
        elif k == "demand":
            counts[p["reason"]] += 1
        else:
            trip[k] = p
    for trip in trips.values():
        if "destination" in trip:
            reasons[trip["destination"]["reason"]] += 1
        if trip["state"] != "completed":
            continue
        if trip.get("delivered"):
            contacts[trip["calls"]] += 1
            all_contacts[trip["manual"]] += 1
        if "economy" in trip:
            stats = trip["economy"]
            a, b = trip["adjusted"], trip["refunded"]
            partner = trip["supplier"] or "Собственные туры"
            group = departures.setdefault(
                (partner, *trip["key"]),
                dict(
                    partner=partner,
                    tour=trip["tour_id"],
                    start=trip["start"],
                    orders=0,
                    relocation=0,
                    before=0,
                    after=0,
                    pending=0,
                    missing=0,
                ),
            )
            group["orders"] += 1
            if min(a, b) > 0 and stats.get("basis") != [a, b]:
                pending_overlap += 1
                group["pending"] += 1
                continue
            row = agents[partner]
            group["relocation"] += stats["relocation"]
            row[0] += stats["reward"]
            row[1] += stats["advance"]
            row[2] += stats["relocation"]
            net = trip["total"] - a - b + (stats["overlap"] if min(a, b) > 0 else 0)
            row[3] += net - stats["reward"] - stats["advance"]
            if trip["cost"] is not None:
                before = net - trip["cost"] - trip["expense"]
                after = before - stats["relocation"]
                row[4] += after
                group["before"] += before
                group["after"] += after
            else:
                row[5] += 1
                group["missing"] += 1
    for group in departures.values():
        if group["pending"] or group["missing"]:
            group["before"] = group["after"] = None
    for row in c.execute(
        "SELECT tour_id,start,SUM(people) FROM orders WHERE state IN ('confirmed','completed') GROUP BY tour_id,start"
    ):
        occupancy[(row[0], row[1])] = row[2]
    prices = c.execute(
        "SELECT synced_at FROM tours WHERE active=1 AND feed_key<>''"
    ).fetchall()
    ttl = supply.TTL
    n = now()
    expiring = sum(n < r[0] + ttl <= n + max(1, ttl // 10) for r in prices)
    return {
        "hotels": [
            {
                "name": name,
                "count": len(v),
                "median": median(v),
                "p90": sorted(v)[math.ceil(0.9 * len(v)) - 1],
            }
            for name, v in hotels.items()
        ],
        "complaints": [
            {
                "hotel": k[0],
                "start": k[1],
                "issue": k[2],
                "count": len(v),
                "codes": sorted(v),
            }
            for k, v in issues.items()
            if len(v) > 1
        ],
        "contacts": dict(contacts),
        "all_contacts": dict(all_contacts),
        "pending_overlap": pending_overlap,
        "agents": dict(agents),
        "departures": [departures[k] for k in sorted(departures)],
        "demand": dict(counts),
        "reasons": dict(reasons),
        "expired": sum(r[0] + ttl <= n for r in prices),
        "expiring": expiring,
        "feeds": len(prices),
        "forecast": [
            {
                "tour": k[0],
                "start": k[1],
                "plan": v,
                "actual": occupancy[k] if k[1] < day else None,
            }
            for k, v in forecast.items()
        ],
        "empty": [
            dict(r)
            for r in c.execute(
                """SELECT month,party,count(DISTINCT journey) AS n FROM compare_empty
             WHERE stamp>=? GROUP BY month,party ORDER BY n DESC LIMIT 30""",
                (n - 90 * 86400,),
            )
        ],
    }


def view(c, o, actor):
    code = o["code"]
    rows = events(c, code)
    staff = actor["role"] == "staff"
    result = summary(o)
    fin = due(c, o, rows)
    rev = rows[-1]["id"] if rows else 0
    result.update(
        rev=rev,
        now=now(),
        quote=quote(c, o, rows),
        fin=fin,
        schedule=schedule(o, fin),
        paid=bool(o["paid"]),
        refund=o["refunded"],
        meeting=travel_service.meeting_for(c, o),
    )
    bill = last(rows, "transfer")
    if bill:
        bill["state"] = transfer_status(c, o, bill)
        bill["bank"] = bool(transfer_enabled() and bill["price"] <= 1_000_000)
    clean = []
    for r in rows:
        k = r["kind"]
        if not staff and k not in SHARED:
            continue
        if k == "topup":
            r["valid"] = (
                r["basis"] == fin["balance"]
                and r["amount"] <= fin["balance"]
                and o["state"] == "confirmed"
                and r["id"] == last(rows, "topup")["id"]
            )
        clean.append({key: v for key, v in r.items() if key != "actor"})
    result["events"] = clean
    result["photos"] = (
        journey_share.photo_info(c, o["code"]) if staff or actor["user_id"] else []
    )
    if staff:
        result["supplier"] = o["supplier"]
        for r in clean:
            if r["kind"] == "documents":
                r["files"] = journey_share.packet_files(c, r["id"])
        result["grants"] = [
            dict(r)
            for r in c.execute(
                "SELECT scope,seat,recipient IS NOT NULL AS used,until_ts FROM journey_grants WHERE code=? AND until_ts>unixepoch()",
                (o["code"],),
            )
        ]
        # Orders freeze the catalogue data when the booking is submitted.
        # Do not populate the simulator from the current catalogue or copy any personal fields.
        result["training"] = {
            "route": o["route"],
            "days": o["program"].splitlines(),
            "people": o["people"],
            "start": o["start"],
        }
    if staff:
        call = active_call(rows)
        f = last(rows, "departure")
        result.update(
            manager=o["manager"],
            account=actor["email"],
            call_mine=bool(call and call["actor"] == actor["user_id"]),
            until=call["stamp"] + 300 if call else None,
            boarded=[
                r[0]
                for r in c.execute(
                    "SELECT seat FROM journey_boarding WHERE code=? ORDER BY seat",
                    (code,),
                )
            ],
            eligible=allowed_batch(c, f) if f else [],
            trend=[
                list(r)
                for r in c.execute(
                    """SELECT date(created,'unixepoch'),count(*) FROM orders WHERE tour_id=? AND start=?
                GROUP BY 1 ORDER BY 1""",
                    (o["tour_id"], o["start"]),
                )
            ],
        )
    return result


def register(app, staff_only, session, owner, limit):
    guide_slots.register(app, staff_only)
    agency_versions.register(app, staff_only)
    journey_share.register(app, staff_only, session, owner, booking, staff_metrics)

    @app.get("/api/journey")
    def dashboard(request: Request):
        with storage.db() as c:
            actor = session(request, c)
            require(actor["user_id"], "Войдите в кабинет.", 403)
            staff = actor["role"] == "staff"
            rows = c.execute(
                """SELECT code,start,people,title,state,tour_id,nights,total,version
                FROM orders WHERE ? OR user_id=? ORDER BY id DESC LIMIT 501""",
                (staff, actor["user_id"]),
            ).fetchall()
            data = {
                "staff": staff,
                "orders": [summary(r) for r in rows[:500]],
                "limited": len(rows) > 500,
                "now": now(),
            }
            if not staff:
                data["shares"] = journey_share.share_info(
                    c, actor["user_id"], staff_metrics
                )
            if staff:
                data["team"] = [
                    r[0]
                    for r in c.execute(
                        "SELECT email FROM accounts WHERE role='staff' ORDER BY email"
                    )
                ]
                data["queue"] = early_and_tasks(c)
                data["vacation"] = [
                    dict(r)
                    for r in c.execute(
                        """SELECT c.code,json_extract(c.payload,'$.flight') AS flight,
                    json_extract(c.payload,'$.departure') AS departure FROM journey_events c
                    JOIN orders o ON o.code=c.code WHERE c.kind='cover' AND o.state='confirmed'
                    AND json_extract(c.payload,'$.target')=? AND json_extract(c.payload,'$.departure') BETWEEN ? AND ?
                    AND c.id=(SELECT MAX(id) FROM journey_events WHERE code=c.code AND kind='cover')
                    AND NOT EXISTS (SELECT 1 FROM journey_events WHERE code=c.code AND id>c.id AND kind IN ('accept_cover','departure'))
                    ORDER BY departure""",
                        (actor["user_id"], now(), now() + 86399),
                    )
                ]
                data["metrics"] = staff_metrics(c)
            return data

    @app.post("/api/journey/{code}/transfer/{event}")
    def checkout(request: Request, code: str, event: int):
        limit(request, "transfer_checkout", 35)
        return transfer_payment(request, code, event, session, owner)

    @app.get("/api/journey/{code}/contract/{edition}")
    def archive(request: Request, code: str, edition: int):
        with storage.db() as c:
            actor = session(request, c)
            o = booking(c, code)
            require(
                actor["user_id"] and (actor["role"] == "staff" or owner(actor, o)),
                "Редакция не найдена.",
                404,
            )
            rows = events(c, code)
            version = next(
                (r for r in rows if r["kind"] == "terms" and r["id"] == edition), None
            )
            require(version, "Редакция не найдена.", 404)
            accepted = next(
                (
                    r["stamp"]
                    for r in rows
                    if r["kind"] == "policy_ack" and r["target"] == edition
                ),
                None,
            )
            record = {k: v for k, v in version.items() if k != "actor"}
            # Never substitute fields from today's order into historical editions.
            body = {
                "booking": code,
                "version": record,
                "acknowledged_at": accepted,
                "notice": "Архив условий. Ознакомление не является электронной подписью.",
            }
        return Response(
            json.dumps(body, ensure_ascii=False, indent=2),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="terms-{edition}.json"'
            },
        )

    @app.get("/api/journey/{code}/cancellation")
    def cancellation(code: str, request: Request):
        with storage.db() as c:
            actor = session(request, c)
            o = booking(c, code)
            require(owner(actor, o), "Заявка не найдена.", 404)
            return {"estimate": quote(c, o)}

    @app.get("/api/journey/{code}")
    def read(code: str, request: Request):
        with storage.db() as c:
            actor = session(request, c)
            require(actor["user_id"], "Войдите в кабинет.", 403)
            o = booking(c, code)
            require(
                actor["user_id"] and (actor["role"] == "staff" or owner(actor, o)),
                "Заявка не найдена.",
                404,
            )
            return view(c, booking(c, code), actor)

    @app.post("/api/journey/{code}")
    def edit(code: str, request: Request, d: Edit):
        with storage.db(True) as c:
            actor = session(request, c)
            require(actor["user_id"], "Войдите в кабинет.", 403)
            o = booking(c, code)
            action = d.data
            if action.kind in CLIENT:
                require(
                    actor["role"] == "client" and owner(actor, o),
                    "Заявка не найдена.",
                    404,
                )
            else:
                staff_only(request, c)
            if action.kind == "board":
                require(o["state"] == "confirmed", "Нужна действующая бронь.")
                require(
                    all(i in passengers(o) for i in action.seats),
                    "Проверьте номера мест.",
                )
                c.executemany(
                    "INSERT OR IGNORE INTO journey_boarding(code,seat,stamp,actor) VALUES(?,?,?,?)",
                    [(code, i, now(), actor["user_id"]) for i in action.seats],
                )
            else:
                rows = events(c, code)
                require(
                    d.rev == (rows[-1]["id"] if rows else 0),
                    "Заявка изменилась. Обновите раздел перед сохранением.",
                )
                require(len(rows) < 1000, "Лимит событий по заявке исчерпан.")
                save(c, o, actor, action, rows)
            return view(c, booking(c, code), actor)
