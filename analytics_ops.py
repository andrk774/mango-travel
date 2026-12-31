"""Staff projections, price feed inspection and a read-only reconciliation queue."""

import json
import math
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import Field, ValidationError

import assistant_checks
import review_cases
import supply
from storage import db

Rule = Literal["unknown", "flexible", "limited", "strict"]
BANDS = ((7, "0–7"), (30, "8–30"), (90, "31–90"), (730, "91–730"))
MIN_SAMPLE = 10


def midnight(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())


def refund_projection(c):
    """Estimate remaining refunds from completed cohorts at the start of each risk window."""
    today = datetime.now(timezone.utc).date()
    cohorts = defaultdict(list)
    active = defaultdict(list)
    returned = defaultdict(list)
    for row in c.execute("""SELECT r.code,r.amount,s.stamp FROM refunds r
        JOIN refund_settled s ON s.ref=r.key WHERE r.status='succeeded'"""):
        returned[row[0]].append((row[1], row[2]))
    for (
        r
    ) in c.execute("""SELECT o.code,o.state,o.start,o.total,o.refunded,f.rule,f.paid_at
        FROM orders o LEFT JOIN forecast_terms f ON f.code=o.code WHERE o.paid=1 AND o.total>0"""):
        lead = (date.fromisoformat(r["start"]) - today).days
        rule = r["rule"] or "unknown"
        if lead >= 0 and r["state"] == "confirmed" and 0 <= r["refunded"] < r["total"]:
            band = next((label for days, label in BANDS if lead <= days), ">730")
            active[rule, band].append(r["total"] - r["refunded"])
        if (
            lead >= 0
            or r["state"] not in ("cancelled", "completed")
            or rule == "unknown"
            or not r["paid_at"]
        ):
            continue
        payments = returned[r["code"]]
        if (
            sum(value for value, _ in payments) != r["refunded"]
            or not 0 <= r["refunded"] <= r["total"]
        ):
            continue
        for days, band in BANDS:
            # Begin at payment if purchased during the same window.
            cutoff = max(midnight(r["start"]) - days * 86400, r["paid_at"])
            min_days = {7: 0, 30: 8, 90: 31, 730: 91}[days]
            if cutoff >= midnight(r["start"]) + (1 - min_days) * 86400:
                continue
            before = sum(v for v, stamp in payments if stamp < cutoff)
            if before < r["total"]:
                cohorts[rule, band].append(
                    Decimal(r["refunded"] - before) / (r["total"] - before)
                )
    rows = []
    for (rule, band), amounts in sorted(active.items()):
        sample = sorted(cohorts[rule, band])
        total = sum(amounts)
        low = high = None
        if len(sample) >= MIN_SAMPLE:
            low, high = (
                round(total * sample[math.ceil(p * len(sample)) - 1])
                for p in (0.1, 0.9)
            )
        rows.append(
            dict(
                rule=rule,
                band=band,
                total=total,
                orders=len(amounts),
                n=len(sample),
                low=low,
                high=high,
            )
        )
    return rows


class Scenario(supply.Exact):
    tour_id: int = Field(gt=0, le=2**63 - 1, strict=True)
    version: int = Field(gt=0, le=2**63 - 1, strict=True)
    unit: Decimal = Field(gt=0, le=10000000, max_digits=10, decimal_places=2)
    base_fx: Decimal = Field(gt=0, le=1000, max_digits=8, decimal_places=4)
    next_fx: Decimal = Field(gt=0, le=1000, max_digits=8, decimal_places=4)
    change: Decimal = Field(ge=-100, le=500, max_digits=5, decimal_places=2)


def margin(c, d):
    t = c.execute(
        "SELECT * FROM tours WHERE active=1 AND id=? AND version=?",
        (d.tour_id, d.version),
    ).fetchone()
    if not t or supply.stale(t, int(time.time())):
        raise HTTPException(
            409, "Обновите каталог и выберите тур с действующими ценами."
        )
    t = dict(t)
    t["rates"] = json.loads(t["rates"])
    used = supply.inventory(c)
    seats = sales = 0
    for day in json.loads(t["dates"]):
        if day < date.today().isoformat():
            continue
        rate = supply.rate(t, day)
        free = max(0, rate["capacity"] - used.get((t["id"], day), 0))
        seats += free
        sales += free * rate["price"]
    if not seats:
        raise HTTPException(409, "Свободных мест уже нет.")
    old = (seats * d.unit * d.base_fx).quantize(1, ROUND_HALF_UP)
    new = (seats * d.unit * d.next_fx * (1 + d.change / 100)).quantize(1, ROUND_HALF_UP)
    return dict(
        seats=seats,
        sales=sales,
        base=int(sales - old),
        scenario=int(sales - new),
        delta=int(old - new),
    )


