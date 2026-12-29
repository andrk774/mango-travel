"""In-app notices, campaign approvals and privacy-minimised agency reports."""

import json
import sqlite3
import time
from datetime import date
from io import BytesIO
from typing import Literal

from fastapi import Body, HTTPException, Request, Response
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field

import supply
from storage import db

RETENTION = 7 * 86400


class Exact(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Campaign(Exact):
    tour_id: int = Field(gt=0, le=2147483647)
    version: int = Field(ge=1, le=2147483647)
    title: str = Field(min_length=3, max_length=100)
    until: date


class Export(Exact):
    kind: Literal["clients", "orders"]
    records: int = Field(ge=0, le=2147483647, strict=True)


class Review(Exact):
    revision: int = Field(gt=0, le=9223372036854775807, strict=True)


class Followup(Exact):
    action: Literal["mute", "resume", "seen", "remove"]
    revision: int | None = Field(
        default=None, gt=0, le=9223372036854775807, strict=True
    )


def today():
    return date.today().isoformat()


def now():
    return int(time.time())


def promotions(c):
    # A changed product must be re-approved before reusing a marketing claim.
    return {
        r["tour_id"]: {
            "source": str(r["id"]),
            "text": r["title"],
            "until": r["until_day"],
        }
        for r in c.execute(
            """SELECT p.* FROM tour_campaigns p JOIN tours t ON p.tour_id=t.id
             WHERE p.closed_at IS NULL AND p.until_day>=?
             AND t.version=p.tour_version AND t.active=1""",
            (today(),),
        )
    }


def available(order):
    return (
        order["state"] in ("new", "contact", "confirmed") and order["start"] >= today()
    )


def reminders(c, order):
    if not available(order):
        return None
    r = c.execute(
        """SELECT requested,notice,uploaded,muted,checked,
          (SELECT a.rowid FROM travel_attachments a WHERE a.code=f.code AND a.expires>?) AS revision
          FROM travel_followup f WHERE f.code=?""",
        (now(), order["code"]),
    ).fetchone()
    muted = bool(r and r["muted"])
    requested = bool(r and r["requested"] and not r["uploaded"])
    days = (date.fromisoformat(order["start"]) - date.today()).days
    # Only the owner's current request can render a notice. No durable outbound
    # queue means cancelled or already completed trips cannot generate mail.
    return {
        "muted": muted,
        "requested": requested,
        "stored": bool(r and r["revision"]),
        "revision": r["revision"] if r else None,
        "uploaded": bool(r and r["uploaded"]),
        "checked": bool(r and r["checked"]),
        "remind": requested and not muted and not r["notice"],
        "memo": not muted and order["state"] == "confirmed" and 0 <= days <= 3,
    }


def attachment(raw):
    """Discard filenames, comments, ICC and camera/location metadata."""
    if not 0 < len(raw) <= 4194304:
        raise HTTPException(413, "Размер изображения должен быть от 1 байта до 4 МБ.")
    try:
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG")) as image:
            if image.width * image.height > 8_000_000 or getattr(
                image, "is_animated", False
            ):
                raise ValueError
            image.thumbnail((1500, 1500))
            output = BytesIO()
            ImageOps.exif_transpose(image).convert("RGB").save(
                output, "JPEG", quality=85
            )
            return output.getvalue()
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(
            422, "Нужен снимок JPEG или PNG до 8 мегапикселей."
        ) from exc


def summary(c):
    requests = c.execute(
        """SELECT count(*) AS asked, count(notice) AS reminded,
        count(uploaded) FILTER (WHERE notice IS NOT NULL) AS after_notice,
        count(uploaded) FILTER (WHERE notice IS NULL) AS without_notice,
        count(opted_out) AS opt_out FROM travel_followup WHERE requested IS NOT NULL"""
    ).fetchone()
    pending = [
        dict(r)
        for r in c.execute(
            """SELECT o.code,o.title,o.start,p.provider,p.amount FROM compare_policies p
                JOIN orders o ON o.id=p.order_id
                WHERE o.state IN ('new','contact','confirmed') AND p.status='pending'
                ORDER BY o.start, o.id"""
        )
    ]
    files = [
        dict(r)
        for r in c.execute(
            """SELECT o.code,o.start,f.requested,f.uploaded,f.checked,
                a.expires, a.rowid AS revision FROM travel_followup f JOIN orders o ON o.code=f.code
                LEFT JOIN travel_attachments a ON a.code=f.code AND a.expires>?
                WHERE f.requested IS NOT NULL AND f.checked IS NULL
                AND o.state IN ('new','contact','confirmed') ORDER BY o.start,o.id""",
            (now(),),
        )
    ]
    return {"requests": dict(requests), "files": files, "policies": pending}


def audit(c, actor, event, records=0):
    c.execute(
        "INSERT INTO travel_audit(subject,event,records) VALUES(?,?,?)",
        (actor, event, records),
    )


def office_status(c, actor, orders):
    # The CSV action also logs a client-reported count. Independently record
    # access to the underlying records on the server, at most once per 5 min.
    if (
        len(orders) >= 50
        and not c.execute(
            "SELECT 1 FROM travel_audit WHERE event='bulk' AND subject=? AND stamp>?",
            (actor, now() - 300),
        ).fetchone()
    ):
        audit(c, actor, "bulk", len(orders))
    requests = {
        r["code"]: r["status"]
        for r in c.execute(
            """SELECT f.code, CASE WHEN f.checked IS NOT NULL THEN 'checked'
               WHEN f.uploaded IS NULL THEN 'requested'
               WHEN a.expires>? THEN 'stored' ELSE 'expired' END AS status
               FROM travel_followup f LEFT JOIN travel_attachments a ON a.code=f.code
               WHERE f.requested IS NOT NULL""",
            (now(),),
        )
    }
    for item in orders:
        item["ticket"] = requests.get(item["code"])


def record_samo(state):
    with db(True) as c:
        c.execute(
            "INSERT OR REPLACE INTO supplier_checks VALUES('samo',?,?)",
            (now(), state),
        )


def supplier_status(c):
    """Report the last observation. Never treat stale input as zero capacity."""
    status = []
    used = supply.inventory(c)
    missing = {
        r[0]: r[1]
        for r in c.execute("SELECT feed_key,missing_since FROM price_observations")
    }
    feed = c.execute("SELECT error FROM jobs WHERE name='feed'").fetchone()
    for t in c.execute(
        "SELECT * FROM tours WHERE supplier<>'' ORDER BY supplier,title"
    ):
        stamp = t["synced_at"]
        if not t["feed_key"]:
            state = "manual"
        elif feed and feed["error"]:
            state = "feed_failed"
        elif not stamp or supply.stale(t, now()):
            state = "stale"
        else:
            t = dict(t)
            t["rates"] = json.loads(t["rates"])
            free = any(
                d >= today()
                and supply.rate(t, d)["capacity"] > used.get((t["id"], d), 0)
                for d in json.loads(t["dates"])
            )
            state = "available" if free else "empty"
        status.append(
            {
                "title": t["title"],
                "supplier": t["supplier"],
                "missing_since": missing.get(t["feed_key"]),
                "state": state,
                "stamp": stamp,
            }
        )
    check = c.execute("SELECT * FROM supplier_checks WHERE service='samo'").fetchone()
    status.append(
        {
            "title": "Последний поиск",
            "supplier": "САМО-тур",
            "state": (
                "disabled"
                if not supply.samo_enabled()
                else check["state"]
                if check
                else "unknown"
            ),
            "stamp": check["stamp"] if check else None,
        }
    )
    return status


def dashboard(c):
    from compare import report

    campaigns = [
        dict(r)
        for r in c.execute(
            """SELECT p.id,p.tour_id,t.title AS tour,p.title,p.until_day,
            p.approved_at,p.closed_at,a.email AS approver,
            (t.version=p.tour_version AND t.active=1 AND p.until_day>=? AND
             p.closed_at IS NULL) AS active
            FROM tour_campaigns p JOIN tours t ON t.id=p.tour_id
            JOIN accounts a ON a.id=p.approved_by ORDER BY p.id DESC""",
            (today(),),
        )
    ]
    events = [
        dict(r)
        for r in c.execute("""SELECT * FROM travel_audit ORDER BY id DESC LIMIT 100""")
    ]
    return dict(
        campaigns=campaigns,
        events=events,
        suppliers=supplier_status(c),
        results=report(c),
        **summary(c),
    )


def register(app, staff_only, session, owner):
    def active_order(c, req, code, staff=False):
        if staff:
            staff_only(req, c)
        order = c.execute(
            "SELECT id,code,state,start,user_id,guest FROM orders WHERE code=?", (code,)
        ).fetchone()
        if not order or (not staff and not owner(session(req, c), order)):
            raise HTTPException(404, "Заявка не найдена.")
        if not available(order):
            raise HTTPException(409, "Заявка закрыта или дата выезда прошла.")
        return order

    @app.get("/api/admin/agency")
    def overview(request: Request):
        with db() as c:
            staff_only(request, c)
            return dashboard(c)

    @app.post("/api/admin/agency/export")
    def exported(request: Request, d: Export):
        with db(True) as c:
            uid = staff_only(request, c)
            audit(c, uid, "csv_" + d.kind, d.records)
        return {"ok": True}

    @app.post("/api/admin/agency/campaign")
    def approve(request: Request, d: Campaign):
        with db(True) as c:
            uid = staff_only(request, c)
            row = c.execute(
                "SELECT version,active FROM tours WHERE id=?", (d.tour_id,)
            ).fetchone()
            if not row or not row["active"] or row["version"] != d.version:
                raise HTTPException(409, "Опубликуйте тур и обновите страницу.")
            if d.until < date.today():
                raise HTTPException(422, "Укажите сегодняшнюю или будущую дату.")
            try:
                cur = c.execute(
                    """INSERT INTO tour_campaigns(tour_id,tour_version,title,until_day,approved_by,approved_at)
                    VALUES(?,?,?,?,?,?)""",
                    (d.tour_id, d.version, d.title, d.until.isoformat(), uid, now()),
                )
            except sqlite3.IntegrityError as exc:
                raise HTTPException(
                    409, "Сначала закройте предыдущую акцию тура."
                ) from exc
            return {"id": cur.lastrowid}

    @app.post("/api/admin/agency/campaign/{item}/close")
    def close(request: Request, item: int):
        with db(True) as c:
            staff_only(request, c)
            if not c.execute(
                "UPDATE tour_campaigns SET closed_at=? WHERE id=? AND closed_at IS NULL",
                (now(), str(item)),
            ).rowcount:
                raise HTTPException(409, "Акция уже закрыта или не найдена.")
        return {"ok": True}

    @app.post("/api/admin/agency/{code}/issued")
    def issued(request: Request, code: str):
        with db(True) as c:
            order = active_order(c, request, code, staff=True)
            if (
                order["state"] != "confirmed"
                or not c.execute(
                    """UPDATE compare_policies SET status='issued'
                WHERE order_id=? AND status='pending'""",
                    (order["id"],),
                ).rowcount
            ):
                raise HTTPException(
                    409, "Нужна подтверждённая бронь с ожидающим полисом."
                )
            c.execute(
                "INSERT INTO activity(code,actor,stamp,detail) VALUES(?,?,?,?)",
                (
                    code,
                    staff_only(request, c),
                    now(),
                    "Сотрудник отметил подтверждение полиса",
                ),
            )
        return {"ok": True}

    @app.post("/api/admin/agency/{code}/request")
    def ask(request: Request, code: str):
        with db(True) as c:
            active_order(c, request, code, staff=True)
            if not c.execute(
                """INSERT INTO travel_followup(code,requested) VALUES(?,?)
                ON CONFLICT(code) DO UPDATE SET requested=excluded.requested,
                 uploaded=NULL,notice=NULL,checked=NULL
                WHERE requested IS NULL OR (checked IS NULL AND uploaded IS NOT NULL
                 AND NOT EXISTS(SELECT 1 FROM travel_attachments a WHERE a.code=? AND a.expires>?))""",
                (code, now(), code, now()),
            ).rowcount:
                raise HTTPException(409, "Запрос уже отправлен или документ проверен.")
        return {"ok": True}

    @app.post("/api/orders/{code}/followup")
    def settings(request: Request, code: str, d: Followup):
        with db(True) as c:
            order = active_order(c, request, code)
            current = reminders(c, order)
            if d.action == "seen":
                if current["remind"]:
                    c.execute(
                        "UPDATE travel_followup SET notice=? WHERE code=?",
                        (now(), code),
                    )
            elif d.action == "remove":
                if not current["stored"] or d.revision != current["revision"]:
                    raise HTTPException(409, "Талон уже удалён.")
                c.execute("DELETE FROM travel_attachments WHERE code=?", (code,))
                c.execute(
                    "UPDATE travel_followup SET uploaded=NULL WHERE code=?", (code,)
                )
            else:
                muted = d.action == "mute"
                c.execute(
                    """INSERT INTO travel_followup(code,muted,opted_out) VALUES(?,?,?)
                    ON CONFLICT(code) DO UPDATE SET muted=excluded.muted,
                    opted_out=coalesce(travel_followup.opted_out,excluded.opted_out)""",
                    (code, int(muted), now() if muted else None),
                )
            return reminders(c, order)

    @app.post("/api/orders/{code}/attachment")
    def upload(
        request: Request,
        code: str,
        raw: bytes = Body(media_type="application/octet-stream"),
    ):
        def verify(c):
            order = active_order(c, request, code)
            if not reminders(c, order)["requested"]:
                raise HTTPException(409, "Нет активного запроса на загрузку.")

        with db() as c:
            verify(c)
        photo = attachment(raw)
        with db(True) as c:
            verify(c)
            c.execute(
                "INSERT OR REPLACE INTO travel_attachments(code,expires,photo) VALUES(?,?,?)",
                (code, now() + RETENTION, photo),
            )
            c.execute(
                "UPDATE travel_followup SET uploaded=? WHERE code=?", (now(), code)
            )
        return {"ok": True}

    @app.get("/api/admin/agency/{code}/attachment")
    def read_attachment(request: Request, code: str, revision: int):
        with db(True) as c:
            active_order(c, request, code, staff=True)
            row = c.execute(
                "SELECT photo FROM travel_attachments WHERE code=? AND expires>? AND rowid=?",
                (code, now(), str(revision)),
            ).fetchone()
            if not row:
                raise HTTPException(404, "Талон не найден.")
            audit(c, staff_only(request, c), "review", 1)
            return Response(row["photo"], media_type="image/jpeg")

    @app.post("/api/admin/agency/{code}/checked")
    def finish(request: Request, code: str, d: Review):
        with db(True) as c:
            active_order(c, request, code, staff=True)
            if not c.execute(
                "DELETE FROM travel_attachments WHERE code=? AND expires>? AND rowid=?",
                (code, now(), d.revision),
            ).rowcount:
                raise HTTPException(
                    409, "Талон был заменён или удалён. Обновите данные."
                )
            c.execute(
                "UPDATE travel_followup SET checked=? WHERE code=?", (now(), code)
            )
        return {"ok": True}
