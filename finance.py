"""Reconciliation trusts only authenticated reads and locally initiated amounts."""

import json
import os
import re
import secrets
import time
from fastapi import HTTPException
import httpx
from storage import db
import integrations as ext


def now():
    return int(time.time())


def conflict(detail):
    raise HTTPException(409, detail)


def unsettled(c, code):
    return c.execute(
        "SELECT * FROM refunds WHERE code=? AND status IN ('unknown','pending')",
        (code,),
    ).fetchone()


def receipt(order, amount):
    mode = os.getenv("YOO_RECEIPT_MODE", "")
    if mode == "external":
        return None
    if mode != "yookassa":
        conflict("Не выбран способ фискализации.")
    if order["supplier"]:
        conflict("Для агентской продажи нужна отдельно настроенная фискализация.")
    if order["email"]:
        contact = {"email": order["email"]}
    else:
        phone = re.sub(r"\D", "", order["phone"])
        if len(phone) == 11 and phone.startswith("8"):
            phone = "7" + phone[1:]
        if not phone.isascii() or len(phone) < 10:
            conflict("Нужен телефон или e-mail для чека.")
        contact = {"phone": phone}
    vat = int(os.environ["YOO_VAT_CODE"])
    method = os.environ["YOO_PAYMENT_MODE"]
    if method not in ("full_prepayment", "full_payment") or not 1 <= vat <= 12:
        conflict("Проверьте настройки чека.")
    return {
        "customer": contact,
        "items": [
            {
                "description": ("Тур " + order["title"] + " " + order["start"])[:128],
                "quantity": "1.00",
                "amount": {"value": f"{amount}.00", "currency": "RUB"},
                "vat_code": vat,
                "payment_mode": method,
                "payment_subject": "service",
            }
        ],
    }


def audit(c, code, detail, actor=None):
    c.execute(
        "INSERT INTO activity(code,stamp,detail,actor) VALUES(?,?,?,?)",
        (code, now(), detail, actor),
    )


def reconcile(o):
    if not o["payment"] and (o["payment_started"] or 0) <= now() - 23 * 3600:
        conflict(
            "Истёк срок повтора. Сверьте попытку с магазином, не создавайте вторую оплату."
        )
    try:
        result = ext.payment(o)
        pid, url, status, paid = result[:4]
        fiscal = result[4] if len(result) > 4 else ""
        if (
            not pid
            or (o["payment"] and o["payment"] != pid)
            or (status == "succeeded" and not paid)
        ):
            raise ValueError()
    except Exception:
        raise HTTPException(
            502, "Сервис не подтвердил операцию. Запросите сверку статуса."
        ) from None
    with db(True) as c:
        cur = c.execute("SELECT * FROM orders WHERE id=?", (o["id"],)).fetchone()
        if (
            not cur
            or cur["pay_key"] != o["pay_key"]
            or cur["total"] != o["total"] or cur["code"] != o["code"]
            or (cur["state"] not in ("confirmed", "completed", "cancelled") and not (
                cur["state"] in ("new", "contact") and cur["payment"] == pid and
                cur["pay_key"] and paid and status == "succeeded"))
        ):
            conflict("Заявка изменилась.")
        if cur["payment"] and cur["payment"] != pid:
            conflict("Расхождение идентификатора платежа.")
        if cur["paid"]:
            if (
                paid
                and fiscal
                and fiscal != cur["fiscal"]
                and cur["fiscal"] != "succeeded"
            ):
                c.execute("UPDATE orders SET fiscal=? WHERE id=?", (fiscal, o["id"]))
            return {"paid": True, "status": "succeeded"}
        if status == "canceled":
            c.execute(
                """UPDATE orders SET pay_key=NULL,payment=NULL,pay_url=NULL,payment_started=NULL,
   receipt_data=NULL,fiscal='',version=version+1 WHERE id=?""",
                (o["id"],),
            )
            audit(c, o["code"], "Платёж отменён")
        elif (
            paid
            or not cur["payment"]
            or (url and url != cur["pay_url"])
            or (fiscal and fiscal != cur["fiscal"])
        ):
            c.execute(
                "UPDATE orders SET payment=?,pay_url=?,paid=?,fiscal=?,version=version+1 WHERE id=?",
                (
                    pid,
                    None if paid else url or cur["pay_url"],
                    int(paid),
                    fiscal or cur["fiscal"],
                    o["id"],
                ),
            )
            if paid:
                late = cur["state"] in ("new", "contact", "cancelled")
                if late:
                    c.execute("UPDATE orders SET hold_until=0 WHERE id=?", (o["id"],))
                audit(c, o["code"], "Оплата без действующей брони. Нужна сверка." if late else "Оплата подтверждена")
    return dict(paid=paid, status=status, url=url if status == "pending" else None)


def begin_refund(code, amount, note, version, uid):
    if ext.backend() != "yookassa":
        conflict("Учебный счёт не поддерживает возврат.")
    with db(True) as c:
        o = c.execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()
        if (
            not o
            or (o["pay_key"] or "").startswith("travel-")
            or o["version"] != version
            or not o["paid"]
            or not o["payment"]
        ):
            conflict("Обновите оплаченную заявку.")
        if unsettled(c, code):
            conflict("Сначала завершите предыдущий возврат.")
        if amount > o["total"] - o["refunded"]:
            conflict("Сумма превышает доступный остаток.")
        key = secrets.token_hex(16)
        fiscal = receipt(o, amount)
        c.execute(
            "INSERT INTO refunds(key,code,amount,note,actor,created,receipt_data) VALUES(?,?,?,?,?,?,?)",
            (
                key,
                code,
                amount,
                note,
                uid,
                now(),
                json.dumps(fiscal) if fiscal else None,
            ),
        )
        c.execute("UPDATE orders SET version=version+1 WHERE code=?", (code,))
        audit(c, code, "Запрошен возврат " + str(amount) + " ₽", uid)
    return reconcile_refund(key)


