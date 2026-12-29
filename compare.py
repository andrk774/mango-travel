"""Mango Compare. Pseudonymous trip funnels and optional demo insurance quotes."""

import json
import os
import re
import time
from datetime import date, timedelta
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    ValidationError,
    model_validator,
)

import travel_metrics

SCHEMA = (
    travel_metrics.SCHEMA
    + """
CREATE TABLE IF NOT EXISTS compare_visits (
 journey TEXT NOT NULL, tour_id INTEGER NOT NULL REFERENCES tours(id),
 source TEXT NOT NULL, variant TEXT NOT NULL, stamp INTEGER NOT NULL,
 opened INTEGER NOT NULL, bad_date INTEGER NOT NULL,
 PRIMARY KEY(journey,tour_id));
CREATE INDEX IF NOT EXISTS compare_expiry ON compare_visits(stamp);
CREATE TABLE IF NOT EXISTS compare_dates (
 journey TEXT NOT NULL, tour_id INTEGER NOT NULL, start TEXT NOT NULL,
 PRIMARY KEY(journey, tour_id, start),
 FOREIGN KEY(journey, tour_id) REFERENCES compare_visits(journey,tour_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS compare_orders (
 order_id INTEGER PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE,
 journey TEXT NOT NULL, tour_id INTEGER NOT NULL, previous INTEGER, accepted INTEGER,
 FOREIGN KEY(journey, tour_id) REFERENCES compare_visits(journey,tour_id));
CREATE INDEX IF NOT EXISTS compare_by_visit ON compare_orders(journey,tour_id);
CREATE TABLE IF NOT EXISTS compare_policies (
 order_id INTEGER PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE,
 quote_id TEXT UNIQUE NOT NULL, provider TEXT NOT NULL, title TEXT NOT NULL,
 amount INTEGER NOT NULL, expires INTEGER NOT NULL, version TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending', consent_at INTEGER NOT NULL);
"""
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Visit(Strict):
    journey: str = Field(pattern="^[a-f0-9]{32}$")
    tour_id: int = Field(ge=1, le=2147483647)
    source: str = Field(
        default="direct",
        pattern="^(direct|email|telegram|social|agency|search|other|[1-9][0-9]{0,17})$",
    )

    @property
    def variant(self):
        return "calendar" if int(self.journey[-1], 16) % 2 else "list"


class Event(Visit):
    event: Literal[
        "view",
        "click",
        "error",
        "invalid_date",
        "capacity",
        "price_display",
        "start_form",
        "price_seen",
        "price_agreed",
        "price_declined",
        "exit",
    ]
    start: date | None = None
    form: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")

    @model_validator(mode="after")
    def bind_form(self):
        required = self.event in (
            "start_form",
            "price_seen",
            "price_agreed",
            "price_declined",
            "exit",
        )
        if required != bool(self.form):
            raise ValueError("Проверьте номер формы.")
        return self


class Selection(Visit):
    form: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    previous: int = Field(ge=1, le=120000000, strict=True)
    accepted: int = Field(ge=1, le=120000000, strict=True)
    agree: StrictBool = False


def record(c, visit, event, stamp, start=None):
    # One observation per tab journey and tour, regardless of retries or delivery order.
    source = visit.source
    # Don't assign revenue to an invented or inactive campaign number.
    if source.isdigit():
        row = c.execute(
            """SELECT 1 FROM tour_campaigns p JOIN tours t ON t.id=p.tour_id
                            WHERE p.id=? AND p.tour_id=? AND p.closed_at IS NULL AND p.until_day>=?
                            AND p.tour_version=t.version AND t.active=1""",
            (source, visit.tour_id, date.today().isoformat()),
        ).fetchone()
        if not row:
            source = "other"
    c.execute(
        """INSERT INTO compare_visits VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(journey,tour_id) DO UPDATE SET
        opened=MAX(opened,excluded.opened),bad_date=MAX(bad_date,excluded.bad_date),
        stamp=MAX(stamp,excluded.stamp)""",
        (
            visit.journey,
            visit.tour_id,
            source,
            visit.variant,
            stamp,
            int(event != "view"),
            int(event in ("error", "invalid_date", "capacity")),
        ),
    )
    if start:
        c.execute(
            "INSERT OR IGNORE INTO compare_dates VALUES(?,?,?)",
            (visit.journey, visit.tour_id, start.isoformat()),
        )


def track(c, events):
    stamp = int(time.time())
    c.execute(
        """DELETE FROM compare_visits WHERE stamp < ? AND NOT EXISTS (
            SELECT 1 FROM compare_orders o WHERE o.journey=compare_visits.journey
            AND o.tour_id=compare_visits.tour_id)""",
        (stamp - 90 * 86400,),
    )
    ids = tuple({event.tour_id for event in events})
    active = {
        r[0]: r[1]
        for r in c.execute(
            "SELECT id,dates FROM tours WHERE active=1 AND id IN ("
            + ",".join("?" for _ in ids)
            + ")",
            ids,
        )
    }
    for event in events:
        if event.tour_id in active:
            start = event.start
            if start and (
                event.event == "view"
                or start.isoformat() not in json.loads(active[event.tour_id])
            ):
                start = None
            record(c, event, event.event, stamp, start)
            travel_metrics.observe(c, event, event.event)


def report(c):
    # Aggregate money per visit before linking it to impressions.
    per_visit = """
    WITH amounts AS (
        SELECT v.journey,v.tour_id, COUNT(*) AS orders,
        SUM(o.state IN ('confirmed','completed')) AS confirmed,
        SUM(o.paid=1) AS paid, SUM(CASE WHEN o.paid=1 THEN o.total-o.refunded ELSE 0 END) AS net
        FROM compare_orders v JOIN orders o ON o.id=v.order_id GROUP BY v.journey,v.tour_id
    ) SELECT COUNT(*) AS views, SUM(v.opened) AS clicks, SUM(v.bad_date) AS errors,
        SUM(COALESCE(a.orders,0)>0) AS converted, SUM(COALESCE(a.confirmed,0)>0) AS accepted,
        COALESCE(SUM(a.orders),0) AS orders, COALESCE(SUM(a.confirmed),0) AS confirmed,
        COALESCE(SUM(a.paid),0) AS paid, COALESCE(SUM(a.net),0) AS net, """
    split = """ FROM compare_visits v JOIN tours t ON t.id=v.tour_id
        LEFT JOIN amounts a ON v.journey=a.journey AND v.tour_id=a.tour_id GROUP BY """
    return {
        "dates": [
            dict(r)
            for r in c.execute("""
                WITH orders_by_day AS (
                    SELECT v.journey,v.tour_id,o.start,COUNT(*) AS orders,
                    SUM(o.state IN ('confirmed','completed')) AS confirmed
                    FROM compare_orders v JOIN orders o ON o.id=v.order_id
                    GROUP BY v.journey,v.tour_id,o.start
                )
                SELECT t.title,d.tour_id,d.start,COUNT(*) AS views,
                       COALESCE(SUM(b.orders),0) AS orders,COALESCE(SUM(b.confirmed),0) AS confirmed
                FROM compare_dates d JOIN tours t ON t.id=d.tour_id
                LEFT JOIN orders_by_day b ON d.journey=b.journey AND d.tour_id=b.tour_id AND d.start=b.start
                GROUP BY d.tour_id,d.start ORDER BY d.start DESC,d.tour_id
            """)
        ],
        "variants": [
            dict(r) for r in c.execute(per_visit + "v.variant" + split + "v.variant")
        ],
        "sources": [
            dict(r)
            for r in c.execute(
                per_visit
                + "v.source,v.tour_id,t.title"
                + split
                + "v.source,v.tour_id ORDER BY views DESC"
            )
        ],
    }


class Quote(Strict):
    tour_id: int = Field(ge=1, le=2147483647)
    version: int = Field(ge=1)
    start: date
    people: int = Field(ge=1, le=12, strict=True)
    ages: list[Annotated[int, Field(ge=0, le=17, strict=True)]] = Field(
        default_factory=list, max_length=11
    )
    consent: StrictBool


class Identity(Strict):
    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    version: str = Field(min_length=1, max_length=128)


class Policy(Identity):
    provider: str = Field(min_length=1, max_length=100)
    price: int = Field(ge=1, strict=True, le=100000000)
    consent: StrictBool


class Offer(Strict):
    provider: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=200)
    price: int = Field(ge=1, strict=True, le=100000000)
    coverage: int = Field(gt=0, strict=True)
    deductible: int = Field(ge=0, strict=True)
    note: str = Field(max_length=1500)


