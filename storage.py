import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

import review_cases
from catalog import seed
from upgrades import migrate

BASE = Path(__file__).resolve().parent
DB = Path(os.getenv("TRAVEL_DB", BASE / "data/travel.sqlite3"))
MODE = os.getenv("TRAVEL_DEMO", "1")
if MODE not in ("0", "1"):
    raise RuntimeError("TRAVEL_DEMO должен быть 0 или 1.")
DEMO = MODE == "1"
IMAGES = sorted(p.stem for p in (BASE / "public/img").glob("*.webp"))
SCHEMA = """
CREATE TABLE IF NOT EXISTS media(id TEXT PRIMARY KEY,content BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS accounts(
 id INTEGER PRIMARY KEY,email TEXT UNIQUE NOT NULL,secret TEXT NOT NULL,role TEXT NOT NULL CHECK(role IN ('client','staff')));
CREATE TABLE IF NOT EXISTS sessions(
 digest TEXT PRIMARY KEY, user_id INTEGER REFERENCES accounts, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS tours(
 id INTEGER PRIMARY KEY,title TEXT NOT NULL,country TEXT NOT NULL,place TEXT NOT NULL,image TEXT NOT NULL,
 category TEXT NOT NULL,nights INTEGER NOT NULL,price INTEGER NOT NULL,description TEXT NOT NULL,
 program TEXT NOT NULL,includes TEXT NOT NULL,dates TEXT NOT NULL,capacity INTEGER NOT NULL,
 active INTEGER NOT NULL,featured INTEGER NOT NULL,version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS orders(
 id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, created INTEGER NOT NULL,updated INTEGER NOT NULL,
 user_id INTEGER REFERENCES accounts, guest TEXT, request_key TEXT UNIQUE NOT NULL,
 tour_id INTEGER NOT NULL REFERENCES tours, title TEXT NOT NULL,route TEXT NOT NULL,program TEXT NOT NULL,includes TEXT NOT NULL,
 nights INTEGER NOT NULL,start TEXT NOT NULL,people INTEGER NOT NULL,total INTEGER NOT NULL,
 name TEXT NOT NULL,phone TEXT NOT NULL,email TEXT NOT NULL,message TEXT NOT NULL,consent_at INTEGER NOT NULL,
 state TEXT NOT NULL DEFAULT 'new', memo TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL DEFAULT 1,
 payment TEXT, pay_key TEXT, pay_url TEXT, paid INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS trip_slots ON orders(tour_id,start,state);
CREATE INDEX IF NOT EXISTS my_orders ON orders(user_id,guest);
CREATE TABLE IF NOT EXISTS history(
 id INTEGER PRIMARY KEY,order_id INTEGER REFERENCES orders ON DELETE CASCADE,
 actor INTEGER REFERENCES accounts, stamp INTEGER NOT NULL,state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS limits(k TEXT PRIMARY KEY,expires INTEGER NOT NULL,n INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS favorites(user_id INTEGER REFERENCES accounts,tour_id INTEGER REFERENCES tours,PRIMARY KEY(user_id,tour_id));
CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
"""


@contextmanager
def db(write=False):
    conn = sqlite3.connect(DB, timeout=8)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        if (
            write
            and conn.total_changes
            and conn.execute("SELECT 1 FROM review_dirty LIMIT 1").fetchone()
        ):
            review_cases.sync(conn)
        conn.commit()
    finally:
        conn.close()


def setup():
    from room_swap import SCHEMA as ROOM_SCHEMA
    from trip_chat import SCHEMA as CHAT_SCHEMA
    from requotes import SCHEMA as PRICE_SCHEMA
    from briefing import SCHEMA as BRIEF_SCHEMA
    from journey_ops import SCHEMA as JOURNEY_SCHEMA
    from compare import SCHEMA as COMPARE_SCHEMA
    from supplier_safety import SCHEMA as SUPPLIER_SCHEMA
    from tour_ops_schema import SCHEMA as OPS_SCHEMA
    from travel_service import SCHEMA as SERVICE_SCHEMA
    from trip_options import SCHEMA as OPTIONS_SCHEMA
    from rental import SCHEMA as RENTAL_SCHEMA
    from waitlist import SCHEMA as WAIT_SCHEMA
    from trip_dialog import SCHEMA as DIALOG_SCHEMA
    from feed_history import SCHEMA as FEED_HISTORY
    from editorial import SCHEMA as EDITORIAL_SCHEMA

    DB.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with db(True) as c:
        c.commit()
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(
            SCHEMA
            + COMPARE_SCHEMA
            + ROOM_SCHEMA
            + OPS_SCHEMA
            + SUPPLIER_SCHEMA
            + CHAT_SCHEMA
            + PRICE_SCHEMA
            + BRIEF_SCHEMA
            + JOURNEY_SCHEMA
            + SERVICE_SCHEMA
            + OPTIONS_SCHEMA
            + RENTAL_SCHEMA
            + WAIT_SCHEMA
            + DIALOG_SCHEMA
            + FEED_HISTORY
            + EDITORIAL_SCHEMA
        )
        c.execute("BEGIN IMMEDIATE")
        mode = c.execute("SELECT value FROM metadata WHERE key='demo'").fetchone()
        if not mode:
            if DEMO:
                seed(c)
            c.execute("INSERT INTO metadata VALUES('demo',?)", (str(int(DEMO)),))
        elif mode[0] != str(int(DEMO)):
            raise RuntimeError(
                "Режим базы отличается от TRAVEL_DEMO. Укажите отдельный TRAVEL_DB."
            )
        migrate(c, DEMO)
        review_cases.migrate(c)
        c.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
    DB.chmod(0o600)


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return (
        salt
        + ":"
        + hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(salt),
            n=32768,
            r=8,
            p=1,
            maxmem=67108864,
        ).hex()
    )


def matches(password, value):
    return hmac.compare_digest(hash_password(password, value.split(":")[0]), value)


def valid_email(email):
    return len(email) <= 180 and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)


def staff(email, password):
    email = email.lower().strip()
    if not valid_email(email) or not 12 <= len(password) <= 128:
        raise ValueError(
            "Нужны корректная почта и пароль длиной от 12 до 128 символов."
        )
    with db(True) as c:
        row = c.execute("SELECT * FROM accounts WHERE email=?", (email,)).fetchone()
        if row and row["role"] != "staff":
            raise ValueError("Адрес занят клиентом. Выберите отдельную почту.")
        c.execute(
            "INSERT INTO accounts(email,secret,role) VALUES(?,?,'staff') ON CONFLICT(email) DO UPDATE SET secret=excluded.secret",
            (email, hash_password(password)),
        )
        if row:
            c.execute("DELETE FROM sessions WHERE user_id=?", (row["id"],))
