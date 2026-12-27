"""Busca Steam de ponta a ponta, sem rede nem arquivos da instalação."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup

import steam_sale_ranker as ranker


def card(appid, score="97% of the 24,949 user reviews for this game are positive."):
    return f"""<a href="https://store.steampowered.com/app/{appid}/Example/?snr=1"
        data-ds-appid="{appid}" data-ds-itemkey="App_{appid}" data-ds-descids="[1,2,5]"
        class="search_result_row ds_collapse_flag">
        <span class="title">Exemplo {appid}</span>
        <span class="search_review_summary positive"
            data-tooltip-html="Very Positive&lt;br&gt;{score}"></span>
        <div class="discount_block" data-discount="20">
          <div class="discount_original_price">R$53,47</div>
          <div class="discount_final_price">R$42,77</div>
        </div></a>"""


def response(start, limit, total=43718, markup=None):
    if markup is None:
        markup = "".join(card(index + 1) for index in range(start, start + limit))
    output = Mock(status_code=200)
    output.json.return_value = dict(total_count=total, results_html=markup, success=1, start=start)
    return output


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(patch.object(ranker, "COLLECTION_COVERAGE", {"strategies": []}))
        self.enterContext(patch.object(ranker, "fetch_tag_names", return_value={}))
        self.enterContext(patch.object(ranker, "_search_last_call", None))
        self.get = self.enterContext(patch.object(ranker.requests, "get"))
        self.sleep = self.enterContext(patch.object(ranker.time, "sleep"))

    def collect(self, path, *args):
        with patch.object(ranker.sys, "argv", ["ranker", "--json", str(path), *args]):
            ranker.main()
        return json.loads(path.read_text(encoding="utf-8"))

    def test_search_formats_and_unambiguous_identity(self):
        def parse(markup):
            return ranker._parse_row(BeautifulSoup(markup, "html.parser").a)
        good = card(42)
        self.assertEqual(parse(good)["total_reviews"], 24949)
        br = card(42, "94 % das 12.345 análises são positivas.").replace("data-tooltip-html", "aria-label")
        self.assertEqual((parse(br)["pct_positive"], parse(br)["total_reviews"]), (94, 12345))
        for invalid in [good.replace("[1,2,5]", "[3]"), good.replace("App_42", "Sub_42"),
                        good.replace("store.steampowered.com", "example.org"),
                        good.replace('appid="42"', 'appid="42,43"'),
                        good.replace("R$42,77", "R$indisponível"),
                        good.replace("97%", "inconclusivo")]:
            self.assertIsNone(parse(invalid))

    def test_preview_only_writes_independent_json_and_keeps_logical_pages(self):
        self.get.side_effect = [response(0, 100), response(100, 50)]
        originals = {"games.json": b"original", "_prev_appids.json": b'["1"]',
                     ranker.META_CACHE_NAME: b"{}", ranker.HIST_CACHE_NAME: b"{}",
                     ranker.PRICE_SERIES_NAME: b"{}"}
        for name, contents in originals.items():
            (self.root/name).write_bytes(contents)
        path = self.root/"games_preview.json"
        result = self.collect(path, "--preview-pages", "3")
        self.assertEqual({p.name: p.read_bytes() for p in self.root.iterdir() if p != path}, originals)
        self.assertEqual(result["total_collected"], 150)
        self.assertEqual(result["coverage"]["status"], "preview")
        self.assertFalse(result["coverage"]["complete_catalog"])
        self.assertEqual(result["coverage"]["pages_scanned"], 3)
        self.assertEqual(result["coverage"]["total_available"], 43718)
        self.assertEqual([(x.kwargs["params"]["start"], x.kwargs["params"]["count"])
                          for x in self.get.call_args_list], [(0, 100), (100, 50)])

    def test_preview_cannot_overwrite_trusted_files(self):
        for name in ("games.json", "GAMES.JSON", "steam_price_history.json", "_prev_appids.json",
                     ranker.META_CACHE_NAME, ranker.HIST_CACHE_NAME, ranker.PRICE_SERIES_NAME):
            with self.assertRaises(SystemExit):
                self.collect(self.root/name, "--preview-pages", "1")
        self.get.assert_not_called()
        self.assertFalse(list(self.root.iterdir()))

    def test_exhaustion_does_not_turn_preview_into_complete_catalog(self):
        self.get.return_value = response(0, 1, total=1)
        data = self.collect(self.root/"preview.json", "--preview-pages", "1")
        self.assertFalse(data["coverage"]["complete_catalog"])

    def test_complete_even_when_legacy_argument_is_one_and_metadata_disabled(self):
        self.get.side_effect = [response(0, 100, 101), response(100, 1, 101)]
        data = self.collect(self.root/"games.json", "1", "--meta-batch", "0")
        self.assertTrue(data["coverage"]["complete_catalog"])
        self.assertEqual(data["total_collected"], 101)
        self.assertEqual(data["coverage"]["pages_scanned"], 3)
        self.assertTrue((self.root/"steam_price_history.json").is_file())
        self.assertEqual(self.get.call_count, 2)

    def test_partial_catalog_failure_preserves_files(self):
        path = self.root/"games.json"
        path.write_bytes(b"anterior")
        for bad in [response(100, 99, 200), response(100, 0, 200, "<p>Erro</p>"),
                    response(0, 100, 200), response(100, 100, 200,
                    "".join(card(i) for i in range(100, 0, -1))), ranker.requests.Timeout()]:
            self.get.side_effect = [response(0, 100, 200), bad]
            with self.assertRaisesRegex(RuntimeError, "offset 100"):
                self.collect(path)
            self.assertEqual(path.read_bytes(), b"anterior")
            self.assertEqual(list(self.root.iterdir()), [path])
            self.assertFalse(ranker.COLLECTION_COVERAGE["complete_catalog"])
            self.assertEqual(ranker.COLLECTION_COVERAGE["status"], "failed")

    def test_retry_after_and_pacing(self):
        limited = Mock(status_code=429, headers={})
        self.get.side_effect = [limited, response(0, 1, 1)]
        with patch.object(ranker.time, "monotonic", return_value=55):
            ranker._search_get({"count": 100})
        self.sleep.assert_any_call(90)
        self.sleep.assert_any_call(3.5)
        limited.headers = {"Retry-After": "3600"}
        limited.raise_for_status.side_effect = ranker.requests.HTTPError("429", response=limited)
        self.get.side_effect = [limited]
        with self.assertRaises(ranker.requests.HTTPError):
            ranker._search_get({"count": 100})

    def test_optional_enrichment_stops_on_first_429(self):
        self.get.return_value = Mock(status_code=429)
        games = [{"appid": "42"}, {"appid": "43"}]
        with patch.object(ranker, "_meta_blocked", [False]):
            ranker.seed_meta_cache(games, str(self.root/ranker.META_CACHE_NAME))
        self.assertEqual(self.get.call_count, 1)


if __name__ == "__main__":
    unittest.main()