def feed_preview(c, body, full=False):
    """A row is a supplier/product key. Never partially apply a bad snapshot."""
    raw = body.get("offers")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 500:
        raise HTTPException(422, "Ожидается от 1 до 500 строк offers.")
    try:
        header = supply.Feed.model_validate(
            {**body, "offers": [{"key": "check", "rates": {}}]}
        )
    except ValidationError as exc:
        raise HTTPException(
            422, "Проверьте валюту RUB и время формирования прайса."
        ) from exc
    now = int(time.time())
    fresh = now - supply.TTL < header.generated_at <= now + 60
    bound = supply.feed_catalog(c)
    parsed = []
    for item in raw:
        try:
            parsed.append(supply.Offer.model_validate(item))
        except ValidationError:
            parsed.append(None)
    counts = Counter(x.key for x in parsed if x)
    bad = unknown = matched = changed = 0
    faults = []
    changes = []
    alarms = []
    remap = []
    for i, x in enumerate(parsed, 1):
        issue = ""
        if not x:
            issue = "Проверьте код, даты, цены и количество мест"
        elif counts[x.key] > 1:
            issue = "Повтор кода"
        elif not fresh:
            issue = "Прайс просрочен или получен из будущего"
        elif x.key not in bound:
            unknown += 1
            remap.append({"row":i,"key":x.key})
            faults.append(dict(row=i, reason="Нет привязки, строка будет пропущена"))
            continue
        else:
            t = bound[x.key]
            if supply.conflicting_rate(t, header.generated_at, x):
                issue = "В каталоге другая или более свежая версия"
        if issue:
            faults.append(dict(row=i, reason=issue))
            bad += 1
            continue
        matched += 1
        for anomaly in supply.suspicious(t,header.generated_at,x):
            alarms.append({"key":x.key,"day":anomaly})
        old = {day: supply.rate(t, day) for day in json.loads(t["dates"])}
        new = {day: r.model_dump() for day, r in x.rates.items()}
        for day in sorted(old.keys() | new.keys()):
            if old.get(day) != new.get(day):
                changed += 1
                if full or len(changes) < 250:
                    changes.append(
                        dict(
                            key=x.key, day=day, before=old.get(day), after=new.get(day)
                        )
                    )
    missing = sorted(
        t["title"]
        for key, t in bound.items()
        if not header.partial and key not in counts and t["active"] and t["synced_at"]
    )
    ok = matched > 0 and not bad
    return dict(
        bad=bad,
        ignored=unknown,
        matched=matched,
        changed=changed,
        faults=faults,
        changes=changes,
        partial=header.partial,
        alarms=alarms,
        remap=remap,
        missing=missing,
        token=supply.feed_revision(bound, supply.Feed.model_validate(body))
        if ok
        else None,
    )


class Decision(supply.Exact):
    revision: int = Field(gt=0, le=2**63 - 1, strict=True)


def register(app, staff_only):
    @app.post("/api/admin/feed/preview")
    def preview(request: Request, d: dict, full: bool=False):
        with db() as c:
            staff_only(request, c)
            return feed_preview(c, d, full)

    @app.get("/api/admin/checks")
    def dashboard(request: Request):
        with db(True) as c:
            staff_only(request, c)
            # Flag unknown attempts after the normal API wait. This also covers
            # an application restart between creation and the provider response.
            c.execute("""INSERT OR IGNORE INTO review_dirty(code)
                SELECT code FROM refunds WHERE status='unknown' AND created<=unixepoch()-60""")
            review_cases.sync(c)
            return dict(
                refunds=refund_projection(c),
                review=review_cases.stats(c),
                minimum=MIN_SAMPLE,
                checks=assistant_checks.suite(),
            )

    @app.post("/api/admin/checks/margin")
    def simulate(request: Request, d: Scenario):
        with db() as c:
            staff_only(request, c)
            return margin(c, d)

    @app.post("/api/admin/checks/{item}/reopen")
    def recheck(request: Request, item: int, d: Decision):
        with db(True) as c:
            uid = staff_only(request, c)
            row = c.execute(
                """SELECT o.id,o.code FROM review_cases r JOIN orders o ON o.code=r.code
                WHERE r.id=? AND r.revision=? AND r.closed IS NOT NULL AND r.kind='policy'
                AND o.state='confirmed' AND o.start>=date('now')""",
                (str(item), d.revision),
            ).fetchone()
            if (
                not row
                or not c.execute(
                    """UPDATE compare_policies SET status='pending'
                    WHERE order_id=? AND status='issued'""",
                    (row[0],),
                ).rowcount
            ):
                raise HTTPException(409, "Перепроверка недоступна. Обновите очередь.")
            c.execute(
                """INSERT INTO activity(code,actor,stamp,detail)
                  VALUES(?,?,unixepoch(),'Повторная проверка учебного полиса')""",
                (row[1], uid),
            )
        return {"ok": True}

    @app.post("/api/admin/checks/{item}/decision")
    def decide(request: Request, item: int, d: Decision):
        with db(True) as c:
            uid = staff_only(request, c)
            stamp = int(time.time())
            case = c.execute(
                """UPDATE review_cases SET decided=?,first_decision=COALESCE(first_decision,?),
                revision=revision+1 WHERE id=? AND revision=? AND closed IS NULL AND decided IS NULL RETURNING code,kind""",
                (stamp, stamp, str(item), d.revision),
            ).fetchone()
            if not case:
                raise HTTPException(409, "Случай уже изменился. Обновите очередь.")
            label = "возврат" if case["kind"] == "refund" else "полис"
            c.execute(
                "INSERT INTO activity(code,actor,stamp,detail) VALUES(?,?,?,?)",
                (
                    case["code"],
                    uid,
                    stamp,
                    "Направлено на дополнительную сверку • " + label,
                ),
            )
        return {"ok": True}