def reconcile_refund(key):
    if ext.backend() != "yookassa":
        conflict("Возврат недоступен.")
    with db() as c:
        row = c.execute(
            "SELECT r.*,o.payment FROM refunds r JOIN orders o ON o.code=r.code WHERE r.key=?",
            (key,),
        ).fetchone()
    if not row:
        conflict("Возврат не найден.")
    if row["status"] == "canceled" or (
        row["status"] == "succeeded" and row["fiscal"] != "pending"
    ):
        return {"status": row["status"]}
    if not row["external"] and row["created"] <= now() - 23 * 3600:
        conflict("Истёк срок повтора возврата. Требуется ручная сверка.")
    url = "https://api.yookassa.ru/v3/refunds"
    value = {"value": str(row["amount"]) + ".00", "currency": "RUB"}
    try:
        with httpx.Client(
            auth=(os.environ["YOO_SHOP_ID"], os.environ["YOO_SECRET"]), timeout=10
        ) as h:
            if row["external"]:
                res = h.get(url + "/" + row["external"])
            else:
                body = {
                    "payment_id": row["payment"],
                    "amount": value,
                    "description": "Возврат " + row["code"],
                }
                if row["receipt_data"]:
                    body["receipt"] = json.loads(row["receipt_data"])
                res = h.post(url, json=body, headers={"Idempotence-Key": key})
            res.raise_for_status()
            p = res.json()
            rid, status = p["id"], p["status"]
            if (
                not re.fullmatch("[a-zA-Z0-9-]{1,80}", rid)
                or p["payment_id"] != row["payment"]
                or p["amount"] != value
                or (row["external"] and rid != row["external"])
                or status not in ("pending", "succeeded", "canceled")
            ):
                raise ValueError()
            fiscal = p.get("receipt_registration") or ""
    except Exception:
        raise HTTPException(
            502, "Результат возврата неизвестен. Запросите сверку этой же операции."
        ) from None
    with db(True) as c:
        current = c.execute("SELECT * FROM refunds WHERE key=?", (key,)).fetchone()
        if current["external"] and current["external"] != rid:
            conflict("Расхождение идентификатора возврата.")
        if current["status"] in ("canceled", "succeeded"):
            if (
                status == current["status"]
                and fiscal
                and current["fiscal"] == "pending"
            ):
                c.execute("UPDATE refunds SET fiscal=? WHERE key=?", (fiscal, key))
            return {"status": current["status"]}
        c.execute(
            "UPDATE refunds SET external=?, status=?, fiscal=? WHERE key=?",
            (rid, status, fiscal, key),
        )
        if status == "succeeded":
            if not c.execute(
                """UPDATE orders SET refunded=refunded+?,version=version+1
     WHERE code=? AND refunded+?<=total""",
                (row["amount"], row["code"], row["amount"]),
            ).rowcount:
                conflict("Проверьте сумму возврата.")
            audit(c, row["code"], "Возвращено " + str(row["amount"]) + " ₽")
        if status == "canceled":
            audit(c, row["code"], "Возврат отменён")
    return {"status": status}


def webhook(event, pid):
    if (
        ext.backend() != "yookassa"
        or not ext.pay_ready()
        or not isinstance(pid, str)
        or not re.fullmatch("[a-zA-Z0-9-]{1,80}", pid)
    ):
        raise HTTPException(404, "Недоступно")
    with db() as c:
        pay = (
            c.execute("SELECT * FROM orders WHERE payment=?", (pid,)).fetchone()
            if event
            in ("payment.succeeded", "payment.canceled", "payment.waiting_for_capture")
            else None
        )
        refund = (
            c.execute("SELECT key FROM refunds WHERE external=?", (pid,)).fetchone()
            if event == "refund.succeeded"
            else None
        )
    # Unknown IDs cannot initiate requests. A webhook racing the initial POST is covered by polling.
    if pay and (not pay["paid"] or pay["fiscal"] == "pending"):
        reconcile(dict(pay))
    if refund:
        reconcile_refund(refund[0])
    return {"ok": True}


def _batch(c, key, query):
    # Rotate through pending rows even if the first batch is stuck for days.
    saved = c.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
    cursor = int(saved[0]) if saved else 0
    rows = c.execute(query, (cursor,)).fetchall()
    if cursor and not rows:
        rows = c.execute(query, (0,)).fetchall()
    next_id = rows[-1]["cursor_id"] if len(rows) == 50 else 0
    c.execute(
        "INSERT INTO metadata(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(next_id)),
    )
    return rows


def poll():
    if not ext.pay_ready():
        return
    with db(True) as c:
        orders = _batch(
            c,
            "poll_payment",
            """SELECT *,id AS cursor_id FROM orders
            WHERE id>? AND payment IS NOT NULL AND (paid=0 OR fiscal='pending')
            ORDER BY id LIMIT 50""",
        )
        refunds = _batch(
            c,
            "poll_refund",
            """SELECT key,rowid AS cursor_id FROM refunds
            WHERE rowid>? AND external IS NOT NULL
              AND (status='pending' OR (status='succeeded' AND fiscal='pending'))
            ORDER BY rowid LIMIT 50""",
        )
    failures = 0
    for fn, item in [(reconcile, dict(o)) for o in orders] + [
        (reconcile_refund, r[0]) for r in refunds
    ]:
        try:
            fn(item)
        except Exception:
            failures += 1
    if failures:
        raise RuntimeError("Reconciliation incomplete")
