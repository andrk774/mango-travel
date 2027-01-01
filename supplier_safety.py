"""Partner onboarding, staff approvals, guarded payment and local recovery drills.

A supplier key is the canonical value of the supplier field across all its tours,
not the hotel name, feed identifier or tour number. Monetary amounts are RUB.
"""

import json
import secrets
import time
import unicodedata
from datetime import date, timedelta
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import supply
import travel_service
from storage import DEMO, db

SCHEMA = """
CREATE TABLE IF NOT EXISTS supplier_trial(
 partner TEXT PRIMARY KEY REFERENCES supplier_passports, ceiling INTEGER NOT NULL,actor INTEGER NOT NULL REFERENCES accounts);
CREATE TABLE IF NOT EXISTS supplier_tasks(
 id INTEGER PRIMARY KEY,partner TEXT NOT NULL REFERENCES supplier_passports,title TEXT NOT NULL,due TEXT NOT NULL,
 done INTEGER, UNIQUE(partner,title,due));
CREATE TABLE IF NOT EXISTS supplier_ping(
 partner TEXT PRIMARY KEY REFERENCES supplier_passports, contact TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS supplier_transition(
 partner TEXT PRIMARY KEY REFERENCES supplier_passports, prior TEXT NOT NULL REFERENCES supplier_passports, start TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS supplier_events(
 partner TEXT REFERENCES supplier_passports, service TEXT NOT NULL, departure TEXT NOT NULL,
 kind TEXT NOT NULL, minutes INTEGER NOT NULL, recorded_by INTEGER NOT NULL REFERENCES accounts,
 PRIMARY KEY(partner,service,departure));
CREATE TABLE IF NOT EXISTS supplier_passports(
 partner TEXT PRIMARY KEY, revision INTEGER NOT NULL,
 booking TEXT NOT NULL, cancellation TEXT NOT NULL, refund TEXT NOT NULL,
 contact TEXT NOT NULL, manager INTEGER NOT NULL REFERENCES accounts,
 ceiling INTEGER NOT NULL CHECK(ceiling>=0), checked INTEGER, test_id TEXT);
CREATE TABLE IF NOT EXISTS supplier_contracts(
 partner TEXT REFERENCES supplier_passports, revision INTEGER,
 recipient TEXT NOT NULL, agreement TEXT NOT NULL,
 author INTEGER NOT NULL REFERENCES accounts, approved_by INTEGER REFERENCES accounts,
 approved_at INTEGER, PRIMARY KEY(partner,revision), CHECK(author<>approved_by));
CREATE TABLE IF NOT EXISTS supplier_payees(
 code TEXT PRIMARY KEY REFERENCES orders(code), partner TEXT NOT NULL, revision INTEGER NOT NULL,
 FOREIGN KEY(partner,revision) REFERENCES supplier_contracts);
CREATE TRIGGER IF NOT EXISTS supplier_unbind_cancelled
 AFTER UPDATE OF pay_key ON orders
 WHEN OLD.pay_key IS NOT NULL AND NEW.pay_key IS NULL AND NEW.paid=0
 BEGIN
    DELETE FROM supplier_payees WHERE code=NEW.code;
 END;
CREATE TABLE IF NOT EXISTS supplier_advances(
 code TEXT PRIMARY KEY REFERENCES orders(code), partner TEXT NOT NULL, revision INTEGER NOT NULL,
 amount INTEGER NOT NULL CHECK(amount>0), actor INTEGER NOT NULL REFERENCES accounts,
 stamp INTEGER NOT NULL, returned INTEGER, returned_by INTEGER REFERENCES accounts,
 FOREIGN KEY(partner,revision) REFERENCES supplier_contracts);
CREATE INDEX IF NOT EXISTS supplier_open_advances ON supplier_advances(partner) WHERE returned IS NULL;
CREATE TABLE IF NOT EXISTS supplier_requests(
 code TEXT PRIMARY KEY REFERENCES orders(code), partner TEXT NOT NULL, request_id TEXT UNIQUE NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('ready','unknown','confirmed')), reference TEXT);
CREATE TABLE IF NOT EXISTS supplier_demo_bookings(
 request_id TEXT PRIMARY KEY, reference TEXT UNIQUE NOT NULL,
 cancelled INTEGER NOT NULL DEFAULT 0 CHECK(cancelled IN (0,1)));
CREATE TABLE IF NOT EXISTS supplier_vouchers(
 code TEXT PRIMARY KEY REFERENCES orders(code), issued INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS supplier_extras(
 id TEXT PRIMARY KEY, code TEXT NOT NULL REFERENCES orders(code),
 actor INTEGER NOT NULL REFERENCES accounts, amount INTEGER NOT NULL CHECK(amount>0),
 reason TEXT NOT NULL, until INTEGER NOT NULL, invoice TEXT UNIQUE, paid_at INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS supplier_one_extra ON supplier_extras(code) WHERE invoice IS NULL;
CREATE TABLE IF NOT EXISTS supplier_extra_reversals(
 extra TEXT PRIMARY KEY REFERENCES supplier_extras(id), reversed_at INTEGER NOT NULL);
INSERT OR IGNORE INTO supplier_extra_reversals(extra,reversed_at)
 SELECT x.id,o.updated FROM supplier_extras x JOIN orders o ON o.code=x.code
 WHERE o.state='cancelled' AND x.paid_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS supplier_drills(
 id INTEGER PRIMARY KEY, tour_id INTEGER NOT NULL REFERENCES tours,
 day TEXT NOT NULL, actor INTEGER NOT NULL REFERENCES accounts,
 backup TEXT NOT NULL, places INTEGER NOT NULL, needed INTEGER NOT NULL,
 closed TEXT NOT NULL, stamp INTEGER NOT NULL);
"""


