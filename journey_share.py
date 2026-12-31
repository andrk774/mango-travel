"""Narrow, revocable scopes for travel companions, bus guides and supplier agents."""

import hashlib
import io
import json
import secrets
from typing import Literal
from PIL import Image, ImageOps
from fastapi import HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
import storage

SCHEMA = """
CREATE TABLE IF NOT EXISTS journey_grants(
 id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL REFERENCES orders(code) ON DELETE CASCADE,
 issuer INTEGER NOT NULL REFERENCES accounts ON DELETE CASCADE,
 recipient INTEGER REFERENCES accounts ON DELETE CASCADE, scope TEXT NOT NULL,
 seat INTEGER NOT NULL, token TEXT UNIQUE, identity TEXT NOT NULL, until_ts INTEGER NOT NULL,
 UNIQUE(code,scope,seat));
CREATE INDEX IF NOT EXISTS grant_recipient ON journey_grants(recipient);
CREATE TABLE IF NOT EXISTS journey_packets(
 event INTEGER NOT NULL REFERENCES journey_events ON DELETE CASCADE,
 part TEXT NOT NULL CHECK(part IN ('ticket','permit','insurance')),
 body BLOB NOT NULL, expires INTEGER NOT NULL, PRIMARY KEY(event,part));
CREATE TABLE IF NOT EXISTS journey_photos(
 id INTEGER PRIMARY KEY AUTOINCREMENT, event INTEGER NOT NULL REFERENCES journey_events ON DELETE CASCADE,
 body BLOB NOT NULL, expires INTEGER NOT NULL);
"""


def require(ok, msg="Доступ закрыт", status=403):
    if not ok:
        raise HTTPException(status, msg)


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: Literal["boarding", "passenger", "agent"]
    seat: int = Field(default=0, ge=0, le=12, strict=True)
    revoke: bool = False


class Redeem(BaseModel):
    token: str = Field(min_length=20, max_length=90)


class Seats(BaseModel):
    seats: list[int] = Field(min_length=1, max_length=12, strict=True)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def read_grants(c, uid):
    return c.execute(
        """SELECT g.*,o.supplier,o.start,o.title,o.state,o.people FROM journey_grants g
    JOIN orders o ON o.code=g.code JOIN accounts i ON g.issuer=i.id
    WHERE i.role='staff' AND g.recipient=? AND g.until_ts>unixepoch() AND o.state IN ('confirmed','completed')
    AND g.identity=o.supplier AND g.seat<=o.people ORDER BY g.id DESC""",
        (uid,),
    ).fetchall()


Part = Literal["ticket", "permit", "insurance"]


def packet_files(c, event):
    return [
        r[0]
        for r in c.execute(
            "SELECT part FROM journey_packets WHERE event=? AND expires>unixepoch() ORDER BY part",
            (event,),
        )
    ]


def share_info(c, uid, stats):
    rows = []
    metrics = None
    for grant in read_grants(c, uid):
        code = grant["code"]
        payload = dict(id=grant["id"], scope=grant["scope"], until=grant["until_ts"])
        if grant["scope"] == "agent":
            if metrics is None:
                metrics = stats(c)["agents"]
            name = grant["supplier"]
            payload.update(supplier=name, balance=metrics.get(name, [0] * 6)[:4])
        elif grant["scope"] == "boarding":
            if grant["state"] != "confirmed":
                continue
            payload.update(
                start=grant["start"],
                title=grant["title"],
                people=grant["people"],
                boarded=[
                    x[0]
                    for x in c.execute(
                        "SELECT seat FROM journey_boarding WHERE code=?", (code,)
                    )
                ],
            )
        else:
            packet = None
            voucher = None
            for ev in c.execute(
                """SELECT id,kind,payload FROM journey_events WHERE code=? AND kind IN ('documents','voucher') ORDER BY id DESC""",
                (code,),
            ):
                p = json.loads(ev["payload"])
                if (
                    ev["kind"] == "documents"
                    and not packet
                    and p["seat"] == grant["seat"]
                ):
                    packet = {k: p[k] for k in ("permit", "insurance", "ticket", "due")}
                    packet.update(event=ev["id"], files=packet_files(c, ev["id"]))
                if ev["kind"] == "voucher" and not voucher:
                    voucher = {
                        k: p[k]
                        for k in ("hotel", "address", "contact", "meeting", "end")
                    }
                if packet and voucher:
                    break
            payload.update(
                start=grant["start"],
                title=grant["title"],
                seat=grant["seat"],
                packet=packet,
                voucher=voucher,
            )
        rows.append(payload)
    return rows


