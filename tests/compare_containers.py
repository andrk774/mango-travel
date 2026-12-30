"""Run with both :compare-local images built. No host ports, .env or existing DB."""

import os
import re
import secrets
import shutil
import subprocess
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
BANK = Path(os.getenv("MANGO_BANK_PATH", ROOT.parent / "mango-bank")).resolve()

FLOW = """
import httpx, os, secrets
with httpx.Client(base_url="http://127.0.0.1:8312",headers={"X-Mango":"1"},trust_env=False) as client:
    response=client.get("/api/home").raise_for_status()
    assert os.environ["MANGO_COMPARE_TOKEN"] not in response.text
    data=response.json()
    assert data["compare_insurance"]
    t=data["tours"][0]
    d={"tour_id":t["id"],"version":t["version"],"people":2,"ages":[8],"start":t["dates"][0],"consent":True}
    q=client.post("/api/compare/quote",json=d).raise_for_status().json()
    assert len(q["offers"])==3
    offer=q["offers"][0]
    policy={"id":q["id"],"provider":offer["provider"],"version":q["version"],"price":offer["price"],"consent":True}
    body={**d,"key":secrets.token_hex(12),"name":"Демо гость","phone":"+70000000000","policy":policy}
    bad={**body,"policy":{**policy,"price":offer["price"]+1}}
    assert client.post("/api/orders",json=bad).status_code==409
    first=client.post("/api/orders",json=body).raise_for_status().json()
    again=client.post("/api/orders",json=body).raise_for_status().json()
    assert first==again and first["code"]
    print("PASS • three quotes, changed price rejected, booking and retry through the private network")
"""


def run():
    tag = os.getenv("COMPARE_TEST_TAG", "compare-local")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", tag):
        raise ValueError("Invalid local test image tag")
    network = "mc-test-" + secrets.token_hex(7)
    env = {
        k: os.environ[k]
        for k in ("HOME", "PATH", "DOCKER_HOST", "DOCKER_CONFIG", "XDG_RUNTIME_DIR")
        if k in os.environ
    }
    env["MANGO_COMPARE_TOKEN"] = secrets.token_urlsafe(36)
    with ExitStack() as stack:
        subprocess.run(
            ["docker", "network", "create", "--internal", network], check=True, env=env
        )
        stack.callback(
            subprocess.run, ["docker", "network", "rm", network], check=True, env=env
        )
        for path, service, target in [
            (BANK, "bank", "/state:uid=11056,mode=700"),
            (ROOT, "travel", "/app/data:uid=11021,mode=700"),
        ]:
            folder = Path(stack.enter_context(TemporaryDirectory()))
            for name in ("compose.yaml", "compose.compare.yaml"):
                shutil.copyfile(path / name, folder / name)
            extra = (
                "      - /app/backups:uid=11021,mode=700" if service == "travel" else ""
            )
            (folder / "test.yaml").write_text(f"""services:
  web:
    image: mango-{service}:{tag}
    restart: "no"
    ports: !reset []
    volumes: !reset []
    tmpfs:
      - {target}
{extra}
networks:
  compare:
    name: {network}
""")
            cmd = [
                "docker",
                "compose",
                "-p",
                network + "-" + service,
                "-f",
                "compose.yaml",
                "-f",
                "compose.compare.yaml",
                "-f",
                "test.yaml",
            ]
            stack.callback(
                subprocess.run,
                cmd + ["down", "--timeout", "3"],
                cwd=folder,
                env=env,
                check=True,
            )
            subprocess.run(
                cmd
                + [
                    "up",
                    "-d",
                    "--no-build",
                    "--pull",
                    "never",
                    "--wait",
                    "--wait-timeout",
                    "60",
                ],
                cwd=folder,
                env=env,
                check=True,
            )
        subprocess.run(
            cmd + ["exec", "-T", "web", "python", "-"],
            cwd=folder,
            env=env,
            check=True,
            text=True,
            input=FLOW,
        )


if __name__ == "__main__":
    run()