def now():
    return int(time.time())


def conflict(message):
    raise HTTPException(409, message)


def training():
    if not DEMO:
        raise HTTPException(403, "Доступно только в учебной базе.")


def key(supplier):
    return " ".join(unicodedata.normalize("NFKC", supplier).casefold().split())


def ready(c):
    return {
        r[0]
        for r in c.execute(
            "SELECT partner FROM supplier_passports WHERE checked IS NOT NULL"
        )
    }


def require_passport(c, supplier):
    if (
        supplier
        and not c.execute(
            "SELECT 1 FROM supplier_passports WHERE partner=? AND checked IS NOT NULL",
            (key(supplier),),
        ).fetchone()
    ):
        conflict("Поставщик пока доступен только для поиска. Нужна проверка отмены.")


def fetch(c, sql, *args):
    row = c.execute(sql, args).fetchone()
    if row is None:
        raise HTTPException(404, "Запись не найдена.")
    return dict(row)


def booking(c, code):
    return fetch(c, "SELECT * FROM orders WHERE code=?", code)


def require_contract(c, supplier):
    row = c.execute(
        "SELECT * FROM supplier_contracts WHERE partner=? ORDER BY revision DESC LIMIT 1",
        (key(supplier),),
    ).fetchone()
    if not row or row["approved_at"] is None:
        conflict("Реквизиты поставщика ещё не подтверждены вторым сотрудником.")
    return row


def bind_payee(c, order):
    """Snapshot the approved payee at payment initiation, including uncertain requests."""
    if not order["supplier"]:
        return
    require_passport(c, order["supplier"])
    contract = require_contract(c, order["supplier"])
    previous = c.execute(
        "SELECT revision FROM supplier_advances WHERE code=? AND returned IS NULL",
        (order["code"],),
    ).fetchone()
    if previous and previous["revision"] != contract["revision"]:
        conflict("Сначала сверьте аванс по предыдущей редакции договора.")
    c.execute(
        """INSERT INTO supplier_payees(code,partner,revision) VALUES (?,?,?)
           ON CONFLICT(code) DO UPDATE SET partner=excluded.partner,revision=excluded.revision""",
        (order["code"], contract["partner"], contract["revision"]),
    )


def check_transition(c, order, target, reference):
    req = c.execute(
        "SELECT * FROM supplier_requests WHERE code=?", (order["code"],)
    ).fetchone()
    if req:
        if req["status"] == "unknown" and (
            target in ("cancelled", "confirmed") or reference
        ):
            conflict("Сначала сверьте исходный запрос у поставщика.")
        if req["reference"] and reference != req["reference"]:
            conflict("Номер брони уже получен от поставщика.")
    if target == "confirmed" and target != order["state"]:
        require_passport(c, order["supplier"])
    if target == "cancelled" and target != order["state"]:
        if c.execute(
            "SELECT 1 FROM supplier_advances WHERE code=? AND returned IS NULL",
            (order["code"],),
        ).fetchone():
            conflict("Перед отменой сверьте аванс поставщику.")
        if req and req["status"] == "confirmed":
            cancel_demo(c, req["request_id"])
        # The order transition and all demo reversals commit or roll back together.
        c.execute(
            """INSERT OR IGNORE INTO supplier_extra_reversals(extra,reversed_at)
               SELECT id,? FROM supplier_extras WHERE code=? AND paid_at IS NOT NULL""",
            (now(), order["code"]),
        )


