import gzip
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import app
from catalog_snapshot import select_catalog
from gamepass import resolve_catalog
from gamepass_view import enrich_gamepass
from refresh_daily import timeout_for
import steam_history_daily as daily


class ClassicStationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.full = self.root / "games.json"
        self.preview = self.root / "games_preview.json"
        self.now = datetime.now(timezone.utc)
        self.client = app.app.test_client()
        context = patch.object(app, "DATA_FILE", str(self.full))
        context.start()
        self.addCleanup(context.stop)

    def snapshot(self, path, age=0, appid=1):
        preview = path == self.preview
        doc = dict(generated_at=(self.now - timedelta(hours=age)).isoformat(),
                   coverage=dict(complete_catalog=not preview, status="preview" if preview else "complete"),
                   blocks=[dict(games=[dict(appid=appid, is_new=True)])])
        path.write_text(json.dumps(doc), encoding="utf-8")

    def test_preview_keeps_old_snapshot_and_never_claims_full_health(self):
        self.snapshot(self.full, 48)
        before = self.full.read_bytes()
        self.snapshot(self.preview, appid=2)
        result = self.client.get("/api/games")
        self.assertEqual(result.status_code, 200)
        self.assertFalse(result.json["coverage"]["complete_catalog"])
        self.assertFalse(result.json["blocks"][0]["games"][0]["is_new"])
        self.assertEqual(before, self.full.read_bytes())
        health = self.client.get("/healthz")
        self.assertEqual(health.status_code, 503)
        self.assertTrue(health.json["preview_fresh"])
        self.assertFalse(health.json["catalog_fresh"])

    def test_cache_invalidates_on_full_publication_and_gzip_matches(self):
        self.snapshot(self.preview, appid=2)
        self.assertEqual(self.client.get("/api/games").json["blocks"][0]["games"][0]["appid"], 2)
        self.snapshot(self.full, appid=33)
        response = self.client.get("/api/games", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(response.headers["Content-Encoding"], "gzip")
        self.assertEqual(json.loads(gzip.decompress(response.data))["blocks"][0]["games"][0]["appid"], 33)
        self.assertEqual(gzip.decompress(response.data), self.client.get("/api/games").data)

    def test_corrupt_empty_or_stale_catalog_is_not_a_reference(self):
        self.full.write_text("{", encoding="utf-8")
        self.assertEqual(self.client.get("/api/games").status_code, 503)
        for age in (40, -3):
            self.snapshot(self.preview, age)
            self.assertEqual(select_catalog(self.full, now=self.now), {})

    def test_post_profile_does_not_echo_key(self):
        profile = "76561198000000000"
        key = "A" * 32
        with patch.object(app, "_resolve_steamid64", return_value=(profile, None)), \
                patch.object(app, "_fetch_wishlist", return_value=([3], None)), \
                patch.object(app, "_fetch_owned", return_value=([4], None)) as own:
            r = self.client.post("/api/steam-user", json=dict(profile=profile, key=key))
            self.assertTrue(r.json["ok"])
            own.assert_called_once_with(profile, key)
            self.assertNotIn(key, r.text)
            self.assertEqual(r.headers["Cache-Control"], "no-store")
            self.assertEqual(self.client.get("/api/steam-user?profile=" + profile + "&key=x").status_code, 400)
            self.assertTrue(self.client.get("/api/steam-user?profile=" + profile).json["ok"])

    def test_history_resume_rechecks_missing_and_failed_ids_only(self):
        self.full.write_text(json.dumps({"blocks": [{"games": [{"appid": i} for i in (1, 2, 3)]}]}))
        def first(batch):
            if batch == ["2"]:
                raise ValueError("offline")
            return {"1": {"success": False}}
        partial = daily.run(self.root, fetch_batch=first, batch_size=1, now=self.now)
        self.assertEqual(partial["last_run"]["status"], "partial")
        seen = []
        def retry(batch):
            seen.extend(batch)
            return {i: {"success": False} for i in batch}
        result = daily.run(self.root, fetch_batch=retry, now=self.now)
        self.assertCountEqual(seen, ["2", "3"])
        self.assertEqual(result["last_run"]["cached_today"], 1)
        self.assertEqual(result["coverage"]["monitored_count"], 3)
        self.assertGreater(timeout_for("steam_history_daily.py"), 683 * 3)

    def test_membership_and_titles_have_independent_freshness(self):
        recent = self.now.isoformat()
        prev = {"A": dict(id="A", metadata_at=recent, title="Alpha", url="https://example.org/")}
        with patch("gamepass.resolve", return_value={"B": dict(id="B", title="Beta")}) as lookup:
            details = resolve_catalog(["A", "B"], prev, self.now)
            lookup.assert_called_once_with(["B"])
            self.assertEqual(set(details), {"A", "B"})
        snapshot = dict(catalog=list(details.values()), active_ids=["A", "B"], membership_checked_at=recent)
        old = dict(active_ids=["A"], membership_checked_at=(self.now - timedelta(hours=7)).isoformat())
        view = enrich_gamepass(snapshot, old, self.now)
        self.assertEqual(len(view["catalog"]), 2)
        self.assertFalse(view["membership_stale"])
