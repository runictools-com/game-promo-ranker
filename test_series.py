"""Importação isolada com dados sintéticos e banco temporário."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import storage


def point(day="2020-02-29", amount=18.49):
    return {"d": day, "p": amount}


class SeriesImport(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "test.db"
        self.file = Path(tmp.name) / "price_series_br_app_v2.json"
        storage.init(self.db)
        stamp = "2020-02-29T09:00:00+00:00"
        with storage.connect(self.db) as db:
            storage.observe(db, "steam:1145360", stamp, 1849)
            storage.observe(db, "steam:2", stamp, 1)
            storage.observe(db, "gog:3", stamp, 1)
            storage.floor(db, "steam:4", "external", 1, stamp, stamp)

    def load(self, payload):
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        self.file.write_text(raw, encoding="utf-8-sig")
        return storage.import_series(self.db, self.file)

    def read(self, table):
        with storage.connect(self.db) as db:
            return [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY 1,2")]

    def test_exact_decimal_idempotence_and_preservation(self):
        payload = {"1145360": [point(), point("2020-03-01", 20)],
                   "2": [point(amount=0.29), point("2020-03-01", 1.2)]}
        floors, history = self.read("floors"), self.read("history")
        self.assertEqual(4, self.load(payload))
        storage.init(self.db)
        self.assertEqual(4, self.load(payload))
        self.assertEqual(self.read("daily"), [
            ("steam:1145360", "2020-02-29", 1849), ("steam:1145360", "2020-03-01", 2000),
            ("steam:2", "2020-02-29", 29), ("steam:2", "2020-03-01", 120)])
        self.assertEqual(history, self.read("history"))
        self.assertEqual(floors, self.read("floors"))

    def test_only_registered_observed_steam_skus(self):
        for key in ("3", "4", "5", "02", "steam:2", "２", "0"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.load({"1145360": [point()], key: [point()]})
            self.assertEqual([], self.read("daily"))

    def test_rejects_entire_import_on_conflict_or_price_below_floor(self):
        self.load({"1145360": [point()]})
        before = self.read("daily")
        for amount in [18.48, 18.50]:
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                self.load({"2": [point()], "1145360": [point(amount=amount)]})
            self.assertEqual(before, self.read("daily"))
        self.assertEqual(2, self.load({"1145360": [point(), point("2020-03-02", 25)]}))
        self.assertEqual(2, len(self.read("daily")))

    def test_strict_json_shape_and_duplicates(self):
        cases = [[], {}, {"2": {}}, {"2": []}, {"2": [None]}, {"2": [{"p": 1}]},
                 {"2": [dict(point(), currency="USD")]}, {"2": [point(), point()]},
                 '{"2":[{"d":"2020-01-01","p":1,"p":2}]}',
                 '{"2":[{"d":"2020-01-01","p":1}],"2":[{"d":"2020-01-02","p":2}]}']
        for payload in cases:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.load(payload)
        self.assertEqual([], self.read("daily"))

    def test_strict_utc_day_and_money(self):
        for day in ["2019-02-29", "9999-12-31", "2020-W01-2", "20200101",
                    "2020-01-01T00:00:00Z", None, 1]:
            with self.subTest(day=day), self.assertRaises(ValueError):
                self.load({"2": [point(day)]})
        for value in [0, -1, 0.291, 100000000.01, True, "2.50", None, float("nan"), float("inf")]:
            with self.subTest(price=value), self.assertRaises(ValueError):
                self.load({"2": [point(amount=value)]})
        self.assertEqual([], self.read("daily"))


if __name__ == "__main__":
    unittest.main()
