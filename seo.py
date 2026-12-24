from html import escape as e
import json
import os
from urllib.parse import urlsplit
from storage import DEMO
import supply


def origin():
    url = os.getenv("TRAVEL_ORIGIN", "").rstrip("/")
    parsed = urlsplit(url)
    return (
        url
        if not DEMO
        and parsed.scheme == "https"
        and parsed.hostname
        and not parsed.username
        and not parsed.path
        and not parsed.query
        and not parsed.fragment
        else ""
    )


def sitemap(items):
    paths = ["", "catalog"] + ["tour/" + str(t["id"]) for t in items]
    entries = "".join(
        f"<url><loc>{e(origin() + '/' + path)}</loc></url>" for path in paths
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + entries
        + "</urlset>"
    )


def fallback(items, tid, path):
    meta = ""
    base = origin()
    if (
        base
        and path in ("/", "/catalog", "/tour/" + str(tid))
        and (tid is None or items)
    ):
        meta = f'<link rel="canonical" href="{e(base + path)}">'
    else:
        meta = '<meta name="robots" content="noindex,nofollow">'
    if tid is None and path not in ("/", "/catalog"):
        return meta, ""
    if not tid:
        cards = "".join(
            f'<li><a href="/tour/{t["id"]}">{e(t["title"])}</a> · {e(t["place"])}</li>'
            for t in items
        )
        return (
            meta,
            '<section class="wrap inner"><h1>Каталог туров</h1><ul>'
            + cards
            + "</ul></section>",
        )
    if not items:
        return meta, ""
    t = items[0]
    days = [s for s in t["program"].splitlines() if s.strip()]
    dates = [(d, supply.rate(t, d)["price"]) for d, num in t["slots"].items() if num]
    trip = {
        "@context": "https://schema.org",
        "@type": "TouristTrip",
        "name": t["title"],
        "description": t["description"],
        "itinerary": {
            "@type": "ItemList",
            "itemListElement": [
                {"@type": "ListItem", "position": i, "name": s}
                for i, s in enumerate(days, 1)
            ],
        },
    }
    if dates:
        trip["offers"] = {
            "@type": "AggregateOffer",
            "priceCurrency": "RUB",
            "lowPrice": min(p for _, p in dates),
            "offerCount": len(dates),
        }
    if base:
        trip["url"] = base + path
        meta += (
            '<script type="application/ld+json">'
            + json.dumps(trip, ensure_ascii=False).replace("<", r"\u003c")
            + "</script>"
        )
    rows = "".join(f"<li>{d} · {price} ₽ за человека</li>" for d, price in dates)
    return meta, (
        f'<article class="wrap inner"><h1>{e(t["title"])}</h1><p>{e(t["description"])}</p><h2>Программа тура</h2><ol>'
        + "".join("<li>" + e(v) + "</li>" for v in days)
        + "</ol><h2>Даты и цены</h2><ul>"
        + rows
        + '</ul><a href="/catalog">Все туры</a></article>'
    )
