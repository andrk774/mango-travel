import hashlib
import html
import json
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from datetime import date
from io import BytesIO
from typing import Annotated, Literal
from urllib.parse import urlparse

from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

import analytics_ops
import groups as group_travel
import room_swap
import assistant_checks
import compare
import documents
import finance
import integrations as ext
import jobs
import requotes
import briefing
import trip_chat
import journey_ops
import matching
import rental
import waitlist
import trip_dialog
import editorial
import mini
import seo
import supplier_safety
import supply
import feed_history
import tour_ops
import travel_metrics
import travel_service
import trip_options
from catalog import CATEGORIES
from storage import BASE, DEMO, IMAGES, db, hash_password, matches, setup, valid_email


@asynccontextmanager
async def lifespan(app):
    setup()
    stop, worker = jobs.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=2)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
COOKIE = os.getenv("TRAVEL_COOKIE_NAME", "mt_sid")
if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", COOKIE):
    raise RuntimeError("Проверьте имя cookie TRAVEL_COOKIE_NAME.")
STATES = {
    "new": ["contact", "confirmed", "cancelled"],
    "contact": ["confirmed", "cancelled"],
    "confirmed": ["completed", "cancelled"],
    "cancelled": [],
    "completed": [],
}


def fail(message, code=400):
    raise HTTPException(code, message)


def now():
    return int(time.time())


@app.middleware("http")
async def guard(req: Request, next_call):
    if req.method not in ("GET", "HEAD", "OPTIONS"):
        origin = req.headers.get("origin")
        try:
            bad_origin = (
                origin
                and urlparse(origin).netloc.lower()
                != req.headers.get("host", "").lower()
            )
        except ValueError:
            bad_origin = True
        if req.url.path not in ("/api/telegram", "/api/yookassa") and (
            req.headers.get("x-mango") != "1"
            or bad_origin
            or req.headers.get("sec-fetch-site") == "cross-site"
        ):
            return JSONResponse({"detail": "Запрос отклонён"}, 403)
        max_bytes = (
            4194304
            if req.url.path == "/api/admin/photo"
            or re.fullmatch(r"/api/journey/[^/]+/packet/\d+/(ticket|permit|insurance)", req.url.path)
            or re.fullmatch(r"/api/journey/[^/]+/scan/\d+",req.url.path)
            or re.fullmatch(r"/api/orders/[^/]+/attachment", req.url.path)
            else (
                4000000
                if req.url.path in ("/api/admin/feed", "/api/admin/feed/preview")
                else 100000
            )
        )
        if (
            not req.headers.get("content-length", "").isdigit()
            or int(req.headers.get("content-length", "0")) > max_bytes
        ):
            return JSONResponse({"detail": "Слишком большой запрос"}, 413)
    r = await next_call(req)
    if not req.url.path.startswith("/static/"):
        r.headers["Cache-Control"] = "no-store"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; style-src 'self' 'unsafe-inline'; form-action 'self'"
    )
    if req.url.path.startswith("/tour/") and map_tiles():
        r.headers["Content-Security-Policy"] += (
            "; img-src 'self' data: https://tile.openstreetmap.org"
        )
    if mini.enabled() and (
        req.url.path in ("/mini", "/", "/catalog", "/account", "/favorites")
        or req.url.path.startswith("/tour/")
    ):
        r.headers["Content-Security-Policy"] = (
            r.headers["Content-Security-Policy"].replace(
                "frame-ancestors 'none'",
                "frame-ancestors 'self' https://web.telegram.org https://*.web.telegram.org",
            )
            + "; script-src 'self' https://telegram.org"
        )
    r.headers["Referrer-Policy"] = (
        "strict-origin" if req.url.path.startswith("/tour/") else "no-referrer"
    )
    r.headers["X-Content-Type-Options"] = "nosniff"
    return r


@app.exception_handler(RequestValidationError)
async def invalid(req, e):
    return JSONResponse({"detail": "Проверьте заполнение и длину полей формы."}, 422)


def limit(req, group, maximum, period=600):
    key = group + ":" + hashlib.sha256(req.client.host.encode()).hexdigest()
    with db(True) as c:
        c.execute("DELETE FROM limits WHERE expires<=?", (now(),))
        c.execute(
            "INSERT INTO limits VALUES(?,?,1) ON CONFLICT(k) DO UPDATE SET n=n+1",
            (key, now() + period),
        )
        n = c.execute("SELECT n FROM limits WHERE k=?", (key,)).fetchone()[0]
    if n > maximum:
        fail("Слишком много попыток. Повторите позже.", 429)


def map_tiles():
    return os.getenv("TRAVEL_MAP_TILES", "0") == "1"


def session(req, c):
    sid = hashlib.sha256(req.cookies.get(COOKIE, "").encode()).hexdigest()
    s = c.execute(
        """SELECT digest,user_id,email,role,telegram_id FROM sessions LEFT JOIN accounts ON user_id=accounts.id WHERE digest=? AND expires>?""",
        (sid, now()),
    ).fetchone()
    return dict(s) if s else dict(digest=None, user_id=None, email=None, role=None)


app.mount(
    "/static",
    travel_service.LicensedStaticFiles(directory=BASE / "public", session=session),
    name="static",
)


def issue(c, response, req, uid=None, ttl=2592000):
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    c.execute("INSERT INTO sessions VALUES(?,?,?)", (digest, uid, now() + ttl))
    response.set_cookie(
        COOKIE,
        token,
        max_age=ttl,
        httponly=True,
        secure=req.url.scheme == "https" or os.getenv("COOKIE_SECURE") == "1",
        samesite="lax",
        path="/",
    )
    return digest


def staff_only(req, c):
    s = session(req, c)
    if s["role"] != "staff":
        fail("Требуется вход сотрудника.", 403)
    return s["user_id"]


def get(c, query, *params):
    row = c.execute(query, params).fetchone()
    if not row:
        fail("Запись не найдена.", 404)
    return dict(row)


def tours(c, all_rows=False):
    events=editorial.calendar(c) if not all_rows else []
    places={r["tour"]:dict(r) for r in c.execute("SELECT * FROM tour_region")}
    used = supply.inventory(c)
    restricted = set() if all_rows else travel_service.restricted_photos(c)
    checked = supplier_safety.ready(c)
    promos = {} if all_rows else tour_ops.promotions(c)
    cities = {}
    for b in c.execute("SELECT tour_id,departure,payload FROM briefs WHERE departure>=?", (date.today().isoformat(),)):
        stops = {s["day"]-1:s["city"] for s in json.loads(b["payload"]).get("days", []) if s.get("city")}
        if stops:
            cities.setdefault(b["tour_id"], {})[b["departure"]] = stops
    rows = []
    for row in c.execute(
        "SELECT * FROM tours "
        + ("" if all_rows else "WHERE active=1 ")
        + "ORDER BY featured DESC,id"
    ):
        t = dict(row)
        if not all_rows:
            feed_history.public_prices(c,t,now())
            t["cityDays"] = cities.get(t["id"], {})
        if t["image"] in restricted:
            t["image"] = travel_service.PLACEHOLDER
        for field in ("dates", "rates", "points", "family", "access_route"):
            t[field] = json.loads(t[field])
        if t["id"] in places:
            for k in ("region","district"):
                t[k]=places[t["id"]][k]
        if events:
            t["dates"]=editorial.permitted(t,events,t["dates"])
            t["rates"]={day:rate for day,rate in t["rates"].items() if day in t["dates"]}
        expired = supply.stale(t, now())
        t["slots"] = {
            d: max(0, supply.rate(t, d)["capacity"] - used.get((t["id"], d), 0))
            for d in t["dates"]
            if d >= date.today().isoformat() and not expired
        }
        if all_rows:
            t["expired"] = expired
        else:
            for k in ("feed_key", "synced_at", "cancel_rule", "quota_pool"):
                t.pop(k)
        if not all_rows and t["supplier"] and supplier_safety.key(t["supplier"]) not in checked:
            t["search_only"] = True
        if t["id"] in promos:
            t["promo"] = promos[t["id"]]
        if all_rows or t["slots"]:
            rows.append(t)
    return rows