class Estimate(Identity):
    expires: int = Field(gt=0, strict=True, le=253402300799)
    offers: list[Offer] = Field(min_length=1, max_length=30)


class Checked(Identity):
    expires: int = Field(gt=0, strict=True, le=253402300799)
    offer: Offer


def settings(demo):
    raw = os.getenv("MANGO_COMPARE_URL", "").rstrip("/")
    secret = os.getenv("MANGO_COMPARE_TOKEN", "")
    if not demo or not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", secret):
        return None
    try:
        u = urlsplit(raw)
        if (
            not u.hostname
            or u.username is not None
            or u.password is not None
            or u.path
            or u.query
            or u.fragment
            or "\\" in raw
            or any(c.isspace() for c in raw)
        ):
            return None
        local = (u.hostname in {"localhost", "127.0.0.1"} and u.port) or (
            u.hostname == "mango-bank" and u.port == 8470
        )
        if u.port == 0:
            return None
        if u.scheme == "https" or (u.scheme == "http" and local):
            return raw, secret
    except ValueError:
        pass
    return None


def request_bank(demo, trip, policy=None):
    config = settings(demo)
    if not config:
        raise HTTPException(503, "Учебное страхование не подключено.")
    origin, secret = config
    url = origin + "/api/compare/travel/" + ("check" if policy else "quote")
    if policy:
        trip = {**trip, **policy.model_dump(exclude={"consent"})}
    try:
        r = httpx.post(
            url,
            headers={"X-Mango": "1", "Authorization": "Bearer " + secret},
            json=trip,
            timeout=5,
            follow_redirects=False,
            trust_env=False,
        )
        if r.status_code == 409:
            raise HTTPException(409, "Условия страховки изменились. Повторите расчёт.")
        r.raise_for_status()
        result = (Checked if policy else Estimate).model_validate_json(r.content)
    except (httpx.HTTPError, ValidationError, ValueError):
        raise HTTPException(
            503,
            "Mango Compare временно недоступен. Повторите позже или продолжите без страховки.",
        ) from None
    if result.expires <= int(time.time()) or (
        policy
        and (
            result.id != policy.id
            or result.version != policy.version
            or result.offer.provider != policy.provider
            or result.offer.price != policy.price
        )
    ):
        raise HTTPException(409, "Расчёт страховки устарел. Повторите расчёт.")
    return result


