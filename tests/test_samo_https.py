"""SearchTour_PRICES contract against an ephemeral HTTPS operator on loopback."""

import json
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit

import api
import supply


@unittest.skipUnless(shutil.which("openssl"), "local HTTPS fixture requires openssl")
class Operator(unittest.TestCase):
    login = api.TestTravel.login
    setUp = api.TestTravel.setUp

    def test_samo_prices(self):
        calls = []

        class Partner(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass  # Never log the token-bearing query string.

            def do_GET(self):
                params = dict(parse_qsl(urlsplit(self.path).query))
                calls.append(params)
                page = params.get("PRICEPAGE", "1")
                offers = (
                    [{"id": page, "hotel": "Отель " + page}] if int(page) < 3 else []
                )
                self.send_response(200)
                self.end_headers()
                self.wfile.write(
                    json.dumps({"SearchTour_PRICES": {"prices": offers}}).encode()
                )

        with (
            tempfile.TemporaryDirectory() as folder,
            HTTPServer(("127.0.0.1", 0), Partner) as server,
        ):
            cert, key = Path(folder) / "local.crt", Path(folder) / "local.key"
            subprocess.run(
                [
                    "openssl",
                    "req",
                    "-x509",
                    "-newkey",
                    "rsa:2048",
                    "-nodes",
                    "-subj",
                    "/CN=localhost",
                    "-addext",
                    "subjectAltName=IP:127.0.0.1",
                    "-keyout",
                    key,
                    "-out",
                    cert,
                    "-days",
                    "1",
                ],
                check=True,
                stderr=subprocess.DEVNULL,
            )
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            server.socket = context.wrap_socket(server.socket, server_side=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with (
                    patch.object(supply, "DEMO", False),
                    patch.dict(
                        os.environ,
                        SAMO_API_URL=f"https://127.0.0.1:{server.server_port}/export/default.php",
                        SAMO_TOKEN="fixture",
                        SAMO_CURRENCY_ID="7",
                        SSL_CERT_FILE=str(cert),
                        NO_PROXY="127.0.0.1",
                        no_proxy="127.0.0.1",
                    ),
                ):
                    q = dict(
                        country=1,
                        origin=2,
                        start=date.today().isoformat(),
                        nights=4,
                        adults=2,
                        ages=[4, 8],
                    )
                    path = "/api/admin/samo"
                    self.assertEqual(self.guest.post(path, json=q).status_code, 403)
                    pages = [
                        self.manager.post(path, json=q | dict(page=i))
                        .raise_for_status()
                        .json()
                        for i in (1, 2, 3)
                    ]
                    self.assertEqual(
                        [p[0]["hotel"] for p in pages[:2]], ["Отель 1", "Отель 2"]
                    )
                    self.assertEqual(pages[2], [])
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(len(calls), 3)
        first = calls[0]
        self.assertEqual(first["action"], "SearchTour_PRICES")
        self.assertEqual(
            [first[k] for k in ("ADULT", "CHILD", "AGES", "CURRENCY")],
            ["2", "2", "4,8", "7"],
        )
        for i, call in enumerate(calls, 1):
            self.assertEqual(call, first | {"PRICEPAGE": str(i)})