@app.get("/api/home")
def home(request: Request):
    with db() as c:
        s = session(request, c)
        saved = [
            r[0]
            for r in c.execute(
                "SELECT tour_id FROM favorites WHERE user_id=?", (s["user_id"],)
            )
        ]
        catalog=tours(c)
        return dict(
            cityDays={t["id"]:t.pop("cityDays") for t in catalog if "cityDays" in t},
            tours=catalog,
            categories=CATEGORIES,
            role=s["role"],
            vault=travel_service.vault_id(s),
            email="Telegram" if s.get("telegram_id") else s["email"],
            telegram=bool(s.get("telegram_id")),
            tiles=map_tiles(),
            hold_minutes=supply.HOLD_MIN,
            trip_chat=bool(trip_chat.key()),
            mini=mini.enabled(),
            favorites=saved,
            saved_programs=briefing.saved_updates(c,s["user_id"]),
            demo=DEMO,
            today=date.today(),
            ai=ext.ai_ready(),
            payment=ext.pay_ready(),
            mango_demo=ext.backend() == "mango-demo",
            compare_insurance=bool(compare.settings(DEMO)),
            self_receipt=os.getenv("YOO_RECEIPT_MODE") == "yookassa",
            company=os.getenv("TRAVEL_OPERATOR", ""),
            support=os.getenv("TRAVEL_SUPPORT", ""),
        )


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Credentials(BaseModel):
    email: str = Field(max_length=180)
    password: str = Field(min_length=1, max_length=128)
    signup: StrictBool = Field(default=False, alias="register")


def transfer_guest(c, old, uid):
    if old["digest"] and not old["user_id"]:
        c.execute(
            "UPDATE orders SET user_id=?,guest=NULL WHERE guest=? AND user_id IS NULL",
            (uid, old["digest"]),
        )
    c.execute("DELETE FROM sessions WHERE digest=?", (old["digest"],))


@app.post("/api/auth")
def auth(d: Credentials, request: Request, response: Response):
    limit(request, "auth", 20)
    email = d.email.strip().lower()
    if not valid_email(email) or email.endswith("@telegram.invalid"):
        fail("Проверьте почту.")
    with db() as c:
        row = c.execute("SELECT * FROM accounts WHERE email=?", (email,)).fetchone()
    if d.signup:
        if len(d.password) < 10:
            fail("Пароль должен содержать от 10 символов.")
        if row:
            fail("Этот адрес уже зарегистрирован.")
        password = hash_password(d.password)
    elif (
        not matches(d.password, row["secret"] if row else "0" * 32 + ":" + "0" * 128)
        or not row
    ):
        fail("Неверная почта или пароль.", 401)
    with db(True) as c:
        old = session(request, c)
        if d.signup:
            cur = c.execute(
                "INSERT OR IGNORE INTO accounts(email,secret,role) VALUES(?,?,'client')",
                (email, password),
            )
            if cur.rowcount != 1:
                fail("Этот адрес уже зарегистрирован.")
            uid = cur.lastrowid
        else:
            if not c.execute(
                "SELECT 1 FROM accounts WHERE id=? AND secret=?",
                (row["id"], row["secret"]),
            ).fetchone():
                fail("Повторите вход.", 401)
            uid = row["id"]
        transfer_guest(c, old, uid)
        issue(
            c,
            response,
            request,
            uid,
            28800 if row and row["role"] == "staff" else 2592000,
        )
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    with db(True) as c:
        c.execute(
            "DELETE FROM sessions WHERE digest=?", (session(request, c)["digest"],)
        )
    response.delete_cookie(COOKIE)
    return {"ok": True}


class Saved(Payload):
    ids: list[int] = Field(max_length=500)


@app.post("/api/favorites")
def save(d: Saved, request: Request):
    with db(True) as c:
        uid = session(request, c)["user_id"]
        if not uid:
            fail("Требуется вход.", 401)
        c.execute("DELETE FROM favorites WHERE user_id=?", (uid,))
        for i in set(d.ids):
            c.execute(
                "INSERT INTO favorites SELECT ?,id FROM tours WHERE id=? AND active=1",
                (uid, i),
            )
        briefing.sync_saved(c,uid)
    return dict(ok=True)


class AccessSegment(supply.Exact):
    status: Literal["unknown", "level", "steps", "ramp", "lift", "barrier", "available"] = "unknown"
    width: int | None = Field(default=None, ge=15, le=1000, strict=True)
    source: str = Field(default="", max_length=90)
    checked: date | None = None
    slope: int | None = Field(default=None, ge=1, le=100, strict=True)
    detourSlope: int | None = Field(default=None, ge=0, le=100, strict=True)
    detour: str = Field(default="", max_length=160)
    minutes: int | None = Field(default=None, ge=1, le=720, strict=True)


def validate_family(fields, nights):
    if not fields:
        return
    numbers = {"roomMax","roomKids","beds","sofas","extra","petKg","petCount","tripDay","age","height"}
    dates = {"poolFrom","poolTo","clubFrom","clubTo","checked"}
    times = {"arrival","checkin","breakfast","earlyAt","from","to"}
    text = set("desk sockets internet mealPlan meals early pets move storage walks sign sessions sounds flashes tracks narrow parking seats warming kitchen tripName exit challenge source".split())
    if fields.keys() - (numbers | dates | times | text) or not {"source","checked"} <= fields.keys():
        fail("Укажите источник и дату подтверждения условий отеля.")
    for key, val in fields.items():
        if key in numbers:
            if type(val) is not int or not 0 <= val <= 1000:
                fail("Проверьте числовые условия отеля.")
            continue
        if not isinstance(val,str) or not val.strip() or len(val)>300:
            fail("Проверьте описание условий отеля.")
        if key in times and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",val):
            fail("Проверьте время в программе.")
        if key in dates or key=="sessions":
            try:
                for token in (val.split(",") if key=="sessions" else [val]):
                    day = date.fromisoformat(token.strip())
                    if day.isoformat()!=token.strip() or (key=="checked" and day>date.today()):
                        raise ValueError()
            except ValueError:
                fail("Проверьте даты условий отеля.")
        if key in {"walks","move"}:
            top = 1440 if key=="walks" else nights+1
            if not all(re.fullmatch("[0-9]{1,4}",n.strip()) and 1<=int(n)<=top for n in val.split(",")):
                fail("Проверьте длительность пеших участков и дни смены отеля.")
    if {"roomKids","roomMax"}&fields.keys() and not 0<=fields.get("roomKids",-1)<fields.get("roomMax",0)<=12:
        fail("Для семейного номера укажите общий предел до 12 мест и допустимое число детей.")
    for keys in ({"pets","petKg","petCount"},{"poolFrom","poolTo"},{"clubFrom","clubTo"},
                 {"sign","sessions"},{"tripName","tripDay"},{"from","to"}):
        if keys.intersection(fields) and not keys.issubset(fields):
            fail("Заполните связанные поля вместе · "+", ".join(sorted(keys-fields.keys())))
    for a,b in (("poolFrom","poolTo"),("clubFrom","clubTo"),("from","to")):
        if a in fields and (fields[a]>fields[b] or (a=="from" and fields[a]==fields[b])):
            fail("Проверьте начало и конец периода.")
    if ({"age","height","from"} & fields.keys() and not fields.get("tripName")) or not 1<=fields.get("tripDay",1)<=nights+1:
        fail("Укажите экскурсию и её день в пределах поездки.")


