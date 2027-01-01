"""Rates in whole RUB per person, availability is a total allotment per departure."""

import hashlib
import json
import os
import time
from datetime import date
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from storage import DEMO, db

TTL = max(60, int(os.getenv("FEED_TTL", "3600")))
HOLD_MIN = max(1, min(120, int(os.getenv("HOLD_MINUTES", "20"))))


class Exact(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )


class Rate(Exact):
    price: int = Field(gt=0, le=10000000, strict=True)
    capacity: int = Field(ge=0, le=1000, strict=True)


class Point(Exact):
    label: str = Field(min_length=1, max_length=90)
    lat: float = Field(ge=-90, le=90, strict=True)
    lon: float = Field(ge=-180, le=180, strict=True)


def distinct_dates(rates):
    # Exact strips whitespace from dictionary keys during validation.
    if isinstance(rates, dict):
        originals = {}
        for raw in rates:
            if isinstance(raw, str):
                day = raw.strip()
                if day in originals:
                    raise ValueError(f"Повтор даты {originals[day]!r} и {raw!r}")
                originals[day] = raw
    return rates


class Surcharges(Exact):
    version: int = Field(strict=True, gt=0)
    amounts: dict[str, Annotated[int, Field(strict=True, ge=0, le=10000000)]] = Field(
        max_length=150
    )

    _distinct = field_validator("amounts", mode="before")(distinct_dates)


class Offer(Exact):
    country: str | None = Field(default=None, min_length=2, max_length=60)
    unit: Literal["person", "room", "night"] = "person"
    nights: int | None = Field(default=None, strict=True, ge=1, le=90)
    occupancy: int | None = Field(default=None, strict=True, ge=1, le=12)
    package_version: int | None = Field(default=None, strict=True, gt=0)
    mandatory: Surcharges | None = None
    key: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,96}$")
    rates: dict[str, Rate] = Field(max_length=150)

    _distinct = field_validator("rates", mode="before")(distinct_dates)

    @field_validator("rates")
    @classmethod
    def checked(cls, rates):
        if any(date.fromisoformat(d).isoformat() != d for d in rates):
            raise ValueError("Invalid departure")
        return rates

    @model_validator(mode="after")
    def complete_package(self):
        if self.unit == "night" and not self.nights:
            raise ValueError("Укажите число ночей для суточной ставки.")
        if self.unit == "room" and not self.occupancy:
            raise ValueError("Укажите размещение для ставки за номер.")
        if self.mandatory or self.package_version:
            if (
                not self.mandatory
                or self.mandatory.version != self.package_version
                or self.mandatory.amounts.keys() != self.rates.keys()
            ):
                raise ValueError(
                    "Нужны обязательные доплаты той же версии за все даты."
                )
        for day, rate in self.rates.items():
            self.person_price(day, rate.price)
        return self

    def person_price(self, day, base):
        if self.unit == "night":
            base *= self.nights
        elif self.unit == "room":
            if base % self.occupancy:
                raise ValueError(
                    "Цена за номер не делится на число гостей в целых рублях."
                )
            base //= self.occupancy
        total = base + (self.mandatory.amounts[day] if self.mandatory else 0)
        if total > 10000000:
            raise ValueError("Итог за человека превышает допустимый предел.")
        return total

    def for_tour(self, t):
        if self.country and self.country.casefold() != t["country"].casefold():
            raise ValueError("Страна изменилась. Требуется повторная привязка тура.")
        if self.nights and self.nights != t["nights"]:
            raise ValueError("Число ночей не совпадает с программой тура.")
        return self.model_copy(
            update={
                "rates": {
                    day: Rate(
                        price=self.person_price(day, rate.price), capacity=rate.capacity
                    )
                    for day, rate in self.rates.items()
                }
            }
        )


class Feed(Exact):
    partial: bool = Field(default=False, strict=True)
    generated_at: int = Field(gt=0, strict=True)
    offers: list[Offer] = Field(min_length=1, max_length=500)
    currency: str = Field(pattern="^RUB$")


