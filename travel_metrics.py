"""Aggregate product diagnostics for the Travel staff panel.

Client observations are not billing records. Revenue is reconstructed solely
from orders. Neither contact data nor search strings belong in these tables.
"""

import hashlib
import re
import time
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

RETENTION = 90 * 86400
MONTH = r"^20[0-9]{2}-(0[1-9]|1[0-2])$"
SCHEMA = """
CREATE TABLE IF NOT EXISTS compare_issues(
 journey TEXT NOT NULL,tour_id INTEGER NOT NULL,issue TEXT NOT NULL,
 PRIMARY KEY(journey,tour_id,issue),
 FOREIGN KEY(journey,tour_id) REFERENCES compare_visits ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS compare_forms(
 journey TEXT NOT NULL,tour_id INTEGER NOT NULL,form TEXT NOT NULL,
 changed INTEGER NOT NULL,agreed INTEGER NOT NULL,declined INTEGER NOT NULL,
 exited INTEGER NOT NULL,booked INTEGER NOT NULL,
 PRIMARY KEY(journey,tour_id,form),
 FOREIGN KEY(journey,tour_id) REFERENCES compare_visits ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS compare_quotes(
 seq INTEGER PRIMARY KEY AUTOINCREMENT, stamp INTEGER NOT NULL,
 fingerprint TEXT UNIQUE, expires INTEGER,
 seen INTEGER NOT NULL DEFAULT 0, chosen INTEGER NOT NULL DEFAULT 0, saved INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS compare_quote_stamp ON compare_quotes(stamp);
CREATE TABLE IF NOT EXISTS compare_empty(
 journey TEXT NOT NULL,month TEXT NOT NULL,budget TEXT NOT NULL,party TEXT NOT NULL,stamp INTEGER NOT NULL,
 PRIMARY KEY(journey,month,budget,party));
CREATE INDEX IF NOT EXISTS compare_empty_stamp ON compare_empty(stamp);
CREATE TABLE IF NOT EXISTS empty_dates(
 event TEXT PRIMARY KEY, departure TEXT NOT NULL, people INTEGER NOT NULL, children INTEGER NOT NULL,
 rooms INTEGER NOT NULL, stamp INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS empty_dates_stamp ON empty_dates(stamp);
CREATE TABLE IF NOT EXISTS compare_plans(
 month TEXT PRIMARY KEY, trips INTEGER NOT NULL, average INTEGER NOT NULL, refunds INTEGER NOT NULL,
 revision INTEGER NOT NULL);
"""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class EmptySearch(Strict):
    journey: str = Field(pattern=r"^[0-9a-f]{32}$")
    month: str = Field(pattern=r"^(any|20[0-9]{2}-(0[1-9]|1[0-2]))$")
    budget: Literal["any", "low", "mid", "high", "premium"]
    party: Literal["2", "3-4", "5-8", "9-12"]
    start:str=Field(default="",max_length=10)
    people:int=Field(default=0,ge=0,le=12)
    children:int=Field(default=0,ge=0,le=11)
    consent:bool=False
    rooms:bool=False

    @model_validator(mode="after")
    def validate_counts(self):
        if any([self.people,self.children,self.rooms,self.start,self.consent]):
            band="2" if self.people==2 else "3-4" if self.people<=4 else "5-8" if self.people<=8 else "9-12"
            if not(self.consent and self.people>=2 and self.people>self.children and band==self.party and
                   date.fromisoformat(self.start).isoformat()==self.start and self.start[:7]==self.month and
                   (not self.rooms or self.children)):
                raise ValueError()
        return self


class InsuranceStep(Strict):
    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    stage: Literal["seen", "chosen"]


class Plan(Strict):
    month: str = Field(pattern=MONTH)
    trips: int = Field(ge=0, le=1_000_000)
    average: int = Field(ge=0, le=120_000_000)
    refunds: int = Field(ge=0, le=120_000_000_000_000)
    revision: int = Field(ge=0, le=2_147_483_647)

    @model_validator(mode="after")
    def within_plan(self):
        if self.refunds > self.trips * self.average or (
            self.trips and not self.average
        ):
            raise ValueError("Проверьте стоимость и возвраты в плане.")
        return self


def save_plan(c, plan):
    # Only create at revision zero and only update the version shown in this tab.
    args = (plan.trips, plan.average, plan.refunds, plan.month)
    if plan.revision:
        changed = c.execute(
            """UPDATE compare_plans SET trips=?,average=?,refunds=?,revision=revision+1
          WHERE month=? AND revision=?""",
            (*args, plan.revision),
        )
    else:
        changed = c.execute(
            """INSERT OR IGNORE INTO compare_plans(trips,average,refunds,month,revision)
        VALUES (?,?,?,?,1)""",
            args,
        )
    if not changed.rowcount:
        raise HTTPException(409, "План уже изменён. Обновите отчёт.")