class Tour(Payload):
    region:str=Field(default="",max_length=64)
    district:str=Field(default="",max_length=64)
    title: str = Field(min_length=3, max_length=96)
    place: str = Field(min_length=2, max_length=60)
    country: str = Field(min_length=2, max_length=60)
    description: str = Field(min_length=10, max_length=3000)
    image: str
    category: str
    nights: int = Field(ge=1, le=90)
    price: int = Field(ge=1, le=10000000)
    capacity: int = Field(ge=1, le=1000)
    quota_pool: str = Field(default="",pattern=r"^[a-zA-Z0-9_-]{0,48}$")
    family: dict[str, str | StrictInt] = Field(default_factory=dict, max_length=48)
    access_route: dict[Literal["arrival","entrance","lift","corridor","room","deck","water","chair"],AccessSegment] = Field(default_factory=dict)
    dates: list[date] = Field(max_length=150)
    rates: dict[str, supply.Rate] = Field(default_factory=dict, max_length=150)
    points: list[supply.Point] = Field(default_factory=list, max_length=60)
    supplier: str = Field(default="", max_length=120)
    feed_key: str = Field(default="", pattern=r"^[A-Za-z0-9._:-]{0,96}$")
    program: str = Field(min_length=3, max_length=12000)
    includes: str = Field(min_length=3, max_length=2500)
    cancel_rule: analytics_ops.Rule = "unknown"
    active: StrictBool
    featured: StrictBool
    version: int = 0


@app.post("/api/admin/tours/{tour_id}")
def edit(tour_id: int, d: Tour, request: Request):
    with db(True) as c:
        staff_only(request, c)
        if (
            d.image not in IMAGES
            and not c.execute("SELECT 1 FROM media WHERE id=?", (d.image,)).fetchone()
        ) or d.category not in CATEGORIES:
            fail("Выберите фото и тип тура.")
        dates = sorted({dt.isoformat() for dt in d.dates})
        if not dates and not d.feed_key:
            fail("Укажите дату.")
        if (re.search(r"перел[её]т\s+(?:уже\s+)?включ[её]н",d.description,re.I)
                and (not re.search(r"перел[её]т",d.includes,re.I) or
                     re.search(r"перел[её]т[^\n]*(?:отдельно|не включ[её]н)",d.includes,re.I))):
            fail("Уточните перелёт. Описание обещает его включение, но это не подтверждено составом тарифа.",422)
        if set(d.rates) - set(dates):
            fail("Укажите даты для всех тарифов.")
        if d.feed_key and not d.supplier:
            fail("Укажите поставщика.")
        if (
            d.feed_key
            and c.execute(
                "SELECT 1 FROM tours WHERE feed_key=? AND id<>?", (d.feed_key, tour_id)
            ).fetchone()
        ):
            fail("Код прайса уже связан с другим туром.", 409)
        if d.active and not d.feed_key and dates[-1] < date.today().isoformat():
            fail("Добавьте будущую дату для публикации.")
        data = d.model_dump(exclude={"version","region","district"})
        if d.active and editorial.permitted(data,editorial.calendar(c),dates)!=dates:
            fail("Даты расходятся с календарём редакции. Уточните описание мероприятия и сроки.",422)
        validate_family(d.family, d.nights)
        data["family"] = json.dumps(d.family, ensure_ascii=False)
        for segment, item in d.access_route.items():
            if ((segment == "chair" and item.status not in {"unknown","available","barrier"})
                    or (item.status == "available" and segment != "chair")):
                fail("Проверьте характеристики участка.")
            if bool(item.source) != bool(item.checked):
                fail("Укажите и источник, и дату проверки.")
            if (item.status != "unknown" or item.width or item.detour) and not (item.source and item.checked):
                fail("Укажите источник и дату проверки участка.")
            if item.checked and item.checked > date.today():
                fail("Дата проверки ещё не наступила.")
            if (item.slope is not None or item.detourSlope is not None) and not (
                    item.detour and item.slope is not None and item.detourSlope is not None and item.slope > item.detourSlope):
                fail("Для более пологого обхода укажите оба уклона в процентах.")
            if bool(item.detour) != bool(item.minutes):
                fail("Для обхода укажите маршрут и дополнительное время.")
        data["access_route"] = json.dumps(d.model_dump(mode="json")["access_route"], ensure_ascii=False)
        if tour_id:
            current = get(c,"SELECT * FROM tours WHERE id=?",tour_id)
            for key in ("family","access_route","quota_pool"):
                if key not in d.model_fields_set:
                    data[key] = current[key]
        if tour_id and "family" not in d.model_fields_set:
            validate_family(json.loads(data["family"]), d.nights)
        pool = data["quota_pool"].lower()
        data["quota_pool"] = pool
        if pool:
            if d.feed_key or d.supplier or any(r.capacity != d.capacity for r in d.rates.values()):
                fail("Общая квота доступна для собственных мест с одинаковой вместимостью по датам.")
            if c.execute("SELECT 1 FROM tours WHERE quota_pool=? AND id<>? AND capacity<>?",
                         (pool,tour_id,d.capacity)).fetchone():
                fail("Укажите вместимость, совпадающую с остальными турами общей квоты.",409)
        if tour_id and current["quota_pool"] != pool:
            if c.execute("""SELECT 1 FROM orders WHERE tour_id=? AND start>=?
                    AND (state IN ('confirmed','completed') OR (state IN ('new','contact') AND hold_until>?))""",
                    (tour_id,date.today().isoformat(),now())).fetchone():
                fail("Пока есть брони или резервы, менять общую квоту нельзя.",409)
        data["dates"] = json.dumps(dates)
        for k in ["rates", "points"]:
            data[k] = json.dumps(data[k], ensure_ascii=False)
        if not tour_id:
            cur = c.execute(
                f"INSERT INTO tours({','.join(data)}) VALUES({','.join('?' for k in data)})",
                list(data.values()),
            )
            editorial.save_place(c,cur.lastrowid,d)
            return dict(id=cur.lastrowid)
        old = get(c, "SELECT * FROM tours WHERE id=?", tour_id)
        if old["version"] != d.version:
            return JSONResponse({"detail":"Тур уже изменён. Сверьте обе версии перед обновлением.",
                "current":{k:old[k] for k in ("program","description","includes","title","version")}},status_code=409)
        if "cancel_rule" not in d.model_fields_set:
            data.pop("cancel_rule")
        source_changed = old["supplier"] != d.supplier or old["feed_key"] != d.feed_key
        if (
            source_changed
            and c.execute(
                "SELECT 1 FROM orders WHERE tour_id=? AND state IN ('new','contact','confirmed')",
                (tour_id,),
            ).fetchone()
        ):
            fail(
                "Есть открытые заявки. Нельзя менять поставщика или код прайса.",
                409,
            )
        if source_changed:
            c.execute("DELETE FROM rate_override WHERE tour=?", (tour_id,))
        if d.feed_key and not source_changed and old["country"].casefold()!=d.country.casefold():
            fail("Чтобы сменить страну, сначала снимите привязку к прайсу.",409)
        if d.feed_key and not source_changed:
            if (
                json.loads(old["dates"]) != dates
                or json.loads(old["rates"]) != d.model_dump()["rates"]
            ):
                fail("Для связанного тура даты и тарифы обновляет поставщик.", 409)
        else:
            data["synced_at"] = 0
        for (i, day), n in supply.inventory(c).items():
            if (
                tour_id == i
                and day >= date.today().isoformat()
                and (not pool or day in json.loads(old["dates"]))
                and not d.feed_key
                and (day not in dates or n > supply.rate(data, day)["capacity"])
            ):
                fail(
                    "Есть брони или резервы на "
                    + day
                    + ". Сохраните дату и достаточное количество мест.",
                    409,
                )
        editorial.save_place(c,tour_id,d)
        c.execute(
            "UPDATE tours SET "
            + ",".join(k + "=?" for k in data)
            + ",version=version+1 WHERE id=?",
            [*data.values(), tour_id],
        )
    return dict(id=tour_id)


