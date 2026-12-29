"""Check a disposable build. No access to the project's environment or data."""

import io
import os
import secrets
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify():
    marker = secrets.token_hex(30)
    tag = "mango-travel:verify-" + marker[:10]
    with tempfile.TemporaryDirectory() as folder:
        src = Path(folder)
        for path in [
            *ROOT.glob("*.py"),
            *(
                ROOT / name
                for name in (
                    "Dockerfile",
                    ".dockerignore",
                    "requirements.txt",
                    "index.html",
                    "licenses",
                    "public",
                )
            ),
        ]:
            if path.is_symlink() or (
                path.is_dir() and any(item.is_symlink() for item in path.rglob("*"))
            ):
                raise ValueError("Symlinks are not allowed in the test build context")
            if path.is_dir():
                shutil.copytree(path, src / path.name, symlinks=True)
            else:
                shutil.copyfile(path, src / path.name)
        for name in [
            ".env",
            "public/.env",
            "data/travel-1.db",
            "public/orders/fixture.json",
            "backups/test.sqlite",
            "public/test.key",
            "public/test.private.json",
        ]:
            file = src / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(
                f"SAMO_TOKEN={marker}\nYOO_SECRET={marker}\nMANGO_COMPARE_TOKEN={marker}\n"
            )
        cmd = ["docker", "build", "-t", tag]
        if os.getenv("BUILD_CA"):
            cmd += ["--secret", "id=build_ca,src=" + os.environ["BUILD_CA"]]
        subprocess.run([*cmd, str(src)], check=True)
        try:
            if os.environ.get("TEST_TAG"):
                subprocess.run(
                    ["docker", "tag", tag, os.environ["TEST_TAG"]], check=True
                )
            # Inspect each layer, including files later removed by a different layer.
            archive = src / "image.tar"
            subprocess.run(["docker", "image", "save", "-o", archive, tag], check=True)
            with tarfile.open(archive) as tar:
                for member in tar:
                    if not member.isfile():
                        continue
                    blob = tar.extractfile(member).read()
                    if marker.encode() in blob:
                        raise ValueError("Private fixture in image")
                    if blob.startswith((b"\x1f\x8b", b"\x28\xb5\x2f\xfd")):
                        with tarfile.open(
                            fileobj=io.BytesIO(blob), mode="r:*"
                        ) as layer:
                            for item in layer:
                                if (
                                    item.isfile()
                                    and marker.encode()
                                    in layer.extractfile(item).read()
                                ):
                                    raise ValueError(
                                        "Private fixture in compressed image layer"
                                    )
            subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--network",
                    "none",
                    "--cap-drop",
                    "ALL",
                    "--read-only",
                    tag,
                    "python",
                    "-c",
                    "import os,server; assert os.geteuid()!=0; assert not any(os.environ.get(k) for k in ('SAMO_TOKEN','YOO_SECRET','MANGO_COMPARE_TOKEN'))",
                ],
                check=True,
            )
            print(
                "Travel image • private file exclusions, credentials and unprivileged runtime OK"
            )
        finally:
            subprocess.run(["docker", "image", "rm", tag], check=True)


if __name__ == "__main__":
    verify()
