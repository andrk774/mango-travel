"""Immutable staff estimates. Agreement and review never reserve a booking."""

import json
from datetime import date
from typing import Annotated, Literal

from fastapi import HTTPException, Request
from pydantic import Field, StrictBool, model_validator

import storage
from guide_slots import Code
from supply import Exact

SCHEMA = """
CREATE TABLE IF NOT EXISTS agency_terms(
 agency TEXT PRIMARY KEY, data TEXT NOT NULL, actor INTEGER NOT NULL REFERENCES accounts(id));
CREATE TABLE IF NOT EXISTS agency_quotes(
 ref TEXT PRIMARY KEY, delegation TEXT NOT NULL, agency TEXT NOT NULL,
 actor INTEGER NOT NULL REFERENCES accounts(id), data TEXT NOT NULL,
 total INTEGER NOT NULL, status TEXT NOT NULL, reviewer INTEGER REFERENCES accounts(id),
 confirmed INTEGER REFERENCES accounts(id));
CREATE INDEX IF NOT EXISTS agency_queue ON agency_quotes(delegation,status);
CREATE TABLE IF NOT EXISTS tax_versions(
 ref TEXT PRIMARY KEY, actor INTEGER NOT NULL REFERENCES accounts(id), data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS selection_outcomes(
 code TEXT PRIMARY KEY REFERENCES orders(code) ON DELETE CASCADE, reason TEXT NOT NULL);
"""
Short = Annotated[str, Field(min_length=1, max_length=180)]
Money = Annotated[int, Field(strict=True, ge=0, le=10000000)]
Percent = Annotated[int, Field(strict=True, ge=0, le=100)]


class Terms(Exact):
    id: Code
    title: Short
    contact: Short
    brand: Short
    discount: Percent
    fee: Percent
    minimum: Money
    until: date


class Service(Exact):
    title: Short
    amount: Money
    cost: Money
    fixed: StrictBool
    eligible: StrictBool


class Quote(Exact):
    ref: Code
    delegation: Code
    agreement: Terms
    guests: int = Field(strict=True, gt=0, le=10000)
    valid: date
    services: list[Service] = Field(min_length=1, max_length=200)

    def kopecks(self):
        return sum(
            s.amount * (1 if s.fixed else self.guests) * (100 - self.agreement.discount)
            for s in self.services
        )


class Review(Exact):
    ref: Code
    action: Literal["approve", "dispute", "confirm"]


class Rule(Exact):
    city: Short
    type: Short
    start: date
    end: date
    amount: Money
    currency: str = Field(pattern="^[A-Z]{3}$")
    max: Money
    source: Short
    checked: date
    priority: Money


class Stay(Exact):
    city: Short
    hotel: Short
    type: Short
    start: date
    end: date
    actual: date
    included: StrictBool
    exempt: Literal["Нет", "Ожидается", "Подтверждена"]
    reception: Money


class Taxes(Exact):
    ref: Code
    rules: list[Rule] = Field(min_length=1, max_length=200)
    stays: list[Stay] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def consistent(self):
        for i, r in enumerate(self.rules):
            if r.start > r.end or any(
                r.city == o.city
                and r.type == o.type
                and r.priority == o.priority
                and r.start <= o.end
                and o.start <= r.end
                for o in self.rules[:i]
            ):
                raise ValueError("Проверьте периоды и приоритет правил.")
        if any(
            s.start >= min(s.actual, s.end)
            or (max(s.actual, s.end) - s.start).days > 366
            for s in self.stays
        ):
            raise ValueError("Проверьте сроки.")
        return self


def check_contract(c, q):
    terms = c.execute(
        "SELECT data FROM agency_terms WHERE agency=?", (q.agreement.id,)
    ).fetchone()
    if not terms or Terms.model_validate_json(terms[0]) != q.agreement:
        raise HTTPException(409, "Уточните действующую редакцию договора агентства.")
    if date.today() > min(q.agreement.until, q.valid):
        raise HTTPException(409, "Истёк срок договора или сметы.")