def observe(c, v, event):
    if event in ("invalid_date", "capacity", "price_display"):
        c.execute(
            "INSERT OR IGNORE INTO compare_issues VALUES(?,?,?)",
            (v.journey, v.tour_id, event),
        )
    if v.form is None:
        return
    c.execute(
        """INSERT INTO compare_forms VALUES(?,?,?,?,?,?,?,?)
    ON CONFLICT(journey,tour_id,form) DO UPDATE SET
      changed=MAX(changed,excluded.changed),agreed=MAX(agreed,excluded.agreed),
      declined=MAX(declined,excluded.declined),exited=MAX(exited,excluded.exited),
      booked=MAX(booked,excluded.booked)""",
        (
            v.journey,
            v.tour_id,
            v.form,
            int(
                event in ("price_seen", "price_agreed", "price_declined")
                or (event == "booked" and v.previous != v.accepted)
            ),
            int(
                event == "price_agreed"
                or (event == "booked" and v.previous != v.accepted)
            ),
            int(event == "price_declined"),
            int(event == "exit"),
            int(event == "booked"),
        ),
    )


def empty(c, d):
    now = int(time.time())
    c.execute("DELETE FROM compare_empty WHERE stamp < ?", (now - RETENTION,))
    c.execute("DELETE FROM empty_dates WHERE stamp < ?", (now - RETENTION,))
    if d.consent:
        event=hashlib.sha256(f"{d.journey}/{d.start}/{d.people}/{d.children}".encode()).hexdigest()
        c.execute("INSERT OR IGNORE INTO empty_dates VALUES(?,?,?,?,?,?)",(event,d.start,d.people,d.children,d.rooms,now))
    c.execute(
        "INSERT OR IGNORE INTO compare_empty VALUES(?,?,?,?,?)",
        (d.journey, d.month, d.budget, d.party, now),
    )


def requested(c):
    now = int(time.time())
    c.execute("DELETE FROM compare_quotes WHERE stamp < ?", (now - RETENTION,))
    return c.execute("INSERT INTO compare_quotes(stamp) VALUES(?)", (now,)).lastrowid


def fingerprint(quote_id):
    return hashlib.sha256(quote_id.encode()).hexdigest()


def received(c, seq, result):
    c.execute(
        "UPDATE OR IGNORE compare_quotes SET fingerprint=?,expires=? WHERE seq=?",
        (fingerprint(result.id), result.expires, seq),
    )


def viewed(c, d):
    # A selection is itself evidence the option was visible. A booking made
    # outside the UI is not, so saved is deliberately a separate signal.
    c.execute(
        """UPDATE compare_quotes SET seen=1,chosen=MAX(chosen,?)
              WHERE fingerprint=? AND expires>?""",
        (int(d.stage == "chosen"), fingerprint(d.id), int(time.time())),
    )


def saved(c, quote_id):
    c.execute(
        "UPDATE compare_quotes SET saved=1 WHERE fingerprint=?",
        (fingerprint(quote_id),),
    )


def demand(c, today):
    """Rolling origin on completed UTC weeks. Skip the partly observed first week."""
    monday = today - timedelta(days=today.weekday())
    end = int(datetime.combine(monday, datetime.min.time(), UTC).timestamp())
    series = defaultdict(dict)
    for row in c.execute(
        """SELECT route, date(created,'unixepoch','weekday 0','-6 days') AS week,
          count(*) AS n FROM orders WHERE created < ? GROUP BY route,week ORDER BY route,week""",
        (end,),
    ):
        if row["week"]:
            series[row["route"]][date.fromisoformat(row["week"])] = row["n"]
    output = []
    for route, points in series.items():
        n = (monday - min(points)).days // 7 - 1
        if n < 5:
            output.append({"route": route, "weeks": 0})
            continue
        # Use year-on-year only when historical weeks exist for scoring it.
        seasonal = n >= 53
        lookback = 52 if seasonal else 4
        history = [
            points.get(monday - timedelta(weeks=k), 0)
            for k in range(min(n, lookback + 12), 0, -1)
        ]
        errors = [[], []]
        for i in range(lookback, len(history) + 1):
            baseline = (sum(history[i - 4 : i]) + 2) // 4
            # A recent fortnight against the previous fortnight, with dampening.
            forecast = (
                history[i - 52]
                if seasonal
                else max(
                    0,
                    (3 * sum(history[i - 2 : i]) - sum(history[i - 4 : i - 2]) + 2)
                    // 4,
                )
            )
            if i < len(history):
                for scores, prediction in zip(
                    errors, (baseline, forecast), strict=True
                ):
                    scores.append(abs(prediction - history[i]))
        output.append(
            {
                "route": route,
                "weeks": len(errors[0]),
                "seasonal": seasonal,
                "mae": [round(sum(e) / len(e), 2) for e in errors],
                "next": [baseline, forecast],
            }
        )
    return {"week": monday.isoformat(), "rows": output}


