"""Telegram Mini App login is independent of an existing email identity."""

import os
import time
import json
import hashlib
import hmac
import secrets
from urllib.parse import parse_qsl
from fastapi import HTTPException
import storage


def enabled():
    return bool(
        not storage.DEMO
        and os.getenv("TG_BOT_TOKEN")
        and os.getenv("TRAVEL_ORIGIN", "").startswith("https://")
    )


def verify(raw):
    try:
        items = parse_qsl(
            raw, strict_parsing=True, max_num_fields=32, keep_blank_values=True
        )
        data = dict(items)
        if len(items) != len(data):
            raise ValueError()
        signature = data.pop("hash")
        msg = "\n".join(k + "=" + v for k, v in sorted(data.items()))
        key = hmac.digest(b"WebAppData", os.environ["TG_BOT_TOKEN"].encode(), "sha256")
        expected = hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()
        if (
            not hmac.compare_digest(expected, signature)
            or not -15 <= int(time.time()) - int(data["auth_date"]) <= 300
        ):
            raise ValueError()
        uid = json.loads(data["user"])["id"]
        if type(uid) is not int or uid <= 0:
            raise ValueError()
        return str(uid), signature
    except (KeyError, ValueError, TypeError, OverflowError):
        raise HTTPException(
            403, "Не удалось проверить Telegram. Откройте приложение из бота повторно."
        ) from None


def account(c, raw):
    uid, signature = verify(raw)
    if not c.execute(
        "INSERT OR IGNORE INTO limits VALUES(?,?,1)",
        ("mini:" + signature, int(time.time()) + 360),
    ).rowcount:
        raise HTTPException(409, "Ссылка уже использована. Откройте Mini App заново.")
    existing = c.execute(
        "SELECT id FROM accounts WHERE telegram_id=?", (uid,)
    ).fetchone()
    if existing:
        return existing[0]
    email = secrets.token_hex(24) + "@telegram.invalid"
    return c.execute(
        "INSERT INTO accounts(email,secret,role,telegram_id) VALUES(?,?,'client',?)",
        (email, storage.hash_password(secrets.token_hex(40)), uid),
    ).lastrowid
