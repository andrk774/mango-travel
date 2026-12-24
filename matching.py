"""Rank only available real catalog entries. Dates and maximum spend are hard filters."""

import difflib
import re
from supply import rate


def words(value):
    return re.findall("[а-яa-z0-9]{2,}", value.casefold().replace("ё", "е"))


def ranked(
    catalog,
    query="",
    category="",
    start="",
    people=1,
    budget=0,
    min_nights=1,
    strict=True,
):
    tokens = words(query)
    results = []
    for t in catalog:
        if (category and category != t["category"]) or t["nights"] < min_nights:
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
        terms = words(
            " ".join(
                t[k]
                for k in (
                    "country",
                    "title",
                    "place",
                    "category",
                    "description",
                    "program",
                )
            )
        )
        subset = set(terms)
        score = sum(
            3
            if word in subset
            else 1
            if len(word) >= 4 and difflib.get_close_matches(word, terms, 1, 0.78)
            else 0
            for word in tokens
        )
        if tokens and not score and strict:
            continue
        results.append(dict(t, score=score, price=price, best_date=day))
    return sorted(results, key=lambda t: (-t["score"], t["price"], t["best_date"]))
