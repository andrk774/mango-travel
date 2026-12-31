"""Persistent delivery queue and periodic maintenance in a lightweight thread."""

import logging
import os
import time
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
import storage
from storage import db
import integrations as ext
import supply
import travel_service
import finance
import briefing


def now():
    return int(time.time())


def enqueue(c, code, stamp):
    if storage.DEMO:
        return
    for channel, keys in [
        ("tg", ["TG_BOT_TOKEN", "TG_CHAT_ID"]),
        ("vk", ["VK_TOKEN", "VK_PEER_ID"]),
    ]:
        if all(os.getenv(k) for k in keys):
            c.execute(
                "INSERT OR IGNORE INTO deliveries(code,channel,due) VALUES(?,?,?)",
                (code, channel, stamp),
            )


def deliver():
    with db(True) as c:
        r = c.execute(
            "SELECT * FROM deliveries WHERE sent IS NULL AND due<=? ORDER BY due,id LIMIT 1",
            (now(),),
        ).fetchone()
        if not r:
            return False
        n = r["attempts"] + 1
        c.execute(
            "UPDATE deliveries SET attempts=?,due=? WHERE id=?",
            (n, now() + 90, r["id"]),
        )
    try:
        ok = ext.notify(r["code"], r["channel"])
    except Exception:
        logging.warning("Сбой отправки уведомления, канал %s", r["channel"])
        ok = False
    retry = now() + min(3600, 15 * 2 ** min(n, 8)) if n < 6 else None
    with db(True) as c:
        c.execute(
            "UPDATE deliveries SET due=?,sent=? WHERE id=? AND attempts=?",
            (None if ok else retry, now() if ok else None, r["id"], n),
        )
    return True


def backup(dest):
    dest = Path(dest)
    dest.touch(mode=0o600, exist_ok=False)
    try:
        src = sqlite3.connect(storage.DB)
        try:
            dst = sqlite3.connect(dest)
            try:
                src.backup(dst)
                dst.execute("DELETE FROM sessions")
                dst.execute("DELETE FROM limits")
                # Restoring a snapshot must not broadcast old queued notifications.
                dst.execute("UPDATE deliveries SET due=NULL WHERE sent IS NULL")
                dst.execute("DELETE FROM jobs")
                # Private transfer photos have a short lifetime. A restored copy
                # must not expose them or claim to contain a reviewable image.
                dst.execute("PRAGMA secure_delete=ON")
                dst.execute("UPDATE travel_followup SET uploaded=NULL,notice=NULL WHERE code IN (SELECT code FROM travel_attachments)")
                dst.execute("DELETE FROM travel_attachments")
                dst.execute("DELETE FROM journey_photos")
                dst.execute("DELETE FROM journey_packets")
                dst.execute("DELETE FROM journey_grants")
                # Never reactivate single-use chat numbers after a restore.
                dst.execute("DELETE FROM trip_handoff")
                dst.commit()
                if (
                    dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                    or dst.execute("PRAGMA foreign_key_check").fetchone()
                ):
                    raise ValueError("Повреждённая копия")
            finally:
                dst.close()
        finally:
            src.close()
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    return dest


def auto_backup():
    directory = Path(
        os.getenv("TRAVEL_BACKUP_DIR") or storage.DB.parent / "backups"
    ) / ("demo" if storage.DEMO else "live")
    directory.mkdir(exist_ok=True, parents=True, mode=0o700)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    dest = backup(directory / f"mango-auto-{stamp}.sqlite3")
    keep = max(2, int(os.getenv("BACKUP_KEEP", "14")))
    for path in sorted(
        directory.glob("mango-auto-????????T????????????Z.sqlite3"), reverse=True
    )[keep:]:
        if path != dest and path.is_file() and not path.is_symlink():
            path.unlink()
    return dest


def purge():
    with db(True) as c:
        c.execute("DELETE FROM trip_handoff WHERE expires<=?", (now(),))
        c.execute("DELETE FROM empty_dates WHERE stamp<unixepoch()-7776000")
        c.execute("DELETE FROM journey_grants WHERE until_ts<=unixepoch()")
        c.execute("DELETE FROM journey_photos WHERE expires<=unixepoch()")
        c.execute("DELETE FROM journey_packets WHERE expires<=unixepoch()")
        removed = c.execute(
            "DELETE FROM travel_attachments WHERE expires<=?", (now(),)
        ).rowcount
    return {"removed": removed}


def schedule():
    plan = {}
    interval = int(os.getenv("BACKUP_HOURS", "24"))
    if interval > 0:
        plan["backup"] = (interval * 3600, auto_backup)
    if not storage.DEMO and os.getenv("TRAVEL_FEED_URL"):
        plan["feed"] = (max(60, int(os.getenv("FEED_INTERVAL", "900"))), supply.sync)
    if ext.pay_ready():
        plan["finance"] = (120, finance.poll)
    plan["brief"]=(60,briefing.tick)
    plan["purge"] = (3600, purge)
    return plan


def run(name, force=False):
    seconds, fn = schedule()[name]
    lease = secrets.token_hex(12)
    with db(True) as c:
        r = c.execute("SELECT * FROM jobs WHERE name=?", (name,)).fetchone()
        if r and r["due"] > now() and (not force or r["lease"]):
            return
        c.execute(
            """INSERT INTO jobs(name,due,lease) VALUES(?,?,?)
   ON CONFLICT(name) DO UPDATE SET due=excluded.due,lease=excluded.lease""",
            (name, now() + 1200, lease),
        )
    try:
        result = fn()
    except Exception:
        with db(True) as c:
            c.execute(
                "UPDATE jobs SET error=?,due=?,lease=NULL WHERE name=? AND lease=?",
                (
                    "Сбой. Проверьте настройки и доступность.",
                    now() + min(seconds, 300),
                    name,
                    lease,
                ),
            )
        raise
    with db(True) as c:
        c.execute(
            "UPDATE jobs SET last_ok=?,due=?,lease=NULL,error=NULL WHERE name=? AND lease=?",
            (now(), now() + seconds, name, lease),
        )
    return result if isinstance(result, dict) else {"ok": True}


def report(c):
    scheduled = schedule()
    return dict(
        tasks=[
            dict(r)
            for r in c.execute(
                "SELECT name,due,last_ok,error,lease IS NOT NULL AS running FROM jobs"
            )
            if r["name"] in scheduled
        ],
        configured=list(scheduled),
        pending=c.execute(
            "SELECT count(*) FROM deliveries WHERE sent IS NULL AND due IS NOT NULL"
        ).fetchone()[0],
        failed=[
            dict(r)
            for r in c.execute(
                "SELECT id,code,channel,attempts FROM deliveries WHERE sent IS NULL AND due IS NULL"
            )
        ],
    )


def loop(stop):
    while not stop.wait(2):
        try:
            for _ in range(8):
                if stop.is_set() or not deliver():
                    break
            # Local, bounded batch work leaves urgent booking requests independent.
            for _ in range(5):
                if stop.is_set() or not travel_service.process_batch():
                    break
            for name in schedule():
                if stop.is_set():
                    return
                try:
                    run(name)
                except Exception:
                    logging.warning("Ошибка задачи %s", name)
        except Exception:
            logging.warning("Фоновые задачи временно приостановлены")


def start():
    stop = threading.Event()
    worker = threading.Thread(target=loop, args=(stop,), daemon=True)
    worker.start()
    return stop, worker
