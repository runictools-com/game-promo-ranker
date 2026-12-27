"""Provas de integração sem depender da internet nem de uma conta Steam."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from html.parser import HTMLParser
from pathlib import Path
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
import storage


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.local = set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in ("src", "href") and value and value.startswith("/"):
                self.local.add(value)


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_update_scheduler_and_local_assets(self):
        called = Event()
        service = app.create_app(self.folder/"test.db", periodic=(called.set, 600))
        with TestClient(service) as client:
            self.assertTrue(called.wait(2))
            parser = Links()
            for url in ("/", "/docs"):
                response = client.get(url)
                self.assertEqual(200, response.status_code)
                self.assertEqual("no-store", response.headers["cache-control"])
                parser.feed(response.text)
            self.assertTrue({"/web/app.js","/web/style.css","/assets/swagger-ui-bundle.js"} <= parser.local)
            for path in parser.local | {"/assets/anime.esm.js","/assets/manrope.woff2","/assets/dm-sans.woff2"}:
                self.assertEqual(200, client.get(path).status_code, path)
            for path in ("/web/app.js", "/web/logic.mjs", "/assets/anime.esm.js"):
                response = client.get(path)
                self.assertIn("javascript", response.headers["content-type"])
            self.assertEqual(404, client.get("/data/ranker.sqlite3").status_code)
            self.assertEqual(404, client.get("/app.py").status_code)

    def cli(self, *arguments):
        buf = io.StringIO()
        with patch.object(sys, "argv", ["app.py", "--data", str(self.folder), *arguments]), redirect_stdout(buf):
            self.assertEqual(0, app.main())
        return buf.getvalue()

    def test_cli_demo_isolation_and_real_profile(self):
        profile = self.folder/"profile.json"
        profile.write_text(json.dumps(dict(budget=2500, saved=["steam:504230","steam:1145360"])))
        demo = json.loads(self.cli("report", "--demo", "--profile", str(profile)))
        self.assertTrue(demo["demo"])
        self.assertEqual(1, demo["basket"]["count"])
        self.assertLessEqual(demo["basket"]["total"], 2500)
        real = json.loads(self.cli("report"))
        self.assertFalse(real["demo"])
        self.assertEqual([], real["items"])

    def test_cli_refresh_tracks_only_saved_steam_ids(self):
        profile = self.folder/"profile.json"
        profile.write_text(json.dumps(dict(targets={"steam:22":999}, saved=["steam:11","gog:42"])))
        with patch("sources.collectors", return_value={"epic_free":lambda:[]}) as collect:
            self.cli("refresh", "--pages", "0", "--profile", str(profile), "--only", "epic_free")
        collect.assert_called_once_with(pages=0, appids=["11","22"])
        with storage.connect(self.folder/"ranker.sqlite3") as db:
            self.assertEqual(["epic_free"], list(storage.status(db, app.utcnow())))

    def test_serve_defaults_to_loopback(self):
        with patch("uvicorn.run") as run:
            self.cli("serve", "--every", "6")
        self.assertEqual({"host":"127.0.0.1","port":8177,"access_log":False}, run.call_args.kwargs)