def photo_info(c, code):
    return [
        dict(r)
        for r in c.execute(
            """SELECT p.id,p.event,p.expires FROM journey_photos p JOIN journey_events e ON e.id=p.event WHERE e.code=? AND p.expires>unixepoch()""",
            (code,),
        )
    ]


def compress(f):
    try:
        with Image.open(f, formats=["JPEG", "PNG"]) as src:
            if src.width * src.height > 8_000_000:
                raise ValueError()
            src = ImageOps.exif_transpose(src).convert("RGB")
            src.thumbnail((1600, 1600))
            src.info.clear()
            out = io.BytesIO()
            src.save(out, format="JPEG", quality=85)
            if out.tell() > 1_500_000:
                raise ValueError()
            return out.getvalue()
    except (ValueError, TypeError, OSError, SyntaxError, Image.DecompressionBombError):
        raise HTTPException(
            422, "Нужен снимок JPEG или PNG до 8 мегапикселей."
        ) from None


def register(app, staff_only, session, owner, booking, stats):
    @app.post("/api/journey/{code}/grant")
    def grant(request: Request, code: str, d: Grant):
        with storage.db(True) as c:
            staff_only(request, c)
            uid = session(request, c)["user_id"]
            o = booking(c, code)
            seat = d.seat if d.scope == "passenger" else 0
            c.execute(
                "DELETE FROM journey_grants WHERE code=? AND scope=? AND seat=?",
                (code, d.scope, seat),
            )
            if d.revoke:
                return dict(revoked=True)
            require(
                o["state"] in ("confirmed", "completed")
                and (d.scope != "passenger" or 1 <= seat <= o["people"])
                and (
                    d.scope != "agent"
                    or (o["supplier"] and o["supplier"] != "Собственные туры")
                )
                and (d.scope != "boarding" or o["state"] == "confirmed"),
                "Проверьте статус, поставщика и номер места.",
                409,
            )
            token = secrets.token_urlsafe(24)
            c.execute(
                """INSERT INTO journey_grants(code,issuer,scope,seat,token,identity,until_ts) VALUES(?,?,?,?,?,?,unixepoch()+900)""",
                (code, uid, d.scope, seat, digest(token), o["supplier"]),
            )
            return dict(token=token)

    @app.post("/api/journey-share")
    def redeem(request: Request, d: Redeem):
        with storage.db(True) as c:
            s = session(request, c)
            require(s["role"] == "client" and s["user_id"])
            old = c.execute(
                "UPDATE journey_grants SET recipient=?,token=NULL,until_ts=unixepoch()+86400 WHERE token=? AND until_ts>unixepoch() RETURNING id",
                (s["user_id"], digest(d.token)),
            ).fetchone()
            require(
                old and any(g["id"] == old[0] for g in read_grants(c, s["user_id"]))
            )
            return share_info(c, s["user_id"], stats)

    @app.post("/api/journey-share/{item}")
    def boarding(request: Request, item: int, d: Seats):
        with storage.db(True) as c:
            s = session(request, c)
            require(s["role"] == "client" and s["user_id"])
            g = next(
                (
                    v
                    for v in read_grants(c, s["user_id"])
                    if v["id"] == item
                    and v["scope"] == "boarding"
                    and v["state"] == "confirmed"
                ),
                None,
            )
            require(g and all(1 <= k <= g["people"] for k in d.seats))
            c.executemany(
                "INSERT OR IGNORE INTO journey_boarding(code,seat,stamp,actor) VALUES(?,?,unixepoch(),?)",
                [(g["code"], seat, s["user_id"]) for seat in d.seats],
            )
            return share_info(c, s["user_id"], stats)

    def packet_event(c, code, event, part, seat=None):
        require(0 < event < 2**63)
        record = c.execute(
            """
            SELECT e.payload FROM journey_events e JOIN orders o ON o.code=e.code
            WHERE e.code=? AND e.id=? AND e.kind='documents' AND o.state IN ('confirmed','completed')
              AND json_extract(e.payload,'$.seat')<=o.people
              AND NOT EXISTS (SELECT 1 FROM journey_events newer WHERE newer.code=e.code
                  AND newer.kind='documents' AND newer.id>e.id
                  AND json_extract(newer.payload,'$.seat')=json_extract(e.payload,'$.seat'))
            """,
            (code, event),
        ).fetchone()
        require(record)
        payload = json.loads(record[0])
        require(payload[part] and (seat is None or seat == payload["seat"]))

    @app.post("/api/journey/{code}/packet/{event}/{part}")
    def upload_packet(
        request: Request, code: str, event: int, part: Part, file: UploadFile
    ):
        with storage.db() as c:
            staff_only(request, c)
            packet_event(c, code, event, part)
        body = compress(file.file)
        with storage.db(True) as c:
            staff_only(request, c)
            packet_event(c, code, event, part)
            c.execute(
                "INSERT OR REPLACE INTO journey_packets VALUES(?,?,?,unixepoch()+604800)",
                (event, part, body),
            )
        return {"saved": True}

    @app.post("/api/journey/{code}/packet/{event}/{part}/remove")
    def remove_packet(request: Request, code: str, event: int, part: Part):
        with storage.db(True) as c:
            staff_only(request, c)
            packet_event(c, code, event, part)
            c.execute(
                "DELETE FROM journey_packets WHERE event=? AND part=?", (event, part)
            )
        return {"removed": True}

    @app.get("/api/journey-share/{item}/packet/{event}/{part}")
    def download_packet(request: Request, item: int, event: int, part: Part):
        with storage.db() as c:
            actor = session(request, c)
            require(actor["role"] == "client" and actor["user_id"])
            grant = next(
                (
                    g
                    for g in read_grants(c, actor["user_id"])
                    if g["id"] == item and g["scope"] == "passenger"
                ),
                None,
            )
            require(grant)
            packet_event(c, grant["code"], event, part, grant["seat"])
            row = c.execute(
                "SELECT body FROM journey_packets WHERE event=? AND part=? AND expires>unixepoch()",
                (event, part),
            ).fetchone()
            require(row)
            return Response(
                row[0],
                media_type="image/jpeg",
                headers={
                    "Content-Disposition": f'attachment; filename="{part}-{grant["seat"]}.jpg"'
                },
            )

    def validate(c, request, code, event):
        s = session(request, c)
        o = booking(c, code)
        require(s["role"] == "staff" or s["user_id"] and owner(s, o))
        require(0 < event < 2**63)
        row = c.execute(
            "SELECT kind,payload FROM journey_events WHERE id=? AND code=? AND kind IN ('documents','luggage')",
            (event, code),
        ).fetchone()
        require(row and (row[0] == "luggage" or json.loads(row[1]).get("until")))
        return s

    @app.post("/api/journey/{code}/scan/{event}")
    def scan(request: Request, code: str, event: int, file: UploadFile):
        with storage.db() as c:
            validate(c, request, code, event)
        body = compress(file.file)
        with storage.db(True) as c:
            validate(c, request, code, event)
            require(len(photo_info(c, code)) < 12, "До 12 снимков на заказ.", 409)
            key = c.execute(
                "INSERT INTO journey_photos(event,body,expires) VALUES(?,?,unixepoch()+604800)",
                (event, body),
            ).lastrowid
            return dict(id=key)

    def find(c, item, request):
        require(0 < item < 2**63)
        row = c.execute(
            "SELECT p.event,e.code,p.body FROM journey_photos p JOIN journey_events e ON e.id=p.event WHERE p.id=? AND p.expires>unixepoch()",
            (item,),
        ).fetchone()
        require(row)
        validate(c, request, row["code"], row["event"])
        return row["body"]

    @app.get("/api/journey-scan/{item}")
    def read(request: Request, item: int):
        with storage.db() as c:
            return Response(
                find(c, item, request),
                media_type="image/jpeg",
                headers={"X-Content-Type-Options": "nosniff"},
            )

    @app.post("/api/journey-scan/{item}/remove")
    def remove(request: Request, item: int):
        with storage.db(True) as c:
            find(c, item, request)
            c.execute("DELETE FROM journey_photos WHERE id=?", (item,))
            return dict(removed=True)
