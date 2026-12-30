"""Travel service add-ons. All state transitions run in the caller's write transaction."""

from datetime import date, timedelta
from time import time

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool

SCHEMA = """
CREATE TABLE IF NOT EXISTS trip_holds(
    code TEXT PRIMARY KEY REFERENCES orders(code),
    reserved INTEGER NOT NULL CHECK(reserved>0),
    owner INTEGER NOT NULL REFERENCES accounts, created INTEGER NOT NULL,
    captured INTEGER, released INTEGER, settled_by INTEGER REFERENCES accounts,
    settled INTEGER, returned INTEGER,
    CHECK((settled IS NULL AND captured IS NULL AND released IS NULL AND settled_by IS NULL)
       OR (settled IS NOT NULL AND captured IS NOT NULL AND released IS NOT NULL
           AND settled_by IS NOT NULL AND captured>=0 AND released>=0
           AND captured+released=reserved)),
    CHECK(returned IS NULL OR (settled IS NOT NULL AND captured>0)));
CREATE TABLE IF NOT EXISTS trip_pauses(
    code TEXT PRIMARY KEY REFERENCES orders(code), owner INTEGER NOT NULL REFERENCES accounts,
    provider TEXT NOT NULL, fee INTEGER NOT NULL CHECK(fee>=0), exclusions TEXT NOT NULL,
    departure TEXT NOT NULL, resume TEXT NOT NULL, revision INTEGER NOT NULL,
    consent_at INTEGER NOT NULL, CHECK(resume>departure));
CREATE TRIGGER IF NOT EXISTS trip_pause_ended AFTER UPDATE OF state ON orders
WHEN NEW.state IN ('cancelled','completed') BEGIN
    DELETE FROM trip_pauses WHERE code=NEW.code;
END;
"""


class ConfirmedAmount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: int = Field(strict=True, ge=1, le=120_000_000)
    consent: StrictBool


class DraftVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft_version: int = Field(default=0, strict=True, ge=0, le=2**53 - 1)


class Pause(DraftVersion):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    consent: StrictBool
    provider: str = Field(min_length=2, max_length=80, pattern=r"^[^\x00-\x1f\x7f]+$")
    fee: int = Field(strict=True, ge=0, le=1_000_000)
    exclusions: str = Field(
        min_length=2, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$"
    )
    departure: date
    resume: date
    revision: int = Field(strict=True, ge=0, le=2**63 - 1)


def conflict(message):
    raise HTTPException(409, message)


def hold(c, code):
    row = c.execute(
        "SELECT reserved,created,captured,released,settled,returned FROM trip_holds WHERE code=?",
        (code,),
    ).fetchone()
    return dict(row) if row else None


def _event(c, code, uid, message, *, bump=True):
    stamp = int(time())
    c.execute(
        "INSERT INTO activity(code,actor,stamp,detail) VALUES(?,?,?,?)",
        (code, uid, stamp, message),
    )
    if not bump:
        return
    c.execute(
        "UPDATE orders SET version=version+1,updated=? WHERE code=?", (stamp, code)
    )


def reserve(c, order, uid, amount, expected):
    code = order["code"]
    current = hold(c, code)
    if current:
        if current["reserved"] != amount:
            conflict("Для этой брони уже был создан резерв с другой суммой.")
        return current
    if expected != amount:
        conflict("Сумма брони изменилась. Обновите раздел.")
    if (
        order["pay_key"]
        or order["payment"]
        or order["paid"]
        or c.execute(
            "SELECT 1 FROM metadata WHERE key=?", ("route:" + code,)
        ).fetchone()
    ):
        conflict("У брони уже выбран другой способ оплаты.")
    # Reserve and gateway issuance compete for the same route in BEGIN IMMEDIATE.
    from supplier_safety import bind_payee

    bind_payee(c, order)
    c.execute("INSERT INTO metadata VALUES(?, 'demo-hold')", ("route:" + code,))
    c.execute(
        "INSERT INTO trip_holds(code,reserved,owner,created) VALUES(?,?,?,?)",
        (code, amount, uid, int(time())),
    )
    _event(c, code, uid, f"Учебный резерв на поездку · {amount} ₽")
    return hold(c, code)


def settle(c, order, uid, amount, expected):
    code = order["code"]
    current = hold(c, code)
    if not current:
        conflict("Сначала турист должен создать резерв.")
    if current["settled"] is not None:
        if current["captured"] != amount:
            conflict("Этот резерв уже закрыт с другой суммой.")
        return current
    if amount != expected or not 0 <= amount <= current["reserved"]:
        conflict("Сумма изменилась. Сверьте документы и обновите раздел.")
    release = current["reserved"] - amount
    c.execute(
        """UPDATE trip_holds SET captured=?,released=?,settled_by=?,settled=?
           WHERE code=? AND settled IS NULL""",
        (amount, release, uid, int(time()), code),
    )
    _event(
        c,
        code,
        uid,
        f"Учебный расчёт · списано {amount} ₽, освобождено {release} ₽",
        bump=amount > 0,
    )
    return hold(c, code)


