"""Exercise the already built image using fresh volumes and no local .env or secrets."""

import os
import re
import secrets
import subprocess
import sys
import tarfile
import time
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

ROOT = Path(__file__).resolve().parents[1]
TAG = os.getenv("TRAVEL_TEST_TAG", "0.2.1")
if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", TAG):
    raise ValueError("Invalid local Travel image tag")
IMAGE = "mango-travel:" + TAG

# Mount no host directories. Only tests are supplied, the application comes from the image.
SUITES = """
from pathlib import Path
import os,sys,tarfile,subprocess
os.chdir("/tmp")
for path in Path("/app").iterdir():
    if path.name not in ("data","backups"):
        Path(path.name).symlink_to(path)
with tarfile.open(mode="r|",fileobj=sys.stdin.buffer) as tar:
    tar.extractall(filter="data")
for suite in ("api","operations","payments","restart","test_supplier_safety","test_travel_service","test_trip_options"):
    subprocess.run([sys.executable,"tests/"+suite+".py"],check=True)
"""

RESTORE = """
from pathlib import Path
import os, shutil
from fastapi.testclient import TestClient

dest = Path("/tmp/restored.db")
shutil.copyfile(max(Path("/app/backups/demo").glob("mango-auto-*.sqlite3")),dest)
os.environ.update(TRAVEL_DB=str(dest),BACKUP_HOURS="0")
import storage, server
with TestClient(server.app) as client:
    assert client.get("/health").status_code == 200
    assert len(client.get("/api/home").json()["tours"]) == 13
    with storage.db() as c:
        assert c.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
        assert c.execute("PRAGMA foreign_key_check").fetchone() is None
        assert not c.execute("SELECT 1 FROM sessions").fetchone()
        assert c.execute("SELECT total FROM orders WHERE state='confirmed'").fetchone()[0]==224700
        assert c.execute("SELECT count(*) FROM media").fetchone()[0]==1
print("PASS restored database, orders, media, no inherited sessions")
"""


def suites():
    buffer = BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name in (
            "api",
            "operations",
            "payments",
            "restart",
            "test_supplier_safety",
            "test_travel_service",
            "test_trip_options",
        ):
            path = "tests/" + name + ".py"
            tar.add(ROOT / path, arcname=path)
    subprocess.run(
        [
            "docker",
            "run",
            "-i",
            "--rm",
            "--network",
            "none",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--read-only",
            "--tmpfs",
            "/tmp",
            IMAGE,
            "python",
            "-c",
            SUITES,
        ],
        input=buffer.getvalue(),
        check=True,
    )


def verify(folder):
    project = "mtqa" + secrets.token_hex(8)
    (folder / "compose.yaml").write_text(
        (ROOT / "compose.yaml")
        .read_text()
        .replace("image: mango-travel:0.2.1", "image: " + IMAGE)
    )
    (folder / ".env").write_text(
        "TRAVEL_PORT=0\nTRAVEL_DEMO=1\nTRAVEL_ORIGIN=https://travel.example.org\nCOOKIE_SECURE=0\nTRAVEL_COOKIE_NAME=mt_qa\n"
    )
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "TRAVEL_"))
    }

    def compose(*args, stdin=None, capture=False):
        proc = subprocess.run(
            ["docker", "compose", "-p", project, *args],
            cwd=folder,
            env=env,
            text=True,
            input=stdin,
            check=True,
            stdout=subprocess.PIPE if capture else None,
        )
        return proc.stdout

    def address():
        host = compose("port", "web", "8312", capture=True).strip()
        assert host.startswith("127.0.0.1:")
        url = "http://" + host
        for _ in range(100):
            try:
                if httpx.get(url + "/health", trust_env=False, timeout=2).json() == {
                    "status": "ok"
                }:
                    return url
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        raise RuntimeError("Server did not become healthy")

    def start(mode):
        env["TRAVEL_DEMO"] = str(mode)
        compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "80", "web")
        url = address()
        with httpx.Client(base_url=url, trust_env=False) as c:
            home = c.get("/api/home").json()
            assert home["demo"] == bool(mode)
            assert not any(home[x] for x in ("ai", "payment", "mini"))
            assert c.get("/api/admin").status_code == 403
            assert c.get("/sitemap.xml").status_code == (404 if mode else 200)
            assert ("Disallow: /\n" in c.get("/robots.txt").text) == bool(mode)
            assert len(home["tours"]) == (12 if mode else 0)
            for path in (
                "/",
                "/catalog",
                "/favorites",
                "/account",
                "/admin",
                "/mini",
                "/sw.js",
            ):
                assert c.get(path).status_code == 200, path
        return url

    try:
        start(0)
        url = start(1)
        print("PASS isolation of empty live and seeded demo databases", flush=True)
        pw = secrets.token_urlsafe(18)
        compose(
            "exec",
            "-T",
            "web",
            "python",
            "-c",
            "import sys,storage; assert storage.DEMO; storage.staff('manager@example.org',sys.stdin.read())",
            stdin=pw,
        )
        subprocess.run(
            [sys.executable, str(ROOT / "tests/browser.py"), "--container", url],
            cwd=ROOT,
            input=pw,
            text=True,
            check=True,
        )
        with httpx.Client(base_url=url, headers={"X-Mango": "1"}, trust_env=False) as c:
            c.post(
                "/api/auth", json={"email": "manager@example.org", "password": pw}
            ).raise_for_status()
            before = c.get("/api/admin").json()
            assert len(before["orders"]) == 2 and len(before["tours"]) == 13
            c.post("/api/admin/jobs/backup", json={}).raise_for_status()
            compose("restart", "web")
            c.base_url = address()
            after = c.get("/api/admin").json()
            for key in ("orders", "tours", "images"):
                assert after[key] == before[key], key
        print("PASS container restart, session, orders, catalog, photos", flush=True)
        compose("exec", "-T", "web", "python", "-c", RESTORE)
    finally:
        # Only our random QA project, never the developer's application or volumes.
        compose("down", "--volumes")


if __name__ == "__main__":
    suites()
    with TemporaryDirectory() as tmp:
        verify(Path(tmp))