def register(app, staff_only):
    @app.post("/api/admin/agencies/terms")
    def terms(req: Request, d: Terms):
        with storage.db(True) as c:
            actor = staff_only(req, c)
            existing = c.execute(
                "SELECT actor FROM agency_terms WHERE agency=?", (d.id,)
            ).fetchone()
            if existing and existing[0] != actor:
                raise HTTPException(403, "Договор может обновить его руководитель.")
            c.execute(
                """INSERT INTO agency_terms VALUES(?,?,?) ON CONFLICT(agency)
                DO UPDATE SET data=excluded.data,actor=excluded.actor""",
                (d.id, d.model_dump_json(), actor),
            )
            return {"agency": d.id}

    @app.get("/api/admin/agencies/terms/{agency}")
    def get_terms(req: Request, agency: Code):
        with storage.db() as c:
            staff_only(req, c)
            row = c.execute(
                "SELECT data FROM agency_terms WHERE agency=?", (agency,)
            ).fetchone()
            if not row:
                raise HTTPException(404, "Договор пока не записан.")
            return json.loads(row[0])

    @app.post("/api/admin/agencies/quotes")
    def save(req: Request, d: Quote):
        with storage.db(True) as c:
            actor = staff_only(req, c)
            check_contract(c, d)
            total = d.kopecks()
            state = "review" if total < d.agreement.minimum * 100 else "open"
            if (
                state == "review"
                and actor
                == c.execute(
                    "SELECT actor FROM agency_terms WHERE agency=?", (d.agreement.id,)
                ).fetchone()[0]
            ):
                raise HTTPException(
                    409,
                    "Смету ниже порога должен подать второй сотрудник на решение руководителю договора.",
                )
            if not c.execute(
                """INSERT INTO agency_quotes
                (ref,delegation,agency,actor,data,total,status) VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(ref) DO NOTHING""",
                (
                    d.ref,
                    d.delegation,
                    d.agreement.id,
                    actor,
                    d.model_dump_json(),
                    total,
                    state,
                ),
            ).rowcount:
                raise HTTPException(
                    409, "Код варианта занят. Для изменения сохраните новую версию."
                )
            return {"ref": d.ref, "status": state, "kopecks": total}

    @app.get("/api/admin/agencies/quotes/{ref}")
    def load(req: Request, ref: Code):
        with storage.db() as c:
            staff_only(req, c)
            row = c.execute(
                "SELECT * FROM agency_quotes WHERE ref=?", (ref,)
            ).fetchone()
            if not row:
                raise HTTPException(404, "Смета не найдена.")
            return {
                "data": json.loads(row["data"]),
                "status": row["status"],
                "kopecks": row["total"],
            }

    @app.get("/api/admin/agencies/review/{delegation}")
    def queue(req: Request, delegation: Code):
        with storage.db() as c:
            staff_only(req, c)
            result = {"agreed": [], "disputed": [], "pending": []}
            for ref, state in c.execute(
                "SELECT ref,status FROM agency_quotes WHERE delegation=? ORDER BY ref",
                (delegation,),
            ):
                key = (
                    "agreed"
                    if state in ("approved", "confirmed")
                    else "disputed"
                    if state == "disputed"
                    else "pending"
                )
                result[key].append(ref)
            return result

    @app.post("/api/admin/agencies/review")
    def decide(req: Request, d: Review):
        with storage.db(True) as c:
            actor = staff_only(req, c)
            row = c.execute(
                "SELECT * FROM agency_quotes WHERE ref=?", (d.ref,)
            ).fetchone()
            if not row:
                raise HTTPException(404, "Смета не найдена.")
            if row["status"] == "confirmed":
                raise HTTPException(409, "Смета уже подтверждена.")
            quote = Quote.model_validate_json(row["data"])
            if d.action == "confirm":
                check_contract(c, quote)
                if row["status"] not in ("open", "approved"):
                    raise HTTPException(409, "Требуется повторное согласование.")
                state = "confirmed"
                c.execute(
                    "UPDATE agency_quotes SET status=?,confirmed=? WHERE ref=?",
                    (state, actor, d.ref),
                )
            else:
                owner = c.execute(
                    "SELECT actor FROM agency_terms WHERE agency=?", (row["agency"],)
                ).fetchone()[0]
                if actor != owner and row["total"] < quote.agreement.minimum * 100:
                    raise HTTPException(403, "Ожидается решение руководителя договора.")
                if actor == row["actor"]:
                    raise HTTPException(403, "Нужно решение другого сотрудника.")
                state = "approved" if d.action == "approve" else "disputed"
                c.execute(
                    "UPDATE agency_quotes SET status=?,reviewer=? WHERE ref=?",
                    (state, actor, d.ref),
                )
            return {"ref": d.ref, "status": state}

    @app.post("/api/admin/agencies/taxes")
    def record(req: Request, d: Taxes):
        with storage.db(True) as c:
            actor = staff_only(req, c)
            if not c.execute(
                "INSERT INTO tax_versions VALUES(?,?,?) ON CONFLICT(ref) DO NOTHING",
                (d.ref, actor, d.model_dump_json()),
            ).rowcount:
                raise HTTPException(409, "Эта версия уже зафиксирована. Измените код.")
            return {"ref": d.ref}

    @app.get("/api/admin/agencies/taxes/{ref}")
    def taxes(req: Request, ref: Code):
        with storage.db() as c:
            staff_only(req, c)
            row = c.execute(
                "SELECT data FROM tax_versions WHERE ref=?", (ref,)
            ).fetchone()
            if not row:
                raise HTTPException(404, "Нет такой версии расчёта.")
            return json.loads(row[0])

    @app.get("/api/admin/agencies/outcomes")
    def outcomes(req: Request):
        with storage.db() as c:
            staff_only(req, c)
            return dict(
                c.execute(
                    "SELECT reason,count(*) FROM selection_outcomes GROUP BY reason"
                )
            )