def rate(t, day):
    rates = t["rates"]
    if isinstance(rates, str):
        rates = json.loads(rates)
    return rates.get(day, dict(price=t["price"], capacity=t["capacity"]))


def stale(t, now):
    return bool(t["feed_key"] and t["synced_at"] + TTL <= now)


def inventory(c, exclude=0):
    booked = {
        (r[0], r[1]): r[2]
        for r in c.execute(
            """SELECT tour_id,start,sum(people) FROM orders WHERE id<>? AND
 (state IN ('confirmed','completed') OR (state IN ('new','contact') AND hold_until>?))
 GROUP BY tour_id,start""",
            (exclude, int(time.time())),
        )
    }

    # The transaction covers this read and the caller's write. A hold uses
    # one shared allotment only on the exact date it was requested for.
    groups = list(c.execute("SELECT id,quota_pool,dates FROM tours WHERE quota_pool<>''"))
    if groups:
        group_by_id = {tid: key for tid,key,_ in groups}
        totals = {}
        for (tid, day), count in booked.items():
            if tid in group_by_id:
                k = (group_by_id[tid],day)
                totals[k] = totals.get(k,0) + count
        for tid, key, dates in groups:
            for day in json.loads(dates):
                if (key, day) in totals:
                    booked[tid,day] = totals[key,day]
    return booked


def feed_catalog(c):
    return {
        t["feed_key"]: dict(t)
        for t in c.execute("SELECT * FROM tours WHERE feed_key<>''")
    }


