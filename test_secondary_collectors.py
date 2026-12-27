"""Regressões do Catarse, Epic e feed PS Plus com respostas públicas simuladas."""
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch

import catarse
import discovery
import epic_deals
import free_games

NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)


def island(*items):
    values = []
    for item in items:
        fields = {}
        for key, value in item.items():
            fields[key] = len(values)
            values.append(value)
        values.append(fields)
    return '<script data-id="1" type="application/x-island">' + json.dumps(values) + '</script>'


class CatarseIslands(unittest.TestCase):
    project = dict(slug="cartas", categoryId=2, goalAmount=90000, fundsCollected=99999,
                   title="Mistério", status="Launch", summary=None, thumbnail="/_ugc/a.jpg",
                   startDate="2026-12-01T12:00:00Z", endDate="2026-12-29T18:00:00Z")
    details = dict(slug="cartas", goalAmount=90000, contributorsCount=119,
                   story="<p>Um jogo de cartas de dedução.</p>")

    def collect(self, details, **changes):
        page = island(dict(self.project, **changes)) + details
        return catarse.collect_catarse(island(self.project), NOW, lambda url: page,
                                        discovery.qualify_campaign, discovery.public_image_url)

    def test_story_and_true_supporters_are_local_to_each_project(self):
        other = dict(self.details, slug="outro", contributorsCount=900)
        row, = self.collect(island(other, self.details))
        self.assertEqual((row["backers"], row["pledged"], row["goal"]), (119, 999.99, 900))
        self.assertEqual(row["image"], "https://www.catarse.com.br/_ugc/a.jpg")
        self.assertEqual(self.collect(island(other)), [])
        self.assertEqual(self.collect(island(self.details), startDate="2026-12-27T13:00:00Z"), [])
        self.assertEqual(self.collect(island(self.details), isAdultContent=True), [])

    def test_broken_listing_or_reference_not_silent_success(self):
        with self.assertRaises(ValueError):
            self.collect('<script type="application/x-island">[{"slug":0,"goalAmount":9}]</script>')
        with self.assertRaises(ValueError):
            catarse.collect_catarse(island(dict(self.project, categoryId=5)), NOW,
                                    None, discovery.qualify_campaign, discovery.public_image_url)


def offer(price=0, original=5500, currency="BRL", **changes):
    return dict({"id": "abc", "title": "Aventura", "offerMappings": [{"pageSlug": "aventura-gold"}],
                 "catalogNs": {"mappings": [{"pageSlug": "aventura-base"}]},
                 "price": {"totalPrice": {"currencyCode": currency, "discountPrice": price,
                                          "originalPrice": original}}}, **changes)


def window(start=26, end=28, percent=0):
    return {"promotionalOffers": [{"startDate": f"2026-12-{start}T12:00:00Z",
                                   "endDate": f"2026-12-{end}T12:00:00Z",
                                   "discountSetting": {"discountType": "PERCENTAGE",
                                                       "discountPercentage": percent}}]}


def page(*items, total=None):
    data = {"elements": list(items), "paging": {"total": len(items) if total is None else total}}
    return Mock(**{"json.return_value": {"data": {"Catalog": {"searchStore": data}}}})