def issue_voucher(c, code):
    # The identifier is permanent. Render the PDF from the current order, never
    # keep a second copy of personal data in this register.
    c.execute("INSERT OR IGNORE INTO supplier_vouchers VALUES(?,?)", (code, now()))


class Exact(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)


class Passport(Exact):
    supplier: str = Field(min_length=1, max_length=120)
    revision: int = Field(ge=0, le=2147483647)
    booking: str = Field(min_length=1, max_length=40)
    cancellation: str = Field(min_length=1, max_length=40)
    refund: str = Field(min_length=1, max_length=40)
    contact: str = Field(min_length=2, max_length=100)
    ceiling: int = Field(ge=0, le=1_000_000_000)


class Revision(Exact):
    supplier: str = Field(min_length=1, max_length=120)
    revision: int = Field(ge=1, le=2147483647)


class Check(Revision):
    evidence: str = Field(default="", max_length=80)


class Contract(Exact):
    supplier: str = Field(min_length=1, max_length=120)
    revision: int = Field(ge=0, le=2147483647)
    agreement: str = Field(min_length=2, max_length=80)
    recipient: str = Field(min_length=3, max_length=120)


class Amount(Exact):
    amount: int = Field(ge=1, le=120_000_000)


class Advance(Amount):
    revision: int = Field(ge=1, le=2147483647)


class Extra(Amount):
    reason: str = Field(min_length=3, max_length=120)
    minutes: int = Field(ge=1, le=1440)


class ConfirmExtra(Amount):
    id: str = Field(pattern=r"^[0-9a-f]{32}$")


class Dispatch(Exact):
    mode: Literal["send", "before", "lost", "check"]


class Drill(Exact):
    tour_id: int = Field(ge=1, le=2147483647)
    start: str = Field(pattern=r"^\d{4}-\d\d-\d\d$")
    alternative: str = Field(min_length=3, max_length=100)
    places: int = Field(ge=0, le=1000)


def reserved(c, partner):
    return c.execute(
        "SELECT COALESCE(SUM(amount),0) FROM supplier_advances WHERE partner=? AND returned IS NULL",
        (partner,),
    ).fetchone()[0]


def available_advance(c, o):
    return min(travel_service.net(c, o), o["total"] - o["refunded"])


def save_passport(c, d, actor):
    partner = key(d.supplier)
    if not any(
        key(r[0]) == partner
        for r in c.execute("SELECT DISTINCT supplier FROM tours WHERE supplier<>''")
    ):
        conflict("Выберите поставщика из каталога.")
    current = c.execute(
        "SELECT revision FROM supplier_passports WHERE partner=?", (partner,)
    ).fetchone()
    if (current[0] if current else 0) != d.revision:
        conflict("Паспорт изменён. Обновите страницу.")
    if d.ceiling < reserved(c, partner):
        conflict("Лимит ниже суммы незакрытых авансов.")
    c.execute(
        """INSERT INTO supplier_passports(partner,revision,booking,cancellation,refund,contact,manager,ceiling)
           VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(partner) DO UPDATE SET revision=excluded.revision,
           booking=excluded.booking,cancellation=excluded.cancellation,refund=excluded.refund,
           contact=excluded.contact,manager=excluded.manager,ceiling=excluded.ceiling,checked=NULL,test_id=NULL""",
        (
            partner,
            d.revision + 1,
            d.booking,
            d.cancellation,
            d.refund,
            d.contact,
            actor,
            d.ceiling,
        ),
    )
    return {"revision": d.revision + 1}


def send_demo(c, request_id):
    c.execute(
        "INSERT OR IGNORE INTO supplier_demo_bookings(request_id,reference) VALUES(?,?)",
        (request_id, "DEMO-" + secrets.token_hex(8).upper()),
    )


def cancel_demo(c, ticket):
    return c.execute(
        "UPDATE supplier_demo_bookings SET cancelled=1 WHERE request_id=? AND cancelled=0",
        (ticket,),
    ).rowcount