def feed_revision(bound, feed):
    snapshot = {k: [t["id"], t["version"], t["synced_at"]] for k, t in bound.items()}
    serialized = json.dumps(
        [snapshot, feed.model_dump()], sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(serialized.encode()).hexdigest()


def conflicting_rate(t, stamp, offer):
    return stamp < t["synced_at"] or (
        stamp == t["synced_at"]
        and json.loads(t["rates"]) != offer.model_dump()["rates"]
    )


def suspicious(t, stamp, offer):
    """Compare only two actual supplier snapshots with a matching date."""
    if not t["synced_at"] or not 0 < stamp - t["synced_at"] <= 3600:
        return []
    previous = json.loads(t["rates"])
    return sorted(day for day, rate in offer.rates.items() if day in previous
            and rate.price * 10 <= previous[day]["price"])


def apply_feed(feed, revision=None, *, approve=False):
    now = int(time.time())
    if not now - TTL < feed.generated_at <= now + 60:
        raise ValueError("Проверьте время формирования прайса.")
    mapping = {e.key: e for e in feed.offers}
    if len(mapping) != len(feed.offers):
        raise ValueError("Повтор кода в прайсе.")
    changed = 0
    with db(True) as c:
        bound = feed_catalog(c)
        if revision is not None and revision != feed_revision(bound, feed):
            raise ValueError("Данные изменились. Проверьте прайс ещё раз.")
        if not bound.keys() & mapping.keys():
            raise ValueError("Нет совпадений с кодами туров.")
        for key, e in mapping.items():
            if key not in bound:
                continue
            t = bound[key]
            e = e.for_tour(t)
            rates = {d: r.model_dump() for d, r in e.rates.items()}
            if conflicting_rate(t, feed.generated_at, e):
                raise ValueError(
                    "Уже получен более свежий или другой прайс за это время."
                )
            if suspicious(t,feed.generated_at,e) and not (revision and approve):
                raise ValueError("Падение цены в 10 раз за час. Прайс остановлен до проверки сотрудником.")
            # A complete snapshot per product. A missing date closes new sales, existing orders stay intact.
            dirty = json.loads(t["rates"]) != rates or json.loads(t["dates"]) != sorted(
                rates
            )
            c.execute(
                "UPDATE tours SET rates=?,dates=?,synced_at=?,version=version+? WHERE id=?",
                (
                    json.dumps(rates),
                    json.dumps(sorted(rates)),
                    feed.generated_at,
                    int(dirty),
                    t["id"],
                ),
            )
            c.execute("INSERT OR IGNORE INTO feed_arrival(tour,source,stamp,received) VALUES(?,?,?,?)",(t["id"],key,feed.generated_at,now))
            changed += int(dirty)
            c.execute("DELETE FROM price_observations WHERE tour_id=?", (t["id"],))
        # Omission is not the same as an explicitly empty allotment.
        # A partial file must not overwrite another product's last accepted prices.
        for key in (() if feed.partial else bound.keys() - mapping.keys()):
            t = bound[key]
            if t["synced_at"] and t["synced_at"] <= feed.generated_at:
                c.execute(
                    """INSERT OR IGNORE INTO price_observations
                    (tour_id,feed_key,missing_since) VALUES(?,?,?)""",
                    (t["id"], key, now),
                )
    return {
        "changed": changed,
        "matched": len(bound.keys() & mapping.keys()),
        "unknown": len(mapping.keys() - bound.keys()),
    }


def load_json(url, token="", params=None):
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.fragment:
        raise ValueError()
    headers = {"Authorization": "Bearer " + token} if token else {}
    body = bytearray()
    with httpx.stream(
        "GET", url, params=params, headers=headers, timeout=12, follow_redirects=False
    ) as response:
        response.raise_for_status()
        for piece in response.iter_bytes(65536):
            body.extend(piece)
            if len(body) > 4000000:
                raise ValueError()
    return json.loads(body)


def sync():
    if DEMO:
        raise ValueError()
    f = load_json(os.environ["TRAVEL_FEED_URL"], os.getenv("TRAVEL_FEED_TOKEN"))
    return apply_feed(Feed.model_validate(f))


class SamoQuery(Exact):
    page: int = Field(default=1, ge=1, le=100, strict=True)
    country: int = Field(gt=0)
    origin: int = Field(gt=0)
    start: date
    nights: int = Field(ge=1, le=90)
    adults: int = Field(ge=1, le=10)
    ages: list[int] = Field(default_factory=list, max_length=3)

    @field_validator("ages")
    @classmethod
    def check_ages(cls, v):
        if any(not 0 <= n <= 17 for n in v):
            raise ValueError()
        return v


def samo_enabled():
    return bool(not DEMO and os.getenv("SAMO_API_URL") and os.getenv("SAMO_TOKEN"))


def search_samo(q):
    # Read-only. No logging of query strings (OAuth token in the vendor protocol).
    if not samo_enabled() or q.start < date.today():
        raise ValueError()
    from tour_ops import record_samo

    try:
        results = _samo_prices(q)
    except httpx.TransportError:
        record_samo("offline")
        raise
    except (httpx.HTTPError, TypeError, ValueError, KeyError, AttributeError):
        record_samo("invalid")
        raise
    record_samo("offers" if results else "no_offers")
    return results


def _samo_prices(q):
    d = q.start.strftime("%Y%m%d")
    args = dict(
        samo_action="api",
        version="1.0",
        oauth_token=os.environ["SAMO_TOKEN"],
        type="json",
        action="SearchTour_PRICES",
        STATEINC=q.country,
        TOWNFROMINC=q.origin,
        CHECKIN_BEG=d,
        CHECKIN_END=d,
        NIGHTS_FROM=q.nights,
        NIGHTS_TILL=q.nights,
        ADULT=q.adults,
        CHILD=len(q.ages),
        CURRENCY=os.getenv("SAMO_CURRENCY_ID", "1"),
        PRICEPAGE=q.page,
    )
    if q.ages:
        args["AGES"] = ",".join(map(str, q.ages))
    raw = load_json(os.environ["SAMO_API_URL"], params=args)["SearchTour_PRICES"]
    if isinstance(raw, dict):
        raw = raw["prices"]
    if not isinstance(raw, list):
        raise ValueError()
    fields = [
        "id",
        "tour",
        "town",
        "hotel",
        "meal",
        "room",
        "checkIn",
        "nights",
        "price",
        "currency",
        "convertedPrice",
        "bron",
        "adult",
        "child",
    ]
    return [{k: str(item.get(k, "") or "")[:300] for k in fields} for item in raw[:50]]
