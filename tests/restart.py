"""Run the actual server twice with a fresh DB and restore an automated snapshot."""

from pathlib import Path
import tempfile
import subprocess
import sys
import time
import httpx
import os
import socket
import sqlite3
import shutil

root = Path(__file__).resolve().parents[1]


def run(database, first=False, restore=False):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(
        TRAVEL_DB=str(database),
        TRAVEL_DEMO="1",
        BACKUP_HOURS="24",
        TRAVEL_BACKUP_DIR=str(temp / "snapshots"),
        PATH=os.environ["PATH"],
        PYTHONDONTWRITEBYTECODE="1",
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "server:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
            "--log-level",
            "warning",
        ],
        cwd=root,
        env=env,
    )
    try:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            trust_env=False,
            headers={"X-Mango": "1"},
        ) as c:
            for i in range(100):
                try:
                    if c.get("/health").status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Startup failed")
            items = c.get("/api/home").json()["tours"]
            assert len(items) == 12
            if first:
                t = items[0]
                data = dict(
                    tour_id=t["id"],
                    version=t["version"],
                    start=t["dates"][0],
                    people=2,
                    name="Тест",
                    phone="+70000000000",
                    consent=True,
                    reserve=True,
                    key="isolated-restart-01",
                )
                response = c.post("/api/orders", json=data)
                response.raise_for_status()
                assert response.json()["hold_until"] > time.time()
                for _ in range(50):
                    time.sleep(0.1)
                    with sqlite3.connect(database) as db:
                        if db.execute(
                            "SELECT 1 FROM jobs WHERE name='backup' AND last_ok>0"
                        ).fetchone():
                            break
                else:
                    raise AssertionError("Automatic backup missing")
                return c.cookies.get("mt_sid")
            c.cookies.set("mt_sid", cookie)
            rows = c.get("/api/mine").json()
            assert len(rows) == (0 if restore else 1)
            with sqlite3.connect(database) as db:
                assert db.execute("SELECT count(*) FROM orders").fetchone()[0] == 1
                assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert list(items[0]["slots"].values())[0] == 10
    finally:
        proc.terminate()
        proc.wait(10)


with tempfile.TemporaryDirectory() as directory:
    temp = Path(directory)
    live = temp / "demo.db"
    cookie = run(live, first=True)
    run(live)
    copy = temp / "restored.db"
    shutil.copyfile(next((temp / "snapshots/demo").glob("mango-auto-*.sqlite3")), copy)
    run(copy, restore=True)
    print(
        "PASS clean server start, automatic backup, process restart, restored server, preserved inventory, invalid old cookie"
    )