class Booking(Payload):
    tour_id: int
    version: int
    start: date
    people: int = Field(ge=1, le=12, strict=True)
    name: str = Field(min_length=2, max_length=90)
    phone: str = Field(min_length=7, max_length=28)
    email: str = Field(max_length=180, default="")
    message: str = Field(max_length=1000, default="")
    reserve: StrictBool = False
    comparison: compare.Selection | None = None
    policy: compare.Policy | None = None
    ages: list[StrictInt] = Field(default_factory=list, max_length=11)
    consent: StrictBool
    key: str = Field(pattern=r"^[a-zA-Z0-9-]{16,64}$")


def owner(s, o):
    return bool(
        (s["user_id"] and s["user_id"] == o["user_id"])
        or (s["digest"] and s["digest"] == o["guest"])
    )


def same_request(d, row):
    # Only compare immutable details, including the original hold request.
    # A later confirmation, extension or cancellation changes hold_until.
    return (
        all(
            row[k] == getattr(d, k)
            for k in ("tour_id", "people", "name", "phone", "email", "message")
        )
        and row["start"] == d.start.isoformat()
        and json.loads(row["ages"]) == d.ages
        and row["quoted_version"] in (None, d.version)
        and row["requested_reserve"] in (None, d.reserve)
    )


@app.post("/api/compare/no-results")
def track_no_results(d: travel_metrics.EmptySearch, request: Request):
    limit(request, "empty-search", 100)
    with db(True) as c:
        travel_metrics.empty(c, d)
    return {"ok": True}


@app.post("/api/compare/insurance-step")
def track_insurance(d: travel_metrics.InsuranceStep, request: Request):
    limit(request, "insurance-step", 120)
    with db(True) as c:
        travel_metrics.viewed(c, d)
    return {"ok": True}


@app.get("/api/admin/compare-metrics")
def compare_metrics(request: Request, month: str = ""):
    with db() as c:
        staff_only(request, c)
        return travel_metrics.report(c, month)


@app.post("/api/admin/compare-plan")
def compare_plan(d: travel_metrics.Plan, request: Request):
    with db(True) as c:
        staff_only(request, c)
        travel_metrics.save_plan(c, d)
        return travel_metrics.finance(c, d.month)


@app.post("/api/compare/events")
def compare_events(
    request: Request,
    events: Annotated[list[compare.Event], Body(min_length=1, max_length=50)],
):
    limit(request, "compare-events", 180)
    with db(True) as c:
        compare.track(c, events)
    return {"ok": True}


def checked_trip(c, d):
    t = get(c, "SELECT * FROM tours WHERE id=? AND active=1", d.tour_id)
    supplier_safety.require_passport(c, t["supplier"])
    feed_history.public_prices(c,t,now())
    if d.version != t["version"]:
        fail("Условия тура изменились. Обновите страницу.", 409)
    start = d.start.isoformat()
    if not editorial.permitted(t,editorial.calendar(c),[start]):
        fail("Условия мероприятия изменились.",409)
    if d.start < date.today() or start not in json.loads(t["dates"]):
        fail("Выберите актуальную дату.")
    if supply.stale(t, now()):
        fail("Прайс поставщика устарел.", 409)
    if len(d.ages) >= d.people or any(not 0 <= a <= 17 for a in d.ages):
        fail("Проверьте возраст детей и число взрослых.")
    tariff = supply.rate(t, start)
    if supply.inventory(c).get((d.tour_id, start), 0) + d.people > tariff["capacity"]:
        fail("На эту дату не хватает мест.", 409)
    return t, tariff


@app.post("/api/compare/quote")
def compare_quote(d: compare.Quote, request: Request):
    limit(request, "compare-quote", 24)
    with db() as c:
        t, _ = checked_trip(c, d)
    if not d.consent or not compare.settings(DEMO):
        return compare.insurance(DEMO, t, d)
    with db(True) as c:
        seq = travel_metrics.requested(c)
    result = compare.insurance(DEMO, t, d)
    with db(True) as c:
        travel_metrics.received(c, seq, result)
    return result


def replay(c, s, d):
    duplicate = c.execute(
        "SELECT * FROM orders WHERE request_key=?", (d.key,)
    ).fetchone()
    if not duplicate:
        return None
    if not owner(s, duplicate):
        fail("Проверьте список отправленных заявок.", 409)
    if not same_request(d, duplicate) or not compare.same(c, duplicate["id"], d):
        fail(
            "Форма изменилась после отправки. Проверьте предыдущую заявку в кабинете.",
            409,
        )
    return dict(code=duplicate["code"], hold_until=duplicate["hold_until"])


