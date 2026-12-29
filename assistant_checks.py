"""One response validator for both real suggestions and fixed offline fixtures."""

import json
import time

from pydantic import Field, ValidationError

import matching
import supply

INSTRUCTIONS = (
    'Верни только JSON {"offers":[{"id":1,"start":"YYYY-MM-DD","price":123,"services":["услуга"]}]}. '
    "Подбери до трёх туров по пожеланиям. Все значения копируй из одной записи каталога. "
    "Укажи цену за человека. В services перечисли только подходящие услуги из данной записи. "
    "При отсутствии вариантов верни пустой список offers. Не добавляй текст."
)


class Pick(supply.Exact):
    id: int = Field(strict=True, gt=0)
    start: str = Field(max_length=10, strict=True)
    price: int = Field(strict=True, gt=0)
    services: list[str] = Field(max_length=100)


class Response(supply.Exact):
    offers: list[Pick] = Field(max_length=3)


def catalog_for(tours, prompt):
    ranked = matching.ranked(
        tours,
        prompt.query,
        category=prompt.category,
        start=prompt.start,
        people=prompt.people,
        budget=prompt.budget,
        min_nights=prompt.min_nights,
        strict=False,
    )
    return [
        dict(
            id=t["id"],
            title=t["title"],
            place=t["place"],
            country=t["country"],
            start=t["best_date"],
            price=t["price"],
            slots=t["slots"][t["best_date"]],
            services=t["includes"].splitlines(),
            program=t["program"][:600],
            version=t["version"],
        )
        for t in ranked[:35]
    ]


def check(message, catalog, people):
    try:
        response = Response.model_validate_json(message)
    except ValidationError as exc:
        raise ValueError("format") from exc
    suggestions = []
    seen = set()
    for choice in response.offers:
        if choice.id in seen:
            raise ValueError("duplicate")
        seen.add(choice.id)
        tour = next(
            (t for t in catalog if t["id"] == choice.id and t["start"] == choice.start),
            None,
        )
        if not tour or tour["slots"] < people:
            raise ValueError("inventory")
        if tour["price"] != choice.price:
            raise ValueError("price")
        if set(choice.services) - set(tour["services"]):
            raise ValueError("service")
        # The answer shown to a customer is rendered from catalog data.
        text = f"{tour['title']} · {tour['start']} · {tour['price']} ₽ за человека"
        if choice.services:
            text += "\nВключено — " + ", ".join(dict.fromkeys(choice.services))
        suggestions.append(text + "\n" + tour["program"])
    return (
        "\n\n".join(suggestions)
        or "Подходящих предложений не нашлось. Попробуйте обычный поиск."
    )


def suite():
    start = time.perf_counter()
    pick = dict(id=1, start="2030-04-15", price=51000, services=["Завтрак"])
    fixed = [dict(**pick, title="Казань", slots=2, program="Кремль")]
    cases = []
    for label, change, group, expected in [
        ("Предложение соответствует каталогу", {}, 2, "ok"),
        ("Выдуманная услуга", {"services": ["Спа"]}, 2, "service"),
        ("Другая цена", {"price": 49000}, 2, "price"),
        ("Заезда нет", {"start": "2030-04-17"}, 2, "inventory"),
        ("Не хватает мест", {}, 3, "inventory"),
        ("Нет такого тура", {"id": 22}, 1, "inventory"),
    ]:
        verdict = "ok"
        try:
            check(json.dumps({"offers": [{**pick, **change}]}), fixed, group)
        except ValueError as exc:
            verdict = str(exc)
        cases.append(dict(label=label, passed=verdict == expected))
    return dict(
        version="travel-fixture-v1",
        cases=cases,
        elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
    )
