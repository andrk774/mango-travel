"""Rank available catalog entries. Dates, capacity and budget are hard filters."""

import difflib
import re
import unicodedata
from supply import rate


HISTORIC = {
    "ленинград": "Санкт-Петербург",
    "свердловск": "Екатеринбург",
    "горький": "Нижний Новгород",
}
LAYOUT = str.maketrans(
    "qwertyuiop[]asdfghjkl;'zxcvbnm,.", "йцукенгшщзхъфывапролджэячсмитьбю"
)
QUOTES = re.compile(r'"([^"]+)"|«([^»]+)»')


def words(value):
    # Unicode letters, combining marks and digits. Single ideographs are meaningful.
    text = unicodedata.normalize("NFKC", value).casefold().replace("ё", "е")
    return re.findall(r"[^\W_]+", text)


def ranked(
    catalog,
    query="",
    category="",
    start="",
    people=1,
    budget=0,
    min_nights=1,
    strict=True,
    excluded=None,
):
    phrases = [words(a or b) for a, b in QUOTES.findall(query)] if strict else []
    tokens = list(dict.fromkeys(words(query)))
    if strict and query.strip() and (not tokens or any(not p for p in phrases)):
        return []
    results = []
    catalog = list(catalog)
    countries = {tuple(words(t["country"])) for t in catalog}
    requested = tuple(tokens)
    # If a customer names a country exactly, an excursion mentioned elsewhere
    # must not turn a different destination into a match.
    exact_country = strict and requested in countries and bool(requested)
    for t in catalog:
        if (category and category != t["category"]) or t["nights"] < min_nights:
            continue
        if excluded and (t["country"], t["place"]) in excluded:
            continue
        country = words(t["country"])
        if exact_country and tuple(country) != requested:
            continue
        options = [
            (rate(t, d)["price"], d)
            for d, n in t["slots"].items()
            if n >= people and (not start or d == start)
        ]
        if not options:
            continue
        price, day = min(options)
        if budget and price > budget:
            continue
        place = words(t["place"])
        title = words(t["title"])
        fields = [
            place,
            country,
            title,
            words(t.get("region", "")),
            words(t.get("district", "")),
        ] + [words(t[k]) for k in ("category", "description", "program")]
        if any(
            not any(
                part[i : i + len(p)] == p for part in fields for i in range(len(part))
            )
            for p in phrases
        ):
            continue
        terms = set().union(*fields)
        score = 0
        hints = []
        confirm = False
        for word in tokens:
            if word in terms:
                score += (
                    8
                    if word in place
                    else 6
                    if word in country
                    else 4
                    if word in title
                    else 3
                )
            elif word in HISTORIC and set(words(HISTORIC[word])).issubset(place):
                score += 5
                hints.append(f"Историческое название · {word} → {HISTORIC[word]}")
            elif len(word) >= 4:
                near = difflib.get_close_matches(word, sorted(terms), 1, 0.75)
                if near:
                    score += 1
                    hints.append(f"Похожее написание · {word} → {near[0]}")
                    confirm |= near[0] in country
        if tokens and not score and strict:
            continue
        results.append(
            dict(
                t,
                score=score,
                price=price,
                best_date=day,
                hints=hints,
                confirm_country=confirm,
            )
        )
    return sorted(results, key=lambda t: (-t["score"], t["price"], t["best_date"]))


def suggest_layout(catalog, query, **filters):
    corrected = query.casefold().translate(LAYOUT)
    if corrected == query.casefold() or not re.fullmatch(r"[a-zA-Z ]+", query):
        return None
    matches = ranked(catalog, corrected, **filters)
    if any(words(t["place"]) == words(corrected) for t in matches):
        return corrected.capitalize()
    return None