@app.post("/api/orders")
def create(d: Booking, request: Request, response: Response):
    limit(request, "booking", 20)
    if not d.consent:
        fail("Подтвердите согласие на обработку данных.")
    if (
        not re.fullmatch(r"\+?[\d() -]+", d.phone)
        or not 7 <= len(re.sub(r"\D", "", d.phone)) <= 15
    ):
        fail("Проверьте номер телефона.")
    if d.email and not valid_email(d.email):
        fail("Проверьте адрес почты.")
    # Never hold a SQLite write lock while waiting for Mango Bank.
    checked = None
    if d.policy:
        with db() as c:
            if previous := replay(c, session(request, c), d):
                return previous
            t, _ = checked_trip(c, d)
        checked = compare.insurance(DEMO, t, d, d.policy)
    with db(True) as c:
        s = session(request, c)
        if previous := replay(c, s, d):
            return previous
        t, tariff = checked_trip(c, d)
        supplier_safety.check_trial(c,t["supplier"])
        start = d.start.isoformat()
        selection = d.comparison
        if selection and (
            selection.tour_id != d.tour_id
            or selection.accepted != tariff["price"] * d.people
            or (selection.previous != selection.accepted and not selection.agree)
        ):
            fail("Проверьте и подтвердите новую сумму за тур.", 409)
        guest = None if s["user_id"] else s["digest"] or issue(c, response, request)
        code = "MT-" + secrets.token_hex(5).upper()
        stamp = now()
        cur = c.execute(
            """INSERT INTO orders
   (code,created,updated,user_id,guest,request_key,tour_id,title,route,program,includes,nights,start,people,total,name,phone,email,message,consent_at)
   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                code,
                stamp,
                stamp,
                s["user_id"],
                guest,
                d.key,
                d.tour_id,
                t["title"],
                t["country"] + " · " + t["place"],
                t["program"],
                t["includes"],
                t["nights"],
                start,
                d.people,
                d.people * tariff["price"],
                d.name,
                d.phone,
                d.email,
                d.message,
                stamp,
            ),
        )
        c.execute(
            "INSERT INTO history(order_id,stamp,state) VALUES(?,?,'new')",
            (cur.lastrowid, stamp),
        )
        until = stamp + 60 * supply.HOLD_MIN if d.reserve and not t["supplier"] else 0
        c.execute(
            """UPDATE orders SET supplier=?,hold_until=?,ages=?,quoted_version=?,consent_version='0.2',
           seller=?,support=?,requested_reserve=? WHERE id=?""",
            (
                t["supplier"],
                until,
                json.dumps(d.ages),
                t["version"],
                os.getenv("TRAVEL_OPERATOR", ""),
                os.getenv("TRAVEL_SUPPORT", ""),
                int(d.reserve),
                cur.lastrowid,
            ),
        )
        compare.save(c, cur.lastrowid, d, checked, stamp)
        jobs.enqueue(c, code, stamp)
    return dict(code=code, hold_until=until)


VIEW = "code,created,updated,tour_id,title,route,program,includes,nights,start,people,total,state,paid,version,hold_until,supplier,refunded,fiscal,ages,EXISTS(SELECT 1 FROM metadata m WHERE m.key='requote:'||orders.code) AS requote"


@app.get("/api/mine")
def mine(request: Request):
    with db() as c:
        s = session(request, c)
        rows = c.execute(
            f"SELECT {VIEW} FROM orders WHERE user_id=? OR guest=? ORDER BY id DESC",
            (s["user_id"], s["digest"]),
        )
        return [
            dict(
                o,
                price_offer=requotes.latest(c,o["code"]),
                net=travel_service.net(c, o),
                hold=trip_options.hold(c, o["code"]),
                ops=tour_ops.reminders(c, dict(o)),
                policy=compare.policy_summary(c, o["code"]),
            )
            for o in rows
        ]


@app.get("/api/admin")
def admin(request: Request):
    with db(True) as c:
        employee = staff_only(request, c)
        orders = [
            dict(o, hold=trip_options.hold(c, o["code"]),price_offer=requotes.latest(c,o["code"]))
            for o in c.execute(
                f"SELECT {VIEW},name,phone,email,message,memo,manager,follow_up,cost,expense,reference,consent_version,user_id IS NOT NULL AS has_account,pay_key IS NOT NULL AS paying,payment IS NOT NULL AS issued FROM orders ORDER BY id DESC"
            )
        ]
        tour_ops.office_status(c, employee, orders)
        return dict(
            orders=orders,
            workers=jobs.report(c),
            returning=briefing.due_rooms(c,now()),
            samo=supply.samo_enabled(),
            feed=bool(not DEMO and os.getenv("TRAVEL_FEED_URL")),
            refunds=[
                dict(r)
                for r in c.execute(
                    "SELECT code,amount,status,note,created,fiscal FROM refunds ORDER BY created DESC"
                )
            ],
            activity=[
                dict(r)
                for r in c.execute(
                    "SELECT code,stamp,detail FROM activity ORDER BY id DESC LIMIT 250"
                )
            ],
            contacts=[
                r[0]
                for r in c.execute(
                    "SELECT email FROM accounts WHERE role='staff' ORDER BY email"
                )
            ],
            tours=tours(c, True),
            images=[r[0] for r in c.execute("SELECT id FROM media ORDER BY rowid DESC")]
            + IMAGES,
        )


class Change(Payload):
    outcome: Literal["", "Цена", "Сроки", "Маршрут", "Нет ответа", "Другое"] = ""
    cancellation: journey_ops.Consent | None = None
    version: int
    state: str
    memo: str = Field(default="", max_length=3000)
    manager: str = Field(default="", max_length=180)
    follow_up: int | None = Field(default=None, ge=0, le=4102444800)
    cost: int | None = Field(default=None, ge=0, le=500000000)
    expense: int = Field(default=0, ge=0, le=500000000)
    reference: str = Field(default="", max_length=100)
    reserve: StrictBool = False


@app.post("/api/orders/{code}/change")
def change(code: str, d: Change, request: Request):
    with db(True) as c:
        s = session(request, c)
        o = get(c, "SELECT * FROM orders WHERE code=?", code)
        employee = s["role"] == "staff"
        if not employee and not (
            owner(s, o) and d.state == "cancelled" and o["state"] in ("new", "contact")
        ):
            fail("Недостаточно прав.", 403)
        if not employee and d.state == "cancelled":
            journey_ops.check_quote(c, o, d.cancellation)
        if d.version != o["version"]:
            fail("Заявка уже изменена. Обновите список.", 409)
        fields = (
            d.model_dump(
                include={
                    "manager",
                    "follow_up",
                    "cost",
                    "expense",
                    "reference",
                    "memo",
                },
                exclude_unset=True,
            )
            if employee
            else {}
        )
        if (
            fields.get("manager")
            and not c.execute(
                "SELECT 1 FROM accounts WHERE email=? AND role='staff'", (d.manager,)
            ).fetchone()
        ):
            fail("Менеджер не найден.")
        reference = fields.get("reference", o["reference"])
        supplier_safety.check_transition(c, o, d.state, reference)
        if o["state"] in ("confirmed", "completed") and o["reference"] != reference:
            fail("Нельзя изменить номер подтверждённой брони.", 409)
        if d.state != o["state"]:
            if employee and o["state"] in ("new", "contact") and d.state == "cancelled":
                c.execute(
                    "INSERT INTO selection_outcomes(code,reason) VALUES(?,?)",
                    (code, d.outcome or "Без причины"),
                )
            trip_options.transition(c, o, d.state, s["user_id"])
            if d.state not in STATES[o["state"]]:
                fail("Недопустимый переход.")
            if (
                o["pay_key"]
                and (
                    not o["paid"]
                    or (d.state == "cancelled" and o["refunded"] < o["total"])
                )
                or finance.unsettled(c, code)
            ):
                fail("Сначала завершите сверку или возврат платежа.", 409)
            if d.state == "confirmed" and o["supplier"] and not reference:
                fail("Требуется номер брони от поставщика.", 409)
            if d.state == "completed" and o["refunded"] == o["total"]:
                fail("Сумма возвращена. Отмените бронь.", 409)
        if o["state"] in ("new", "contact") and o["paid"] and (d.reserve or d.state == "confirmed"):
            fail("Поздняя оплата требует сверки и возврата. Оформите новую заявку.",409)
        if d.reserve and (
            not employee or d.state not in ("new", "contact") or o["supplier"]
        ):
            fail("Резерв доступен сотруднику для открытой заявки на собственный тур.")
        if (d.state == "confirmed" and o["state"] != d.state) or d.reserve:
            t = get(c, "SELECT * FROM tours WHERE id=?", o["tour_id"])
            if (
                o["start"] < date.today().isoformat()
                or o["start"] not in json.loads(t["dates"])
                or not t["active"]
                or supply.stale(t, now())
            ):
                fail("Заезд недоступен или устарел.", 409)
            feed_history.public_prices(c,t,now())
            rate = supply.rate(t, o["start"])
            if rate["price"] * o["people"] != o["total"]:
                fail(
                    "Цена изменилась. Получите новую заявку с согласованной суммой.",
                    409,
                )
            if (
                supply.inventory(c, o["id"]).get((o["tour_id"], o["start"]), 0)
                + o["people"]
                > rate["capacity"]
            ):
                fail("Недостаточно мест. Проверьте другие брони.", 409)
        if d.state != o["state"]:
            c.execute(
                "INSERT INTO history(order_id,actor,stamp,state) VALUES(?,?,?,?)",
                (o["id"], s["user_id"], now(), d.state),
            )
        if d.reserve:
            fields["hold_until"] = now() + supply.HOLD_MIN * 60
        if d.state not in ("new", "contact"):
            fields["hold_until"] = 0
        names = {
            "manager": "ответственный",
            "reference": "номер поставщика",
            "expense": "расходы",
            "cost": "себестоимость",
            "memo": "заметка",
            "follow_up": "следующий контакт",
            "hold_until": "резерв",
        }
        changed = [names[k] for k, v in fields.items() if o[k] != v]
        if changed:
            c.execute(
                "INSERT INTO activity(code,actor,stamp,detail) VALUES(?,?,?,?)",
                (code, s["user_id"], now(), "Изменены поля — " + ", ".join(changed)),
            )
        fields.update(state=d.state, updated=now())
        c.execute(
            "UPDATE orders SET "
            + ",".join(k + "=?" for k in fields)
            + ",version=version+1 WHERE id=?",
            [*fields.values(), o["id"]],
        )
    return dict(ok=True)


@app.get("/api/admin/history/{code}")
def history(code: str, request: Request):
    with db() as c:
        staff_only(request, c)
        return [
            dict(r)
            for r in c.execute(
                """SELECT h.stamp,h.state,a.email FROM history h JOIN orders o ON o.id=h.order_id LEFT JOIN accounts a ON a.id=h.actor AND a.role='staff' WHERE o.code=? ORDER BY h.id""",
                (code,),
            )
        ]


class Requote(Payload):
    version: StrictInt


@app.post("/api/admin/orders/{code}/requote")
def withdraw_for_requote(code: str, d: Requote, request: Request):
    # Persist the fence before contacting Bank. On timeout keep both the
    # original reference and the fence until a verified response arrives.
    with db(True) as c:
        uid = staff_only(request, c)
        order = dict(get(c, "SELECT * FROM orders WHERE code=?", code))
        if not (DEMO and ext.backend() == "mango-demo" and ext.pay_ready()):
            fail("Можно отзывать только учебные счета Mango Bank.", 409)
        if (order["version"] != d.version or order["paid"] or not order["payment"]
                or order["state"] != "confirmed" or not (order["pay_key"] or "").startswith("travel-")):
            fail("Обновите заявку и проверьте статус счёта.", 409)
        if c.execute("INSERT OR IGNORE INTO metadata VALUES(?,?)",
                     ("requote:" + code, order["payment"])).rowcount:
            finance.audit(c, code, "Запрошен отзыв счёта перед заменой тура", uid)
    try:
        ext.mango_payment(order, withdraw=True)
    except Exception:
        fail("Отзыв не подтверждён. Проверьте платёж и обновите заявку.", 409)
    with db(True) as c:
        cur = get(c, "SELECT * FROM orders WHERE code=?", code)
        if cur["paid"] or cur["state"] != "confirmed" or cur["total"] != order["total"]:
            fail("Заявка изменилась. Проверьте платёж.", 409)
        if cur["pay_key"] or cur["payment"]:
            if cur["pay_key"] != order["pay_key"] or cur["payment"] != order["payment"]:
                fail("Изменился счёт. Требуется сверка.", 409)
            c.execute("""UPDATE orders SET pay_key=NULL,payment=NULL,pay_url=NULL,payment_started=NULL,
                         receipt_data=NULL,fiscal='',version=version+1,updated=? WHERE code=?""",
                      (now(), code))
            c.execute("INSERT OR REPLACE INTO metadata VALUES(?,?)",("withdrawn:"+code,order["payment"]))
            finance.audit(c, code, "Счёт отозван. До согласования другой цены оплата закрыта", uid)
    return {"withdrawn": True}


@app.post("/api/orders/{code}/payment")
def payment(code: str, request: Request):
    return process_payment(code, request, check_only=False)


@app.post("/api/orders/{code}/payment/check")
def check_payment(code: str, request: Request):
    return process_payment(code, request, check_only=True)


def process_payment(code, request, *, check_only):
    if not ext.pay_ready():
        fail("Оплата не настроена.", 503)
    limit(request, "payment", 35)
    with db(True) as c:
        s = session(request, c)
        order = get(c, "SELECT * FROM orders WHERE code=?", code)
        if not owner(s, order) and not (s["role"] == "staff" and order["pay_key"]):
            fail("Недостаточно прав.", 403)
        if held := trip_options.hold(c, code):
            if check_only:
                return {"paid": False, "status": "demo-hold", "hold": held}
            fail("Бронь использует учебный резерв. Откройте сервис поездки.", 409)
        if order["paid"]:
            return {"paid": True}
        if not check_only and c.execute(
            "SELECT 1 FROM metadata WHERE key=?", ("requote:" + code,)
        ).fetchone():
            fail("Цена на согласовании. Дождитесь предложения от сотрудника.", 409)
        # Returning from checkout (even via a stale URL) must never initiate a charge.
        if check_only and not order["payment"]:
            return {
                "paid": False,
                "status": "unknown" if order["pay_key"] else "inactive",
            }
        if order["state"] != "confirmed":
            fail("Ожидайте подтверждения.")
        # Finance verifies provider callbacks against the immutable invoice total.
        # Never issue that invoice again after the accounting documents diverge.
        if not check_only and travel_service.net(c, order) != order["total"]:
            fail("Стоимость изменена. До оплаты нужна сверка с менеджером.", 409)
        mango = ext.backend() == "mango-demo"
        if mango and order["total"] > 1000000:
            fail("Учебный счёт ограничен 1 000 000 ₽.")
        # Keep the route after a cancellation as well as across an uncertain POST.
        key = "route:" + order["code"]
        original = order["pay_key"]
        route = (
            ("mango-demo" if original.startswith("travel-") else "yookassa")
            if original
            else ext.backend()
        )
        c.execute("INSERT OR IGNORE INTO metadata VALUES(?,?)", (key, route))
        if (
            route != ext.backend()
            or c.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()[0]
            != route
        ):
            fail("Заявка закреплена за другим способом оплаты.", 409)
        if not order["pay_key"]:
            supplier_safety.bind_payee(c, order)
            order["pay_key"] = ("travel-" if mango else "") + secrets.token_hex(16)
            order["payment_started"] = now()
            receipt = finance.receipt(order, order["total"]) if not DEMO else None
            order["receipt_data"] = json.dumps(receipt) if receipt else None
            c.execute(
                "UPDATE orders SET pay_key=?,payment_started=?,receipt_data=? WHERE code=?",
                (
                    order["pay_key"],
                    order["payment_started"],
                    order["receipt_data"],
                    code,
                ),
            )
    result = finance.reconcile(order)
    if not owner(s, order):
        result.pop("url", None)
    return result


@app.post("/api/yookassa")
def hook(request: Request, update: dict):
    limit(request, "pay-hook", 300, 60)
    obj = update.get("object")
    if not isinstance(obj, dict):
        fail("Нет объекта.")
    return finance.webhook(update.get("event"), obj.get("id"))


class Refund(Payload):
    amount: int = Field(gt=0, le=120000000)
    note: str = Field(min_length=3, max_length=150)
    version: int


@app.post("/api/admin/refund/{code}")
def refund(request: Request, code: str, d: Refund):
    with db() as c:
        uid = staff_only(request, c)
    if not ext.pay_ready():
        fail("Оплата не настроена.", 503)
    return finance.begin_refund(code, d.amount, d.note, d.version, uid)


@app.post("/api/admin/refund/{code}/check")
def check_refund(request: Request, code: str):
    with db() as c:
        staff_only(request, c)
        r = finance.unsettled(c, code)
    if not r or not ext.pay_ready():
        fail("Возврат недоступен.")
    return finance.reconcile_refund(r["key"])


class Prompt(Payload):
    query: str = Field(min_length=2, max_length=500)
    draft: StrictBool = False
    people: int = Field(default=1, ge=1, le=12)
    start: str = Field(default="", max_length=10)
    category: str = Field(default="", max_length=80)
    min_nights: int = Field(default=1, ge=1, le=90)
    budget: int = Field(default=0, ge=0, le=10000000)


@app.post("/api/assistant")
def assistant(d: Prompt, request: Request):
    if not ext.ai_ready():
        fail("ИИ не подключён.", 503)
    limit(request, "ai", 10, 3600)
    with db() as c:
        if d.draft:
            staff_only(request, c)
            data = d.query
            task = "Составь небольшой черновик описания тура по указанным деталям. Только текст для каталога."
        else:
            catalog = assistant_checks.catalog_for(tours(c), d)
            if not catalog:
                return {"text": "На этих условиях свободных мест не найдено."}
            data = {"пожелания": d.query, "каталог": catalog}
            task = assistant_checks.INSTRUCTIONS
    try:
        answer = ext.generate(task, data)
    except Exception as exc:
        raise HTTPException(
            502, "Сервис ИИ не ответил. Попробуйте обычный поиск."
        ) from exc
    if d.draft:
        return {"text": answer}
    with db() as c:
        current = assistant_checks.catalog_for(tours(c), d)
    try:
        assistant_checks.check(answer, catalog, d.people)
        return {"text": assistant_checks.check(answer, current, d.people)}
    except ValueError as exc:
        raise HTTPException(409, "Предложение не прошло проверку по каталогу.") from exc


@app.get("/health")
def health():
    with db() as c:
        c.execute("SELECT id FROM tours LIMIT 1")
    return {"status": "ok"}


@app.get("/sw.js")
def sw():
    return FileResponse(BASE / "public/sw.js", media_type="text/javascript")


@app.get("/robots.txt")
def robots():
    return Response(
        "User-agent: *\n"
        + (
            "Disallow: /\n"
            if DEMO
            else "Disallow: /admin\nDisallow: /account\nDisallow: /api/\nDisallow: /mini\nDisallow: /favorites\n"
            + ("Sitemap: " + seo.origin() + "/sitemap.xml\n" if seo.origin() else "")
        ),
        media_type="text/plain",
    )


@app.get("/sitemap.xml")
def sitemap():
    if not seo.origin():
        fail("Карта сайта не опубликована.", 404)
    with db() as c:
        return Response(seo.sitemap(tours(c)), media_type="application/xml")


@app.get("/mini")
@app.get("/")
@app.get("/catalog")
@app.get("/account")
@app.get("/admin")
@app.get("/favorites")
@app.get("/tour/{tid}")
def site(request: Request, tid: int | None = None):
    title = "Mango Travel — каталог путешествий"
    desc = "Подберите тур по направлению, датам, длительности и стоимости. Программы по дням и заявка онлайн."
    cover = "phi-phi"
    if tid is not None:
        with db() as c:
            t = get(c, "SELECT * FROM tours WHERE id=? AND active=1", tid)
        title = t["title"] + " — Mango Travel"
        desc = t["description"][:185]
        cover = t["image"]
    with db() as c:
        if cover in travel_service.restricted_photos(c):
            cover = travel_service.PLACEHOLDER
    if cover.startswith("upload-"):
        cover_url = "/media/" + cover
    else:
        cover_url = "/static/img/" + cover + ".webp"
    path = request.url.path
    items = []
    if path in ("/", "/catalog") or tid is not None:
        with db() as c:
            items = [t for t in tours(c) if tid is None or t["id"] == tid]
    meta, content = seo.fallback(items, tid, path)
    if path == "/mini" and mini.enabled():
        meta += '<script src="https://telegram.org/js/telegram-web-app.js"></script>'
    values = dict(
        title=html.escape(title),
        desc=html.escape(desc),
        image=html.escape(seo.origin() + cover_url),
        meta=meta,
        content=content,
    )
    page = re.sub(
        r"{{(image|title|desc|meta|content)}}",
        lambda m: values[m[1]],
        (BASE / "index.html").read_text(),
    )
    return HTMLResponse(page)


@app.get("/media/{key}")
def image(request: Request, key: str):
    with db() as c:
        if key == travel_service.PLACEHOLDER or travel_service.hidden_from(c, request, session, key):
            return travel_service.fallback_photo()
        row = get(c, "SELECT content FROM media WHERE id=?", key)
    return Response(row["content"], media_type="image/webp")


@app.post("/api/admin/photo")
def upload(
    request: Request, raw: Annotated[bytes, Body(media_type="application/octet-stream")]
):
    with db() as c:
        staff_only(request, c)
    try:
        with Image.open(BytesIO(raw), formats=["JPEG", "WEBP", "PNG"]) as im:
            if (
                im.width * im.height > 16000000
                or min(im.size) < 180
                or getattr(im, "is_animated", False)
            ):
                fail("Нужна фотография от 180 пикселей, до 16 мегапикселей.")
            im.thumbnail((1600, 1600))
            pic = ImageOps.exif_transpose(im).convert("RGB")
            pic.info.clear()
            buf = BytesIO()
            pic.save(buf, "WEBP", quality=84)
    except HTTPException:
        raise
    except Exception:
        fail("Ожидается фотография JPEG, PNG или WebP.")
    binary = buf.getvalue()
    name = "upload-" + hashlib.sha256(binary).hexdigest()[:32]
    with db(True) as c:
        staff_only(request, c)
        c.execute("INSERT OR IGNORE INTO media VALUES(?,?)", (name, binary))
    return dict(image=name)


@app.post("/api/telegram")
def telegram(request: Request, update: dict):
    token = os.getenv("TG_WEBHOOK_SECRET", "")
    if (
        DEMO
        or len(token) < 24
        or not os.getenv("TG_BOT_TOKEN")
        or not os.getenv("TRAVEL_ORIGIN", "").startswith("https://")
    ):
        fail("Сервис отключён.", 404)
    if not secrets.compare_digest(
        request.headers.get("X-Telegram-Bot-Api-Secret-Token", "").encode(),
        token.encode(),
    ):
        fail("Доступ запрещён.", 403)
    message = update.get("message")
    if not isinstance(message, dict):
        return dict(ok=True)
    chat = message.get("chat")
    if (
        not isinstance(chat, dict)
        or chat.get("type") != "private"
        or type(chat.get("id")) is not int
        or not isinstance(message.get("text"), str)
        or not message["text"].strip()
        or type(update.get("update_id")) is not int
    ):
        return dict(ok=True)
    text = message["text"].strip().lower()
    if text in ["/start", "/help", "/tours"]:
        text = ""
    key = "tg:" + str(update["update_id"])
    with db(True) as c:
        c.execute("DELETE FROM limits WHERE expires<=?", (now(),))
        if not c.execute(
            "INSERT OR IGNORE INTO limits VALUES(?,?,1)", (key, now() + 86400)
        ).rowcount:
            return dict(ok=True)
        reminder = trip_options.bot_reminder(c, chat["id"])
        results = [
            t
            for t in tours(c)
            if any(t["slots"].values())
            and text in (t["country"] + " " + t["place"] + " " + t["title"]).lower()
        ][:5]
    for tour in results:
        tour["price"] = min(
            supply.rate(tour, d)["price"] for d, n in tour["slots"].items() if n
        )
    if not ext.bot_reply(chat["id"], results, review_pause=reminder):
        with db(True) as c:
            c.execute("DELETE FROM limits WHERE k=?", (key,))
        fail("Попробуйте позже.", 503)
    return dict(ok=True)


class InitData(Payload):
    raw: str = Field(max_length=8192, min_length=1)


@app.post("/api/mini")
def mini_session(request: Request, response: Response, d: InitData):
    if not mini.enabled():
        fail("Mini App отключено.", 404)
    limit(request, "mini", 40)
    with db(True) as c:
        old = session(request, c)
        if old["role"] and not old.get("telegram_id"):
            fail("Сначала выйдите из текущей учётной записи.", 409)
        uid = mini.account(c, d.raw)
        transfer_guest(c, old, uid)
        issue(c, response, request, uid, 86400)
    return dict(ok=True)


@app.post("/api/admin/samo")
def search_partner(request: Request, d: supply.SamoQuery):
    with db() as c:
        staff_only(request, c)
    if not supply.samo_enabled():
        fail("САМО-тур не настроен.", 503)
    limit(request, "samo", 30)
    try:
        return supply.search_samo(d)
    except Exception:
        fail(
            "Поставщик не вернул список. Проверьте коды страны, валюты и города, даты и настройки.",
            502,
        )


@app.post("/api/admin/feed")
def import_offers(request: Request, d: supply.Feed, revision: str | None = None, approve: bool = False):
    with db() as c:
        staff_only(request, c)
    try:
        return supply.apply_feed(d, revision, approve=approve)
    except ValueError as err:
        fail(str(err), 409)


@app.post("/api/admin/jobs/{name}")
def trigger(request: Request, name: str):
    with db() as c:
        staff_only(request, c)
    if name not in jobs.schedule():
        fail("Задача отключена.", 404)
    limit(request, "manual-job", 12)
    try:
        result = jobs.run(name, force=True)
    except Exception:
        fail("Не удалось выполнить задачу. Проверьте настройки.", 502)
    if not result:
        fail("Задача уже выполняется.", 409)
    return result


@app.post("/api/admin/retry/{item}")
def retry(request: Request, item: int):
    with db(True) as c:
        staff_only(request, c)
        if not c.execute(
            "UPDATE deliveries SET due=?,attempts=0 WHERE id=? AND sent IS NULL AND due IS NULL",
            (now(), item),
        ).rowcount:
            fail("Запись не найдена.", 404)
    return dict(ok=True)


@app.get("/api/orders/{code}/file/{kind}")
def document(request: Request, code: str, kind: str):
    with db() as c:
        o = get(c, "SELECT * FROM orders WHERE code=?", code)
        s = session(request, c)
        if not owner(s, o) and s["role"] != "staff":
            fail("Недостаточно прав.", 403)
        if kind not in ("contract", "voucher", "calendar"):
            fail("Файл не найден.", 404)
        if o["state"] not in ("completed", "confirmed") and not (
            kind == "contract" and s["role"] == "staff" and o["state"] != "cancelled"
        ):
            fail("Сначала подтвердите бронь.", 409)
        if kind == "voucher":
            o["logistics"] = trip_dialog.details(c,o["id"])
    cal = kind == "calendar"
    payload = documents.calendar(o) if cal else documents.pdf(o, kind)
    if kind == "voucher":
        # Validate status and ownership again after rendering the PDF.
        with db(True) as c:
            fresh = get(c, "SELECT * FROM orders WHERE code=?", code)
            current = session(request, c)
            if not owner(current, fresh) and current["role"] != "staff":
                fail("Недостаточно прав.", 403)
            if fresh["version"] != o["version"] or fresh["state"] not in ("confirmed", "completed"):
                fail("Статус брони изменился. Обновите страницу.", 409)
            supplier_safety.issue_voucher(c, code)
    name = code + "-" + kind + (".ics" if cal else ".pdf")
    return Response(
        payload,
        media_type="text/calendar" if cal else "application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


class Preferences(Payload):
    query: str = Field(default="", max_length=80)
    category: str = Field(default="", max_length=80)
    start: str = Field(default="", max_length=10)
    people: int = Field(default=1, ge=1, le=12)
    budget: int = Field(default=0, ge=0, le=10000000)
    min_nights: int = Field(default=1, ge=1, le=90)


@app.post("/api/recommend")
def recommend(request: Request, d: Preferences):
    limit(request, "match", 60, 60)
    with db() as c:
        catalog = tours(c)
    fields = ("id", "title", "country", "nights", "price", "best_date", "score")
    return [
        {k: t[k] for k in fields}
        for t in matching.ranked(catalog, **d.model_dump())[:5] if not t["confirm_country"]
    ]


class DetailedPreferences(Preferences):
    excluded: list[tuple[str, str]] = Field(default_factory=list, max_length=30)


@app.post("/api/recommend/detail")
def recommend_detail(request: Request, d: DetailedPreferences):
    limit(request, "match", 60, 60)
    with db() as c:
        catalog = tours(c)
    criteria = d.model_dump(exclude={"query"})
    ranked = matching.ranked(catalog, d.query, **criteria)
    fields = ("id", "title", "place", "country", "nights", "price", "best_date", "hints", "confirm_country")
    return {
        "items": [{**{k: t[k] for k in fields},"region":t.get("region",""),"district":t.get("district","")} for t in ranked[:5]],
        "correction": None if ranked else matching.suggest_layout(catalog, d.query, **criteria),
    }


tour_ops.register(app, staff_only, session, owner)
analytics_ops.register(app, staff_only)
supplier_safety.register(app, staff_only, session, owner)
travel_service.register(app, staff_only, session, owner)
rental.register(app, staff_only, session, owner)
waitlist.register(app,session,get,limit)
trip_dialog.register(app,session,owner,limit)
feed_history.register(app,staff_only,get)
editorial.register(app,staff_only,session,get,limit)
journey_ops.register(app, staff_only, session, owner, limit)
trip_chat.register(app, session, staff_only)
requotes.register(app,staff_only,session,owner,get,now)
briefing.register(app, staff_only, session, owner, limit)
group_travel.register(app, db, session, limit)
room_swap.register(app, db, staff_only, session, owner)
