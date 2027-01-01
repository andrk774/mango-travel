"""Staff-only guide shifts. All timestamps use UTC, intervals are half-open."""

from typing import Annotated, Literal

from fastapi import HTTPException, Request
from pydantic import Field, model_validator

import storage
from supply import Exact

SCHEMA = """
CREATE TABLE IF NOT EXISTS guide_slots(
 ref TEXT PRIMARY KEY, guide TEXT NOT NULL, segment TEXT NOT NULL,
 begins INTEGER NOT NULL, ends INTEGER NOT NULL, travel INTEGER NOT NULL,
 cancelled INTEGER NOT NULL DEFAULT 0, duration INTEGER,
 actor INTEGER NOT NULL REFERENCES accounts(id));
CREATE TABLE IF NOT EXISTS guide_links(
 parent TEXT NOT NULL REFERENCES guide_slots,child TEXT UNIQUE NOT NULL REFERENCES guide_slots,
 PRIMARY KEY(parent,child));
CREATE TABLE IF NOT EXISTS guide_delays(
 ref TEXT PRIMARY KEY REFERENCES guide_slots ON DELETE CASCADE,
 minutes INTEGER NOT NULL CHECK(minutes BETWEEN 0 AND 1440));
CREATE TABLE IF NOT EXISTS guide_notes(
 ref TEXT PRIMARY KEY REFERENCES guide_slots,body TEXT NOT NULL,review INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS guide_schedule ON guide_slots(guide,begins,ends);
"""

Code = Annotated[str, Field(pattern=r"^[A-Za-zА-Яа-яЁё0-9_-]{1,40}$")]
Moment = Annotated[int, Field(strict=True, gt=0, lt=4102444800)]


class GuideSlot(Exact):
    ref: Code
    guide: Code
    segment: Code
    begins: Moment
    ends: Moment
    travel: int = Field(strict=True, ge=0, le=1440)
    valid: Moment
    allowed: list[Code] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def permitted(self):
        if not self.begins < self.ends <= self.begins + 86400:
            raise ValueError("Проверьте время экскурсии.")
        if self.segment not in self.allowed or self.ends > self.valid:
            raise ValueError("Уточните допуск к площадке на эту дату.")
        return self


class UpdateSlot(Exact):
    ref: Code
    guide: Code
    action: Literal["cancel", "report"]
    duration: int = Field(strict=True, ge=0, le=1440, default=0)
    delay: int | None = Field(strict=True, ge=0, le=1440, default=None)


class GuideTeam(Exact):
    primary: GuideSlot
    assistants: list[GuideSlot] = Field(default_factory=list, max_length=8)
    notice: str = Field(default="", max_length=160)
    review: Moment


def store_slot(c, actor, d):
    guide = d.guide.casefold()
    expected = (guide, d.segment, d.begins, d.ends, d.travel)
    prior = c.execute(
        "SELECT guide,segment,begins,ends,travel,cancelled FROM guide_slots WHERE ref=?",
        (d.ref,),
    ).fetchone()
    if prior:
        if tuple(prior) == (*expected, 0):
            return False
        raise HTTPException(409, "Код назначения уже использован.")
    if c.execute(
        """SELECT 1 FROM guide_slots
        WHERE guide=? AND NOT cancelled AND begins-travel*60<? AND ends>?""",
        (guide, d.ends, d.begins - d.travel * 60),
    ).fetchone():
        raise HTTPException(409, "Гид занят в это время или не успеет доехать.")
    c.execute(
        """INSERT INTO guide_slots(ref,guide,segment,begins,ends,travel,actor)
        VALUES (?,?,?,?,?,?,?)""",
        (d.ref, *expected, actor),
    )
    return True


def register(app, staff_only):
    @app.post("/api/admin/guide-slots")
    def reserve(req: Request, d: GuideSlot):
        with storage.db(True) as c:
            actor = staff_only(req, c)
            store_slot(c, actor, d)
            return {"ref": d.ref}

    @app.post("/api/admin/guide-slots/team")
    def team(req: Request, d: GuideTeam):
        with storage.db(True) as c:
            actor = staff_only(req, c)
            p = d.primary
            if not store_slot(c, actor, p):
                raise HTTPException(409, "Группа уже записана.")
            for slot in d.assistants:
                if (
                    slot.segment != p.segment
                    or not p.begins <= slot.begins < slot.ends <= p.ends
                ):
                    raise HTTPException(422, "Проверьте участок работы второго гида.")
                if not store_slot(c, actor, slot):
                    raise HTTPException(409, "Такое назначение уже есть.")
                c.execute("INSERT INTO guide_links VALUES(?,?)", (p.ref, slot.ref))
            if d.notice:
                c.execute(
                    "INSERT INTO guide_notes VALUES(?,?,?)", (p.ref, d.notice, d.review)
                )
            return {"ref": p.ref}

    @app.get("/api/admin/guide-slots/restrictions")
    def notices(req: Request, site: Code, at: int):
        with storage.db() as c:
            staff_only(req, c)
            return [
                dict(r)
                for r in c.execute(
                    """SELECT n.body,n.review FROM guide_notes n
                JOIN guide_slots s ON s.ref=n.ref WHERE s.segment=? AND NOT s.cancelled
                AND n.review>=? ORDER BY n.review LIMIT 50""",
                    (site, at),
                )
            ]

    @app.get("/api/admin/guide-slots/report/{ref}")
    def report(req: Request, ref: Code):
        with storage.db() as c:
            staff_only(req, c)
            row = c.execute(
                """SELECT s.ref,s.duration,d.minutes AS delay
                   FROM guide_slots s LEFT JOIN guide_delays d ON s.ref=d.ref
                   WHERE s.ref=? AND NOT s.cancelled AND s.duration IS NOT NULL""",
                (ref,),
            ).fetchone()
            if not row:
                raise HTTPException(404, "Отчёт по этому назначению не найден.")
            return dict(row)

    @app.post("/api/admin/guide-slots/update")
    def update(req: Request, d: UpdateSlot):
        with storage.db(True) as c:
            staff_only(req, c)
            if not c.execute(
                """UPDATE guide_slots SET cancelled=?,duration=?
                WHERE ref=? AND guide=? AND NOT cancelled AND duration IS NULL""",
                (
                    d.action == "cancel",
                    d.duration if d.action == "report" else None,
                    d.ref,
                    d.guide.casefold(),
                ),
            ).rowcount:
                raise HTTPException(
                    409, "Назначение отменено, изменено или уже закрыто."
                )
            if d.action == "report" and d.delay is not None:
                c.execute(
                    "INSERT INTO guide_delays(ref,minutes) VALUES(?,?)",
                    (d.ref, d.delay),
                )
            if d.action == "cancel":
                c.execute(
                    """UPDATE guide_slots SET cancelled=1 WHERE duration IS NULL
                      AND ref IN (SELECT child FROM guide_links WHERE parent=?)""",
                    (d.ref,),
                )
        return {"ref": d.ref}