def transition(c, order, state, uid):
    code = order["code"]
    current = hold(c, code)
    if not current:
        return
    if state == "completed" and current["settled"] is None:
        conflict("Закройте учебный резерв в разделе «Сервис поездки».")
    if state == "cancelled":
        if current["settled"] is None:
            settle(c, order, uid, 0, 0)
        elif current["captured"] and not current["returned"]:
            c.execute(
                "UPDATE trip_holds SET returned=? WHERE code=?", (int(time()), code)
            )
            _event(
                c, code, uid, f"Учебный возврат · {current['captured']} ₽", bump=False
            )


def itinerary(c, o):
    flight = c.execute(
        """SELECT id,proposed FROM trip_flights WHERE code=? AND status='accepted'
        ORDER BY id DESC LIMIT 1""",
        (o["code"],),
    ).fetchone()
    # A changed departure does not extend a hotel booking or the return date.
    return {
        "revision": flight["id"] if flight else 0,
        "departure": flight["proposed"][:10] if flight else o["start"],
        "resume": (
            date.fromisoformat(o["start"]) + timedelta(days=o["nights"])
        ).isoformat(),
    }


def pause_view(c, o):
    dates = itinerary(c, o)
    saved = c.execute(
        """SELECT provider,fee,exclusions,departure,resume,revision,consent_at
           FROM trip_pauses WHERE code=? AND owner=?""",
        (o["code"], o["user_id"]),
    ).fetchone()
    version = c.execute(
        "SELECT value FROM metadata WHERE key=?", ("pause-version:" + o["code"],)
    ).fetchone()
    return {
        **dates,
        "draft_version": int(version[0]) if version else int(bool(saved)),
        "possible": date.today().isoformat() <= dates["departure"] < dates["resume"],
        "saved": dict(saved) if saved else None,
        "review": bool(saved and any(saved[k] != v for k, v in dates.items())),
    }


def advance_draft(c, code, expected, current):
    # Persist the counter even after deletion. A stale first-save request must
    # not be able to recreate the deleted draft. Caller holds BEGIN IMMEDIATE.
    if expected != current:
        conflict("Черновик изменён в другой вкладке. Обновите раздел.")
    c.execute(
        """INSERT INTO metadata(key,value) VALUES(?,?)
           ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
        ("pause-version:" + code, str(current + 1)),
    )


def remove_pause(c, o, data):
    current = pause_view(c, o)
    advance_draft(c, o["code"], data.draft_version, current["draft_version"])
    c.execute(
        "DELETE FROM trip_pauses WHERE code=? AND owner=?", (o["code"], o["user_id"])
    )


def prepare_pause(c, o, data):
    current = pause_view(c, o)
    if not data.consent:
        raise HTTPException(422, "Подтвердите подготовку заявки.")
    if not current["possible"] or (
        data.revision,
        data.departure.isoformat(),
        data.resume.isoformat(),
    ) != (current["revision"], current["departure"], current["resume"]):
        conflict("Даты изменились или поездка уже началась. Обновите раздел.")
    advance_draft(c, o["code"], data.draft_version, current["draft_version"])
    c.execute(
        """INSERT INTO trip_pauses(code,owner,provider,fee,exclusions,departure,resume,revision,consent_at)
           VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET
           owner=excluded.owner,provider=excluded.provider,fee=excluded.fee,exclusions=excluded.exclusions,
           departure=excluded.departure,resume=excluded.resume,revision=excluded.revision,
           consent_at=excluded.consent_at""",
        (
            o["code"],
            o["user_id"],
            data.provider,
            data.fee,
            data.exclusions,
            current["departure"],
            current["resume"],
            data.revision,
            int(time()),
        ),
    )
    return pause_view(c, o)


def bot_reminder(c, chat_id):
    """Only the linked private chat receives a reminder, without personal details."""
    return any(
        pause_view(c, o)["review"]
        for o in c.execute(
            """SELECT o.code,o.user_id,o.start,o.nights FROM accounts a
               JOIN orders o ON o.user_id=a.id JOIN trip_pauses p ON p.code=o.code
               WHERE a.telegram_id=? AND a.role='client' AND o.state='confirmed'""",
            (str(chat_id),),
        )
    )