class EpicTests(unittest.TestCase):
    def fetch(self, *items):
        with patch("free_games.requests.get", return_value=page(*items)):
            return free_games.fetch_epic(NOW)

    def test_current_uses_rule_price_region_and_clock(self):
        event = {"promotionalOffers": [window(25, 27), window(27, 29)]}
        game = offer(promotions=event)
        current, upcoming = self.fetch(
            game, game, offer(currency="USD", promotions=event, title="USD"),
            offer(price=1, promotions=event, title="Pago"),
            offer(original=0, promotions=event, title="Permanente"),
            offer(promotions={"promotionalOffers": [window(percent=10)]}, title="Desconto"))
        self.assertEqual(upcoming, [])
        item, = current
        self.assertEqual(item["title"], "Aventura")
        self.assertTrue(item["free_from"].startswith("2026-12-27"))
        self.assertTrue(item["url"].endswith("/p/aventura-gold"))

    def test_paid_sale_does_not_hide_future_giveaway(self):
        event = dict(promotionalOffers=[window(percent=15)],
                     upcomingPromotionalOffers=[window(28, 29)])
        current, upcoming = self.fetch(offer(price=1200, promotions=event))
        self.assertEqual(current, [])
        self.assertEqual(len(upcoming), 1)

    def test_vault_zero_base_and_mystery_require_timed_active_offer(self):
        item = offer(original=0, offerMappings=[], catalogNs={}, productSlug="jogo/home",
                     status="ACTIVE", categories=[{"path": "freegames/vaulted"}],
                     promotions={"promotionalOffers": [window()]})
        future = dict(item, productSlug="[]", promotions={"upcomingPromotionalOffers": [window(28, 29)]})
        current, upcoming = self.fetch(item, future, dict(item, status="INACTIVE", title="Inativo"),
                                       dict(item, productSlug="[]", title="Oculto"))
        active, = current
        preview, = upcoming
        self.assertTrue(active["url"].endswith("/p/jogo"))
        self.assertEqual(preview["url"], free_games.FREE_GAMES_PAGE)
        self.assertEqual(preview["title"], "Jogo misterioso da Epic")

    def test_no_evidence_of_region_or_response_shape(self):
        for rows in [[], [offer(currency="USD", promotions={})], [offer()]]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.fetch(*rows)

    def test_no_overwrite_with_partial_or_repeated_sales(self):
        first = page(offer(price=1250), total=2)
        for next_page in [first, page(), Mock(**{"json.return_value": {"errors": [{"code": 500}]}})]:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "epic.json"
                path.write_bytes(b'{"total": 42}')
                with patch("epic_deals.requests.post", side_effect=[first, next_page]), \
                     patch("sys.argv", ["epic_deals.py", "--json", str(path)]), \
                     redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    epic_deals.main()
                self.assertEqual(path.read_bytes(), b'{"total": 42}')

    def test_sales_keep_offer_edition(self):
        item, = epic_deals.build_entries([offer(price=1250)])
        self.assertTrue(item["url"].endswith("/p/aventura-gold"))
        self.assertEqual(item["sale_price"], "R$ 12,50")

    def test_corrupted_free_history_is_not_discarded(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "free.json"
            path.write_bytes(b'{"history": [')
            with patch("free_games.fetch_epic", return_value=([], [])), \
                 patch("free_games.fetch_psn", return_value=([], [])), \
                 patch("sys.argv", ["free_games.py", "--json", str(path)]), self.assertRaises(ValueError):
                free_games.main()
            self.assertEqual(path.read_bytes(), b'{"history": [')

    def test_psn_abbreviated_pubdate_does_not_move_old_post_to_next_year(self):
        state, _ = free_games._parse_psn_item(
            "PlayStation Plus Monthly Games for November: One", "<h2>One | PS5</h2>",
            "", "Tue, 03 Nov 2026 10:00:00 +0000", NOW)
        self.assertEqual(state, "expired")


class SteamPriceComparisons(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.full = Path(folder.name) / "games.json"
        self.preview = self.full.with_name("games_preview.json")
        self.game = dict(name="Aventura", sale_price="R$9.99", currency="BRL", country="BR",
                         appid=33, url="https://store.steampowered.com/app/33/Aventura/")

    def snapshot(self, path, *games, stale=False):
        now = datetime.now(timezone.utc).isoformat()
        data = dict(generated_at="2018-01-01T00:00:00Z" if stale else now, blocks=[dict(games=games)])
        if path == self.preview:
            data["coverage"] = {"complete_catalog": False, "status": "preview"}
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_preview_only_when_full_unavailable_and_never_stale(self):
        self.assertEqual(epic_deals.load_steam_index(self.full), {})
        self.snapshot(self.preview, self.game)
        self.assertEqual(epic_deals.load_steam_index(self.full)["aventura"]["price_cents"], 999)
        self.snapshot(self.full, dict(self.game, sale_price="R$ 1.295,53"))
        self.assertEqual(epic_deals.load_steam_index(self.full)["aventura"]["price_cents"], 129553)
        self.snapshot(self.full, self.game, stale=True)
        self.assertEqual(epic_deals.load_steam_index(self.full)["aventura"]["price_cents"], 999)
        self.snapshot(self.preview, self.game, stale=True)
        self.assertEqual(epic_deals.load_steam_index(self.full), {})

    def test_invalid_or_ambiguous_matches_are_not_compared(self):
        for change in [dict(country="US"), dict(appid=99), dict(sale_price="R$ 1.2,50"),
                       dict(url="https://example.org/app/33/"), dict(sale_price="R$ 0,00")]:
            with self.subTest(change=change):
                self.snapshot(self.full, dict(self.game, **change))
                self.assertEqual(epic_deals.load_steam_index(self.full), {})
        other = dict(self.game, appid=44, url="https://store.steampowered.com/app/44/")
        self.snapshot(self.full, self.game, other, self.game)
        self.assertEqual(epic_deals.load_steam_index(self.full), {})

    def test_one_cent_difference_and_equal_price(self):
        self.snapshot(self.preview, self.game)
        target = self.full.with_name("epic.json")
        for cents, cheaper in [(998, True), (999, False), (1000, False)]:
            with patch("epic_deals.fetch_epic_deals", return_value=[offer(price=cents)]), \
                 patch("sys.argv", ["epic_deals.py", "--json", str(target)]), redirect_stdout(StringIO()):
                epic_deals.main()
            item, = json.loads(target.read_text(encoding="utf-8"))["games"]
            self.assertEqual(item["steam_price"], "R$ 9,99")
            self.assertEqual(item["cheaper_than_steam"], cheaper)


if __name__ == "__main__":
    unittest.main()