def cancel_drill(c, partner):
    # Same training adapter as the retry workflow. No order, payments or notifications.
    ticket = key(partner) + "/" + secrets.token_hex(16)
    c.execute("SAVEPOINT simulated_cancellation")
    try:
        send_demo(c, ticket)
        for expected in (1, 0):
            changed = cancel_demo(c, ticket)
            if changed != expected:
                conflict("Повтор отмены дал неверный результат.")
        if (
            c.execute(
                "SELECT cancelled FROM supplier_demo_bookings WHERE request_id=?",
                (ticket,),
            ).fetchone()[0]
            != 1
        ):
            conflict("Проверка отмены не пройдена.")
    finally:
        c.execute("ROLLBACK TO simulated_cancellation")
        c.execute("RELEASE simulated_cancellation")
    return "DEMO-" + ticket.rsplit("/", 1)[-1]


def dispatch(code, mode, request, staff_only):
    """Commit intent before simulated delivery, then recover only by the original ID."""
    training()
    with db(True) as c:
        staff_only(request, c)
        o = booking(c, code)
        if not o["supplier"] or o["state"] not in ("new", "contact"):
            conflict("Нужна открытая заявка поставщика.")
        prior = c.execute(
            "SELECT * FROM supplier_requests WHERE code=?", (code,)
        ).fetchone()
        if prior and prior["status"] == "confirmed":
            return dict(prior)
        if o["reference"]:
            conflict("Номер брони уже присвоен.")
        if not prior:
            if mode == "check":
                conflict("Нет исходного запроса.")
            c.execute(
                "INSERT INTO supplier_requests VALUES(?,?,?,'ready',NULL)",
                (code, key(o["supplier"]), secrets.token_hex(16)),
            )
            prior = c.execute(
                "SELECT * FROM supplier_requests WHERE code=?", (code,)
            ).fetchone()
        request_id = prior["request_id"]
        if prior["status"] == "ready":
            require_passport(c, o["supplier"])
            if mode == "check":
                conflict("Запрос не отправлен.")
            if mode == "before":
                return dict(prior)
            c.execute(
                "UPDATE supplier_requests SET status='unknown' WHERE code=?", (code,)
            )
            # Local supplier double. The order exists on its side even if no reply arrives.
            send_demo(c, request_id)
            if mode == "lost":
                return dict(prior) | {"status": "unknown"}
    with db(True) as c:
        staff_only(request, c)
        receipt = c.execute(
            "SELECT reference FROM supplier_demo_bookings WHERE request_id=?",
            (request_id,),
        ).fetchone()
        if (
            receipt
            and c.execute(
                "UPDATE supplier_requests SET status='confirmed',reference=? WHERE code=? AND status='unknown'",
                (receipt[0], code),
            ).rowcount
        ):
            c.execute(
                "UPDATE orders SET reference=?,version=version+1,updated=? WHERE code=?",
                (receipt[0], now(), code),
            )
        return fetch(c, "SELECT * FROM supplier_requests WHERE code=?", code)


class Outcome(Exact):
    supplier: str = Field(min_length=1,max_length=100)
    service: str = Field(min_length=1,max_length=80)
    departure: date = Field(strict=False)
    kind: Literal["complete","supplier","customer"]
    minutes: int = Field(ge=0,le=525600,strict=True)


class Followup(Exact):
    supplier:str=Field(min_length=1,max_length=120)
    action:Literal["trial","ping","task","done","transfer"]
    amount:int=Field(default=0,ge=0,le=1000000000)
    title:str=Field(default="",max_length=120)
    day:date|None=Field(default=None,strict=False)


def check_trial(c,name):
    if not name:
        return
    partner=key(name)
    trial=c.execute("SELECT ceiling FROM supplier_trial WHERE partner=?",(partner,)).fetchone()
    if trial and trial[0]:
        used=sum(1 for r in c.execute("""SELECT supplier FROM orders WHERE supplier<>''
                AND state IN ('new','contact','confirmed') AND date(start,'+'||nights||' days')>=date('now')""")
            if key(r[0])==partner)
        if used>=trial[0]:
            conflict("Достигнут пробный лимит. Сотруднику требуется проверить исполнение договора.")


