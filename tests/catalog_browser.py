"""Focused local catalog refresh, offline and filter checks; no external service."""

import os
import sys
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory() as tmp:
    from isolated_storage import fresh_storage

    fresh_storage(tmp)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "server:app",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=root,
    )
    try:
        for _ in range(60):
            try:
                if urllib.request.urlopen(url + "/health", timeout=1).status == 200:
                    break
            except OSError:
                time.sleep(0.1)
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
            page = browser.new_page(locale="ru-RU", reduced_motion="reduce")
            page.set_default_timeout(15000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url + "/catalog?q=nonexistent-fixture")
            expect(page.locator("#catalog-freshness")).to_contain_text(
                "Каталог получен"
            )
            expect(page.locator("#tours .tour")).to_have_count(0)
            page.context.set_offline(True)
            expect(page.locator("#catalog-freshness")).to_contain_text("Нет соединения")
            page.click("[data-a=refreshCatalog]")
            expect(page.locator("#main")).to_have_attribute("aria-busy", "false")
            expect(page.locator("#toast")).to_contain_text("Обновление не удалось")
            assert "nonexistent-fixture" in page.url
            page.context.set_offline(False)
            page.click("[data-a=refreshCatalog]")
            expect(page.locator("#main")).to_have_attribute("aria-busy", "false")
            assert "nonexistent-fixture" in page.url
            page.click("[data-a=reset]")
            expect(page.locator("#tours .tour").first).to_be_visible()
            expect(page.locator("#catalog-freshness")).to_contain_text(
                "Каталог получен"
            )
            assert not errors, errors
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)
print("PASS catalog loading, offline/retry, preserved filters and reset")
