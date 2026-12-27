import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path

from fastapi.testclient import TestClient

import app
import storage
from radar import radar
from sample import seed


def offer(**values):
    row = dict(id="steam:42", title="Aventura", store="Steam", kind="sale",
               regular=8000, price=2000, reviews=5000, positive=4900, platform="PC",
               url="https://store.steampowered.com/app/42/")
    row.update(values)
    return row


class Integration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name)/"db"
        self.client = TestClient(app.create_app(self.db))
        self.addCleanup(self.client.close)
        self.now = datetime.now(timezone.utc)-timedelta(minutes=1)

    def publish(self, *rows, feed="steam", days=0):
        storage.publish(self.db, feed, rows, self.now-timedelta(days=days))

    def query(self, **prefs):
        response = self.client.post("/api/radar", json=prefs)
        self.assertEqual(200, response.status_code)
        return response.json()

    def test_first_run_and_contract(self):
        self.assertEqual("empty", self.client.get("/healthz").json()["status"])
        self.assertEqual([], self.query()["items"])
        self.assertEqual(404, self.client.get("/api/history/steam:42").status_code)
        self.assertEqual(200, self.client.get("/docs").status_code)
        self.assertIn("/api/radar", self.client.get("/openapi.json").json()["paths"])
        for body in [dict(budget=1.5), dict(targets={"steam:42":-1}), dict(budget=True),
                     dict(key="invalid"), dict(saved=["https://example.com/"])]:
            self.assertEqual(422, self.client.post("/api/radar", json=body).status_code)

    def test_budget_target_and_profile_isolation(self):
        self.publish(offer(), offer(id="steam:94", title="Outra", price=2500))
        q = self.query(saved=["steam:94", "steam:99"], targets={"steam:42":2100}, budget=2000)
        self.assertEqual(["steam:42"], q["alerts"])
        self.assertEqual(["steam:99"], q["missing"])
        self.assertEqual(["steam:42"], q["basket"]["ids"])
        self.assertEqual(6000, q["basket"]["savings"])
        self.assertEqual([], self.client.get("/api/radar").json()["basket"]["ids"])
        self.assertEqual([], self.query(owned=["steam:42"], targets={"steam:42":2500})["alerts"])
        self.assertEqual([], self.query(hidden=["steam:42"], targets={"steam:42":2500})["alerts"])
        self.assertEqual([], self.query(targets={"steam:42":1500})["basket"]["ids"])

    def test_stale_or_expired_is_not_actionable(self):
        self.publish(offer(), days=2)
        q = self.query(targets={"steam:42":2200})
        self.assertEqual([], q["alerts"])
        self.assertEqual("unknown", q["items"][0]["verdict"])
        self.assertEqual("degraded", self.client.get("/healthz").json()["status"])
        self.publish(offer(ends_at=self.now.isoformat()))
        q = self.query(targets={"steam:42":2200})
        self.assertEqual("expired", q["items"][0]["verdict"])
        self.assertEqual([], q["alerts"])
        self.assertEqual([], q["basket"]["ids"])

    def test_failure_and_atomic_replacement(self):
        self.publish(offer(), days=1)
        bad = offer(id="steam:43", price=-1)
        with self.assertRaises(ValueError):
            self.publish(offer(price=1), bad)
        with self.assertRaises(ValueError):
            self.publish()
        with self.assertRaises(ValueError):
            self.publish(offer(url="https://store.steampowered.com.invalid/"))
        def fail():
            raise ValueError("sensitive")
        with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            self.assertEqual(1, app.refresh(self.db, {"steam":fail, "epic_free":lambda:[]}))
        q = self.query()
        self.assertEqual(2000, q["items"][0]["price"])
        self.assertEqual(1, q["items"][0]["observations"])
        self.assertIsNone(q["items"][0]["low"])
        self.assertNotIn("sensitive", json.dumps(q))
        self.assertEqual((self.now-timedelta(days=1)).isoformat(), q["feeds"]["steam"]["success"])
        self.assertFalse(q["feeds"]["epic_free"]["stale"])

    def test_edition_store_and_subscription(self):
        self.publish(offer())
        other = offer(id="gog:20", store="GOG", title="Aventura Deluxe", price=1000,
                      url="https://www.gog.com/game/aventura")
        self.publish(other, feed="gog")
        self.assertEqual([], self.query()["items"][0]["alternatives"])
        self.publish(dict(other, title="AVENTURA"), feed="gog")
        x = self.query(saved=["steam:42","gog:20"])
        self.assertEqual(["gog:20"], x["basket"]["ids"])
        steam = next(row for row in x["items"] if row["id"]=="steam:42")
        self.assertEqual(1000, steam["cheaper_by"])
        self.publish(offer(id="gamepass:A", kind="subscription", price=None, regular=None,
                           store="Xbox Game Pass", url="https://www.microsoft.com/"), feed="gamepass")
        q = self.query(gamepass=True, targets={"steam:42":2000})
        self.assertEqual([], q["alerts"])
        self.assertEqual([], q["basket"]["ids"])
        self.assertTrue(all(x["verdict"]=="included" for x in q["items"]))

    def test_zero_giveaway_never_creates_paid_price_history(self):
        self.publish(offer(id="epic:abc", kind="free", price=0, store="Epic Games",
                           url="https://store.epicgames.com/"), feed="epic_free")
        q = self.query(saved=["epic:abc"])
        self.assertEqual("claim", q["items"][0]["verdict"])
        self.assertEqual(["epic:abc"], q["alerts"])
        self.assertEqual([], q["basket"]["ids"])
        self.assertEqual(404, self.client.get("/api/history/epic:abc").status_code)

    def test_history_survives_catalog_change(self):
        self.publish(offer(price=1250), days=40)
        self.publish(offer(price=2700), days=30)
        self.publish(offer())
        item = self.query()["items"][0]
        self.assertEqual((1250, 1975, "wait"), (item["low"], item["median"], item["verdict"]))
        self.publish(offer(id="steam:23"))
        history = self.client.get("/api/history/steam:42").json()
        self.assertEqual([1250,2700,2000], [x["price"] for x in history["points"]])
        self.assertEqual(1250, history["floors"][0]["price"])

    def test_v1_import_atomic_and_idempotent(self):
        at = (self.now-timedelta(days=20)).isoformat()
        raw = dict(schema_version=1, games={"42":dict(low_cents=900, low_at=at,
                   last_price_cents=2400, last_checked=self.now.isoformat(), country="BR",currency="BRL")},
                   historical={"42":dict(low_cents=800, country="BR", currency="USD", shop_id=61,
                                          low_at=at, checked_at=self.now.isoformat())})
        path = self.db.parent/"history.json"
        path.write_text(json.dumps(raw))
        with self.assertRaises(ValueError):
            storage.import_v1(self.db, path)
        self.assertEqual(404, self.client.get("/api/history/steam:42").status_code)
        raw["historical"]["42"]["currency"]="BRL"
        path.write_text(json.dumps(raw))
        for _ in range(2):
            self.assertEqual((1,1), storage.import_v1(self.db, path))
        result = self.client.get("/api/history/steam:42").json()
        self.assertEqual(2,len(result["points"]))
        self.assertEqual({800,900}, {x["price"] for x in result["floors"]})
        self.assertEqual([],self.query()["items"])

    def test_upcoming_epic_converts_to_active_without_losing_alert(self):
        free = offer(id="epic:abc", kind="free", price=0, store="Epic Games",
                     url="https://store.epicgames.com/")
        pending = "epic:abc:upcoming"
        self.publish(dict(free, id=pending, kind="upcoming", price=None), feed="epic_free")
        self.assertEqual([], self.query(saved=[pending])["alerts"])
        self.publish(free, feed="epic_free")
        result = self.query(saved=[pending], targets={pending:0})
        self.assertEqual({"epic:abc:upcoming":"epic:abc"}, result["aliases"])
        self.assertEqual([], result["missing"])
        self.assertEqual(["epic:abc"], result["alerts"])
        self.assertTrue(result["items"][0]["saved"])

    def test_steam_preorder_is_not_a_buy_even_if_target_met(self):
        from unittest.mock import patch
        import sources
        game = {"name":"Aventura","steam_appid":42,"type":"game",
                "price_overview":{"initial":8000,"final":2000,"currency":"BRL"},
                "release_date":{"coming_soon":True}}
        with patch.object(sources, "_get", return_value={"42":{"success":True,"data":game}}):
            rows = sources.collectors(appids=[42])["steam_tracked"]()
        self.publish(*rows, feed="steam_tracked")
        for step in range(2):
            if step:
                self.publish(offer(kind="release", starts_at=(self.now+timedelta(days=2)).isoformat()),
                             feed="steam_releases")
                self.publish(offer())
            result = self.query(targets={"steam:42":2000})
            self.assertEqual("watch", result["items"][0]["verdict"])
            self.assertEqual([], result["alerts"])
            self.assertEqual([], result["basket"]["ids"])

    def test_free_soon_blocks_purchase_and_respects_edition(self):
        self.publish(offer())
        pending = offer(id="epic:ABC:upcoming", kind="upcoming", price=None, store="Epic Games",
                        url="https://store.epicgames.com/", starts_at=(self.now+timedelta(days=6)).isoformat(),
                        ends_at=(self.now+timedelta(days=13)).isoformat())
        self.publish(pending, feed="epic_free")
        result = self.query(saved=["steam:42"])
        item = next(x for x in result["items"] if x["id"] == "steam:42")
        self.assertEqual("wait", item["verdict"])
        self.assertIn("gratuito", item["reasons"][0])
        self.assertEqual([], result["basket"]["ids"])
        self.publish(dict(pending, edition="Deluxe"), feed="epic_free")
        self.assertEqual(["steam:42"], self.query(saved=["steam:42"])["basket"]["ids"])

    def test_demo_and_host_boundary(self):
        other = self.db.parent/"demo.db"
        seed(other, self.now)
        self.assertEqual(8, len(radar(other, {}, self.now)["items"]))
        self.assertEqual([], self.query()["items"])
        for host in ("0.0.0.0", "8.8.8.8", "169.254.1.1"):
            with self.assertRaises(ValueError):
                app.private_host(host)
        self.assertEqual("192.168.2.11", app.private_host("192.168.2.11"))