def service_match(c,partner):
    boundary=c.execute("SELECT prior,start FROM supplier_transition WHERE partner=?",(partner,)).fetchone()
    if not boundary:
        return None
    old,first=boundary
    cut=date.fromisoformat(first)
    period=min(30,(date.today()-cut).days+1)
    rows=c.execute("""SELECT * FROM supplier_events WHERE kind!='customer'
        AND ((partner=? AND departure>=? AND departure<?) OR (partner=? AND departure>=? AND departure<?))
        ORDER BY service,departure""",(old,(cut-timedelta(days=period)).isoformat(),first,partner,first,(cut+timedelta(days=period)).isoformat()))
    groups={}
    for r in rows:
        groups.setdefault(r["service"],[[],[]])[int(r["partner"]==partner)].append({"date":r["departure"],"kind":r["kind"]})
    def score(events):
        return round(sum(e["kind"]=="complete" for e in events)*100/len(events),1)
    return {"from":old,"start":first,"days":period,
      "details":[{"service":service,"before":score(a),"after":score(b),"records":a+b} for service,(a,b) in groups.items() if a and b]}


def quality(c,partner):
    events=[dict(r) for r in c.execute(
        "SELECT service,departure,kind,minutes FROM supplier_events WHERE partner=? ORDER BY departure DESC,service",
        (partner,))]
    delivered=sum(r["kind"]=="complete" for r in events)
    missed=sum(r["kind"]=="supplier" for r in events)
    times=sorted(r["minutes"] for r in events)
    tasks=[dict(r) for r in c.execute("SELECT * FROM supplier_tasks WHERE partner=? ORDER BY due,id",(partner,))]
    ping=c.execute("""SELECT at FROM supplier_ping p JOIN supplier_passports s USING(partner)
        WHERE p.partner=? AND p.contact=s.contact""",(partner,)).fetchone()
    trial=c.execute("SELECT ceiling FROM supplier_trial WHERE partner=?",(partner,)).fetchone()
    return dict(events=events, delivered=delivered,missed=missed,
                comparison=service_match(c,partner),trial=trial[0] if trial else 0,
                tasks=tasks,open=sum(not r["done"] for r in tasks),contact_at=ping[0] if ping else None,
                rating=round(delivered*100/(delivered+missed),1) if delivered else None,
                p90=times[(len(times)*9-1)//10] if times else None)

def office(c, actor):
    partners = {}
    for r in c.execute(
        "SELECT DISTINCT supplier FROM tours WHERE supplier<>'' ORDER BY supplier"
    ):
        partners.setdefault(key(r[0]), {"supplier": r[0], "partner": key(r[0])})
    for r in c.execute(
        "SELECT p.*,a.email FROM supplier_passports p JOIN accounts a ON a.id=p.manager"
    ):
        partners.setdefault(
            r["partner"], {"supplier": r["partner"], "partner": r["partner"]}
        )["passport"] = dict(r)
    for partner, p in partners.items():
        p["reserved"] = reserved(c, partner)
        p["quality"] = quality(c,partner)
        contract = c.execute(
            "SELECT * FROM supplier_contracts WHERE partner=? ORDER BY revision DESC LIMIT 1",
            (partner,),
        ).fetchone()
        if contract:
            p["contract"] = dict(
                contract,
                may_approve=not contract["approved_at"] and contract["author"] != actor,
            )
    return list(partners.values())


def completed(o):
    # Subtract nights from today rather than adding to a potentially remote date.
    return (
        o["state"] == "completed"
        and o["refunded"] < o["total"]
        and (not o["supplier"] or o["reference"])
        and date.fromisoformat(o["start"]) <= date.today() - timedelta(days=o["nights"])
    )


def shown(c, s, staff):
    if staff:
        items = c.execute("""SELECT o.code,o.tour_id,o.title,o.supplier,o.start,o.state,o.total,o.refunded,o.reference,
            p.revision,p.recipient,p.agreement,r.status AS delivery,r.request_id,
            a.amount AS advance,a.returned,v.issued FROM orders o
            LEFT JOIN supplier_payees b ON b.code=o.code
            LEFT JOIN supplier_contracts p ON b.partner=p.partner AND b.revision=p.revision
            LEFT JOIN supplier_requests r ON r.code=o.code LEFT JOIN supplier_advances a ON a.code=o.code
            LEFT JOIN supplier_vouchers v ON v.code=o.code ORDER BY o.id DESC""")
    else:
        items = c.execute(
            """SELECT code,title,start,state,total FROM orders
             WHERE user_id=? OR guest=? ORDER BY id DESC""",
            (s["user_id"], s["digest"]),
        )
    orders = [dict(r) for r in items]
    extras = c.execute(
        """SELECT x.id,x.actor,x.reason,x.amount,x.until,x.code,x.invoice,x.paid_at,r.reversed_at,
            CASE WHEN r.extra IS NOT NULL THEN 'reversed'
                 WHEN x.paid_at IS NOT NULL THEN 'paid' ELSE 'pending' END AS status
        FROM supplier_extras x JOIN orders o ON x.code=o.code
        LEFT JOIN supplier_extra_reversals r ON r.extra=x.id
        WHERE (? OR o.user_id=? OR o.guest=?) AND
            (x.paid_at IS NOT NULL OR (o.state='confirmed' AND o.refunded<o.total AND x.until>?))
        ORDER BY x.until DESC""",
        (staff, s["user_id"], s["digest"], now()),
    )
    groups = {o["code"]: o for o in orders}
    for extra in extras:
        groups[extra["code"]].setdefault("extras", []).append(dict(extra))
    for o in orders:
        if staff:
            o["proof"] = bool(o["issued"] and completed(o))
            o["partner"] = key(o["supplier"])
            if o["state"] == "confirmed" and o["supplier"]:
                o["available_advance"] = available_advance(c, o)
    resp = {"staff": staff, "orders": orders, "demo": DEMO}
    if staff:
        resp["partners"] = office(c, s["user_id"])
        resp["hotels"] = [
            dict(r)
            for r in c.execute(
                "SELECT id,title,dates FROM tours WHERE active=1 ORDER BY title"
            )
        ]
    return resp


def register(app, staff_only, session, owner):
    @app.get("/api/suppliers")
    def dashboard(request: Request):
        with db() as c:
            s = session(request, c)
            return shown(c, s, s["role"] == "staff")

    @app.post("/api/admin/suppliers/outcome")
    def outcome(request: Request,d:Outcome):
        with db(True) as c:
            who=staff_only(request,c)
            partner=key(d.supplier)
            if d.departure>date.today() or not c.execute("SELECT 1 FROM supplier_passports WHERE partner=?",(partner,)).fetchone():
                conflict("Проверьте паспорт поставщика и дату оказания услуги.")
            ident=(partner,key(d.service),d.departure.isoformat())
            existing=c.execute("SELECT kind,minutes FROM supplier_events WHERE partner=? AND service=? AND departure=?",ident).fetchone()
            if existing and tuple(existing)!=(d.kind,d.minutes):
                conflict("Для этой услуги уже указан другой итог. Сверьте событие.")
            if not existing:
                c.execute("INSERT INTO supplier_events VALUES(?,?,?,?,?,?)",(*ident,d.kind,d.minutes,who))
            return quality(c,partner)

    @app.post("/api/admin/suppliers/follow-up")
    def follow_up(d:Followup,request:Request):
        with db(True) as c:
            actor=staff_only(request,c)
            partner=key(d.supplier)
            passport=fetch(c,"SELECT * FROM supplier_passports WHERE partner=?",partner)
            if d.action=="trial":
                c.execute("INSERT OR REPLACE INTO supplier_trial VALUES(?,?,?)",(partner,d.amount,actor))
            elif d.action=="ping":
                c.execute("INSERT OR REPLACE INTO supplier_ping VALUES(?,?,?)",(partner,passport["contact"],now()))
            elif d.action=="task":
                if not d.title or not d.day:
                    conflict("Укажите действие и срок.")
                c.execute("INSERT OR IGNORE INTO supplier_tasks(partner,title,due) VALUES(?,?,?)",(partner,d.title,d.day.isoformat()))
            elif d.action=="done":
                if not c.execute("UPDATE supplier_tasks SET done=? WHERE id=? AND partner=? AND done IS NULL",(now(),d.amount,partner)).rowcount:
                    conflict("Проверьте номер незакрытой задачи.")
            elif d.action=="transfer":
                prior=key(d.title)
                if prior==partner or not d.day or d.day>date.today() or d.day.year<2000:
                    conflict("Укажите предшественника и реальную дату передачи.")
                fetch(c,"SELECT partner FROM supplier_passports WHERE partner=?",prior)
                c.execute("INSERT OR REPLACE INTO supplier_transition VALUES(?,?,?)",(partner,prior,d.day.isoformat()))
            return quality(c,partner)

    @app.post("/api/admin/suppliers/passport")
    def passport(d: Passport, request: Request):
        with db(True) as c:
            return save_passport(c, d, staff_only(request, c))

    @app.post("/api/admin/suppliers/check")
    def check(d: Check, request: Request):
        with db(True) as c:
            actor = staff_only(request, c)
            partner = key(d.supplier)
            record = fetch(
                c,
                "SELECT * FROM supplier_passports WHERE partner=? AND revision=?",
                partner,
                d.revision,
            )
            if record["checked"]:
                return {"test_id": record["test_id"]}
            if not DEMO and len(d.evidence) < 5:
                conflict("Укажите номер протокола проверки отмены у поставщика.")
            evidence = cancel_drill(c, partner) if DEMO else d.evidence
            c.execute(
                "UPDATE supplier_passports SET checked=?,test_id=? WHERE partner=?",
                (now(), evidence, partner),
            )
            return {"test_id": evidence, "actor": actor}

    @app.post("/api/admin/suppliers/contracts")
    def contract(d: Contract, request: Request):
        with db(True) as c:
            actor = staff_only(request, c)
            partner = key(d.supplier)
            fetch(c, "SELECT partner FROM supplier_passports WHERE partner=?", partner)
            revision = c.execute(
                "SELECT COALESCE(MAX(revision),0) FROM supplier_contracts WHERE partner=?",
                (partner,),
            ).fetchone()[0]
            if revision != d.revision:
                conflict("Проверьте актуальную редакцию договора.")
            c.execute(
                "INSERT INTO supplier_contracts VALUES(?,?,?,?,?,NULL,NULL)",
                (partner, revision + 1, d.recipient, d.agreement, actor),
            )
            return {"revision": revision + 1}

    @app.post("/api/admin/suppliers/approve")
    def approve(d: Revision, request: Request):
        with db(True) as c:
            actor = staff_only(request, c)
            partner = key(d.supplier)
            last = fetch(
                c,
                "SELECT * FROM supplier_contracts WHERE partner=? ORDER BY revision DESC LIMIT 1",
                partner,
            )
            if last["revision"] != d.revision or last["approved_at"]:
                conflict("Редакция договора уже изменилась.")
            if actor == last["author"]:
                raise HTTPException(
                    403, "Изменение должен подтвердить второй сотрудник."
                )
            c.execute(
                "UPDATE supplier_contracts SET approved_at=?,approved_by=? WHERE partner=? AND revision=?",
                (now(), actor, partner, d.revision),
            )
            return {"revision": d.revision}

    @app.post("/api/admin/suppliers/{code}/dispatch")
    def submit(code: str, d: Dispatch, request: Request):
        return dispatch(code, d.mode, request, staff_only)

    @app.post("/api/admin/suppliers/{code}/advance")
    def advance(code: str, d: Advance, request: Request):
        with db(True) as c:
            actor = staff_only(request, c)
            training()
            o = booking(c, code)
            if (
                o["state"] != "confirmed"
                or not o["supplier"]
                or d.amount > available_advance(c, o)
            ):
                conflict("Проверьте поставщика, статус и сумму брони.")
            partner = key(o["supplier"])
            require_passport(c, o["supplier"])
            bound = c.execute(
                "SELECT revision FROM supplier_payees WHERE code=?", (code,)
            ).fetchone()
            revision = (
                bound["revision"]
                if bound
                else require_contract(c, o["supplier"])["revision"]
            )
            if revision != d.revision:
                conflict("Проверьте редакцию договора получателя.")
            if c.execute(
                "SELECT 1 FROM supplier_advances WHERE code=?", (code,)
            ).fetchone():
                conflict("Аванс уже зарегистрирован.")
            limit = fetch(
                c, "SELECT ceiling FROM supplier_passports WHERE partner=?", partner
            )["ceiling"]
            if reserved(c, partner) + d.amount > limit:
                conflict("Превышен общий лимит авансов поставщику.")
            c.execute(
                "INSERT INTO supplier_advances VALUES(?,?,?,?,?,?,NULL,NULL)",
                (code, partner, revision, d.amount, actor, now()),
            )
            return {"reserved": reserved(c, partner)}

    @app.post("/api/admin/suppliers/{code}/return")
    def release(code: str, request: Request):
        with db(True) as c:
            actor = staff_only(request, c)
            training()
            advance = fetch(c, "SELECT * FROM supplier_advances WHERE code=?", code)
            c.execute(
                "UPDATE supplier_advances SET returned=?,returned_by=? WHERE code=? AND returned IS NULL",
                (now(), actor, code),
            )
            return {"reserved": reserved(c, advance["partner"])}

    @app.post("/api/admin/suppliers/{code}/extras")
    def charge(code: str, d: Extra, request: Request):
        with db(True) as c:
            actor = staff_only(request, c)
            training()
            o = booking(c, code)
            if o["state"] != "confirmed" or o["refunded"] >= o["total"]:
                conflict("Доплата доступна только для активной брони.")
            n = now()
            c.execute(
                "DELETE FROM supplier_extras WHERE code=? AND until<=? AND invoice IS NULL",
                (code, n),
            )
            if c.execute(
                "SELECT 1 FROM supplier_extras WHERE code=? AND invoice IS NULL",
                (code,),
            ).fetchone():
                conflict("Для этой брони уже есть запрос.")
            proposal = secrets.token_hex(16)
            c.execute(
                "INSERT INTO supplier_extras VALUES(?,?,?,?,?,?,NULL,NULL)",
                (proposal, code, actor, d.amount, d.reason, n + 60 * d.minutes),
            )
            return {"id": proposal, "until": n + 60 * d.minutes}

    @app.post("/api/suppliers/{code}/confirm")
    def confirm(code: str, d: ConfirmExtra, request: Request):
        with db(True) as c:
            training()
            if not owner(session(request, c), booking(c, code)):
                raise HTTPException(403, "Нужен владелец брони.")
            item = fetch(
                c, "SELECT * FROM supplier_extras WHERE id=? AND code=?", d.id, code
            )
            if item["amount"] != d.amount:
                conflict("Проверьте сумму запроса.")
            if item["invoice"]:
                if c.execute(
                    "SELECT 1 FROM supplier_extra_reversals WHERE extra=?", (d.id,)
                ).fetchone():
                    conflict("Бронь отменена. Учебная доплата возвращена.")
                return {"invoice": item["invoice"]}
            o = booking(c, code)
            if (
                item["until"] <= now()
                or o["state"] != "confirmed"
                or o["refunded"] >= o["total"]
            ):
                conflict("Требование недействительно.")
            invoice = "DEMO-" + secrets.token_hex(10).upper()
            c.execute(
                "UPDATE supplier_extras SET invoice=?,paid_at=? WHERE id=?",
                (invoice, now(), d.id),
            )
            return {"invoice": invoice}

    @app.get("/api/admin/suppliers/{code}/proof")
    def proof(code: str, request: Request):
        with db() as c:
            staff_only(request, c)
            o = booking(c, code)
            if not completed(o):
                conflict("Требуется состоявшаяся поездка с подтверждением поставщика.")
            end = date.fromisoformat(o["start"]) + timedelta(days=o["nights"])
            issued = fetch(c, "SELECT issued FROM supplier_vouchers WHERE code=?", code)
            return {
                "code": code,
                "title": o["title"],
                "start": o["start"],
                "end": end,
                "agreed": o["consent_at"],
                "version": o["quoted_version"],
                "program": o["program"],
                "includes": o["includes"],
                "total": o["total"],
                "issued": issued["issued"],
                "supplier": o["supplier"],
                "response": o["reference"] or "Подтверждено организатором",
            }

    @app.post("/api/admin/suppliers/drill")
    def rehearse(d: Drill, request: Request):
        with db(True) as c:
            actor = staff_only(request, c)
            row = fetch(c, "SELECT * FROM tours WHERE id=? AND active=1", d.tour_id)
            if (
                d.start not in json.loads(row["dates"])
                or d.start < date.today().isoformat()
            ):
                conflict("Выберите действующий заезд.")
            if key(row["title"]) == key(d.alternative):
                conflict("Нужно другое размещение.")
            needed = max(1, supply.inventory(c).get((d.tour_id, d.start), 0))
            closed = (date.fromisoformat(d.start) - timedelta(days=1)).isoformat()
            ticket = c.execute(
                "INSERT INTO supplier_drills(tour_id,day,actor,backup,places,needed,closed,stamp) VALUES(?,?,?,?,?,?,?,?)",
                (
                    d.tour_id,
                    d.start,
                    actor,
                    d.alternative,
                    d.places,
                    needed,
                    closed,
                    now(),
                ),
            ).lastrowid
            return {
                "drill": ticket,
                "closed": closed,
                "needed": needed,
                "ready": d.places >= needed,
                "missing": max(0, needed - d.places),
                "alternative": d.alternative,
            }