def finance(c, month):
    # Never join refunds directly to gross volume. Each paid order contributes
    # once, and settled refunds are a separate reconciliation against its ledger.
    if not re.fullmatch(MONTH, month):
        raise HTTPException(422, "Проверьте месяц.")
    y, m = map(int, month.split("-"))
    start = int(datetime(y, m, 1, tzinfo=UTC).timestamp())
    end = int(datetime(y + m // 12, m % 12 + 1, 1, tzinfo=UTC).timestamp())
    groups = {}
    rows = c.execute(
        """SELECT COALESCE(v.source,'unattributed') AS source,
          o.id,o.total,o.refunded,r.amount FROM orders o
          LEFT JOIN compare_orders co ON co.order_id=o.id
          LEFT JOIN compare_visits v ON v.journey=co.journey AND v.tour_id=co.tour_id
          LEFT JOIN refunds r ON r.code=o.code AND r.status='succeeded'
          WHERE o.paid=1 AND o.created>=? AND o.created<? ORDER BY o.id,r.created,r.rowid""",
        (start, end),
    )
    gross = returned = count = 0
    previous = None
    for row in rows:
        if previous != row["id"]:
            previous = row["id"]
            group = groups.setdefault(
                row["source"], {"gross": 0, "returned": 0, "payments": []}
            )
            refunds = []
            group["payments"].append(
                {
                    "amount": row["total"],
                    "refunded": row["refunded"],
                    "refunds": refunds,
                }
            )
            group["gross"] += row["total"]
            group["returned"] += row["refunded"]
            count += 1
            gross += row["total"]
            returned += row["refunded"]
        if row["amount"] is not None:
            refunds.append(row["amount"])
    plan = c.execute("SELECT * FROM compare_plans WHERE month=?", (month,)).fetchone()
    result = {
        "month": month,
        "sources": groups,
        "gross": gross,
        "refunds": returned,
        "count": count,
        "net": gross - returned,
        "plan": dict(plan) if plan else None,
    }
    if plan:
        # Exact integer decomposition even when the mean is a recurring decimal.
        result["effects"] = {
            "volume": (count - plan["trips"]) * plan["average"],
            "average": gross - count * plan["average"],
            "refunds": plan["refunds"] - returned,
        }
        result["target"] = plan["trips"] * plan["average"] - plan["refunds"]
    return result


def report(c, month):
    since = int(time.time()) - RETENTION
    quotes = dict(
        c.execute(
            """SELECT count(*) AS requested,count(fingerprint) AS received,
        COALESCE(sum(seen),0) AS seen,COALESCE(sum(chosen),0) AS chosen,
        COALESCE(sum(chosen AND saved),0) AS completed,COALESCE(sum(saved),0) AS saved
        FROM compare_quotes WHERE stamp>=?""",
            (since,),
        ).fetchone()
    )
    variants = [
        dict(r)
        for r in c.execute(
            """SELECT v.variant,count(*) AS opened,
        SUM(EXISTS(SELECT 1 FROM compare_issues i WHERE i.journey=v.journey AND i.tour_id=v.tour_id AND i.issue='invalid_date')) AS invalid_date,
        SUM(EXISTS(SELECT 1 FROM compare_issues i WHERE i.journey=v.journey AND i.tour_id=v.tour_id AND i.issue='capacity')) AS capacity,
        SUM(EXISTS(SELECT 1 FROM compare_forms f WHERE f.journey=v.journey AND f.tour_id=v.tour_id AND f.exited AND NOT f.booked AND NOT f.declined)) AS exits
        FROM compare_visits v WHERE opened=1 AND stamp>=? GROUP BY v.variant ORDER BY v.variant""",
            (since,),
        )
    ]
    badges = dict(
        c.execute(
            """SELECT COUNT(*) AS seen,
     COUNT(CASE WHEN EXISTS(SELECT 1 FROM compare_orders o WHERE o.journey=i.journey AND o.tour_id=i.tour_id AND o.previous!=o.accepted) THEN 1 END) AS booked
     FROM compare_issues i JOIN compare_visits USING(journey,tour_id)
     WHERE issue='price_display' AND stamp>=?""",
            (since,),
        ).fetchone()
    )
    prices = [
        dict(r)
        for r in c.execute(
            """SELECT changed,count(*) AS started,
       SUM(booked) AS booked, SUM(NOT booked AND declined) AS declined,
       SUM(NOT booked AND NOT declined AND agreed) AS agreed,
       SUM(NOT booked AND NOT declined AND NOT agreed) AS unanswered,
       SUM(NOT booked AND NOT declined AND exited) AS exits
       FROM compare_forms JOIN compare_visits USING(journey,tour_id)
       WHERE stamp>=? GROUP BY changed ORDER BY changed""",
            (since,),
        )
    ]
    searches = [
        dict(r)
        for r in c.execute(
            """SELECT month,budget,party,count(*) AS n FROM compare_empty
           WHERE stamp>=? GROUP BY month,party,budget ORDER BY n DESC,month,party,budget LIMIT 100""",
            (since,),
        )
    ]
    today = datetime.now(UTC).date()
    return {
        "badges": badges,
        "quotes": quotes,
        "variants": variants,
        "prices": prices,
        "searches": searches,
        "dates":[dict(r) for r in c.execute("""SELECT departure,people,children,sum(rooms) AS shortage,count(*) AS n FROM empty_dates
            WHERE stamp>=? GROUP BY departure,people,children ORDER BY n DESC,departure LIMIT 100""",(since,))],
        "demand": demand(c, today),
        "finance": finance(c, month or today.strftime("%Y-%m")),
    }
