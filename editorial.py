"""Local publication rules. No scraping or disclosure of reader identities."""

import json
from datetime import date

from fastapi import Request, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from storage import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS tour_region(
 tour INTEGER PRIMARY KEY REFERENCES tours, region TEXT NOT NULL,district TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS editorial_event(
 title TEXT PRIMARY KEY, first TEXT NOT NULL, last TEXT NOT NULL, cancelled INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS editorial_name(
 alias TEXT PRIMARY KEY, preferred TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS editorial_report(
 id INTEGER PRIMARY KEY,tour INTEGER NOT NULL REFERENCES tours,version INTEGER NOT NULL,
 excerpt TEXT NOT NULL, note TEXT NOT NULL, UNIQUE(tour,version,excerpt,note));
"""
FIELDS = ("title", "description", "program", "includes")


def save_place(c, tid, d):
    if "region" in d.model_fields_set or "district" in d.model_fields_set:
        c.execute(
            "INSERT OR REPLACE INTO tour_region VALUES(?,?,?)",
            (tid, d.region, d.district),
        )


def calendar(c):
    return [dict(r) for r in c.execute("SELECT * FROM editorial_event ORDER BY title")]


def mentions(t):
    return "\n".join(t[k] for k in FIELDS).casefold()


def permitted(t, events, days):
    if not events:
        return days
    text = mentions(t)
    rules = [r for r in events if r["title"] in text]
    return [
        day
        for day in days
        if all(not r["cancelled"] and r["first"] <= day <= r["last"] for r in rules)
    ]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Event(Input):
    title: str = Field(min_length=5, max_length=100)
    first: date
    last: date
    cancelled: StrictBool


class Name(Input):
    alias: str = Field(min_length=2, max_length=80)
    preferred: str = Field(min_length=2, max_length=80)


class Report(Input):
    version: int = Field(strict=True, ge=0, le=2**31 - 1)
    excerpt: str = Field(min_length=3, max_length=320)
    note: str = Field(min_length=3, max_length=200)


def register(app, staff_only, session, get, limit):
    @app.get("/api/admin/editorial")
    def review(request: Request):
        with db() as c:
            staff_only(request, c)
            events = calendar(c)
            names = [
                dict(r)
                for r in c.execute("SELECT * FROM editorial_name ORDER BY alias")
            ]
            issues = []
            for t in c.execute("SELECT * FROM tours WHERE active"):
                days = [
                    d for d in json.loads(t["dates"]) if d >= date.today().isoformat()
                ]
                text = mentions(t)
                for e in events:
                    if e["title"] in text and (
                        e["cancelled"]
                        or e["last"] < date.today().isoformat()
                        or permitted(t, [e], days) != days
                    ):
                        issues.append(
                            {
                                "tour": t["id"],
                                "title": t["title"],
                                "rule": e["title"],
                                "cancelled": e["cancelled"],
                            }
                        )
            return {
                "issues": issues,
                "events": events,
                "names": names,
                "reports": [
                    dict(r)
                    for r in c.execute(
                        "SELECT * FROM editorial_report ORDER BY id DESC"
                    )
                ],
            }

    @app.post("/api/admin/editorial/event")
    def save_event(d: Event, request: Request):
        with db(True) as c:
            staff_only(request, c)
            if d.first > d.last:
                raise HTTPException(422, "Проверьте календарный интервал.")
            c.execute(
                "INSERT OR REPLACE INTO editorial_event VALUES(?,?,?,?)",
                (
                    d.title.casefold(),
                    d.first.isoformat(),
                    d.last.isoformat(),
                    d.cancelled,
                ),
            )
            return {"ok": True}

    @app.post("/api/admin/editorial/name")
    def save_name(d: Name, request: Request):
        with db(True) as c:
            staff_only(request, c)
            if d.alias.casefold() == d.preferred.casefold():
                raise HTTPException(422, "Выберите отличающийся вариант написания.")
            c.execute(
                "INSERT OR REPLACE INTO editorial_name VALUES(?,?)",
                (d.alias.casefold(), d.preferred),
            )
            return {"ok": True}

    @app.post("/api/tours/{tid}/report")
    def report(tid: int, d: Report, request: Request):
        limit(request, "tour_correction", 10, 60)
        with db(True) as c:
            if session(request, c)["role"] != "client":
                raise HTTPException(403, "Войдите как турист.")
            t = get(c, "SELECT * FROM tours WHERE id=? AND active", tid)
            if t["version"] != d.version or not any(d.excerpt in t[k] for k in FIELDS):
                raise HTTPException(
                    409, "Проверьте фрагмент и текущую версию карточки."
                )
            c.execute(
                "INSERT OR IGNORE INTO editorial_report(tour,version,excerpt,note) VALUES(?,?,?,?)",
                (tid, d.version, d.excerpt, d.note),
            )
            return {"ok": True}