def insurance(demo, tour, d, policy=None):
    if not (policy.consent if policy else d.consent):
        raise HTTPException(
            400, "Подтвердите передачу параметров поездки в Mango Compare."
        )
    if len(d.ages) >= d.people or any(not 0 <= a <= 17 for a in d.ages):
        raise HTTPException(400, "Проверьте состав группы.")
    if not date.today() <= d.start <= date.today() + timedelta(days=730):
        raise HTTPException(400, "Сравнение страховок доступно на ближайшие 730 дней.")
    return request_bank(
        demo,
        {
            "country": tour["country"],
            "start": d.start.isoformat(),
            "nights": tour["nights"],
            "adults": d.people - len(d.ages),
            "ages": d.ages,
        },
        policy,
    )


def same(c, order_id, d):
    purchase = c.execute(
        "SELECT previous,accepted FROM compare_orders WHERE order_id=?", (order_id,)
    ).fetchone()
    if bool(purchase) != bool(d.comparison):
        return False
    v = d.comparison
    if purchase and (
        v.tour_id != d.tour_id
        or tuple(purchase) != (v.previous, v.accepted)
        or (v.previous != v.accepted and not v.agree)
    ):
        return False
    old = c.execute(
        "SELECT quote_id,version,provider,amount FROM compare_policies WHERE order_id=?",
        (order_id,),
    ).fetchone()
    if not d.policy:
        return old is None
    return bool(
        d.policy.consent
        and old
        and tuple(old)
        == (d.policy.id, d.policy.version, d.policy.provider, d.policy.price)
    )


def save(c, order_id, d, checked, stamp):
    if d.comparison:
        v = d.comparison
        record(c, v, "click", stamp, d.start)
        travel_metrics.observe(c, v, "booked")
        c.execute(
            "INSERT INTO compare_orders VALUES(?,?,?,?,?)",
            (order_id, v.journey, d.tour_id, v.previous, v.accepted),
        )
    if checked:
        if (
            checked.expires <= stamp
            or c.execute(
                "SELECT 1 FROM compare_policies WHERE quote_id=?", (checked.id,)
            ).fetchone()
        ):
            raise HTTPException(
                409, "Расчёт страховки истёк или уже выбран. Запросите новый расчёт."
            )
        travel_metrics.saved(c, checked.id)
        c.execute(
            """INSERT INTO compare_policies(order_id,quote_id,provider,title,amount,expires,version,consent_at)
                      VALUES(?,?,?,?,?,?,?,?)""",
            (
                order_id,
                checked.id,
                checked.offer.provider,
                checked.offer.title,
                checked.offer.price,
                checked.expires,
                checked.version,
                stamp,
            ),
        )


def policy_summary(c, code):
    policy = c.execute(
        """SELECT p.title,p.provider,p.amount,p.status,p.version FROM compare_policies p
                           JOIN orders o ON o.id=p.order_id WHERE o.code=?""",
        (code,),
    ).fetchone()
    return dict(policy) if policy else None
