"""Integration at the public-feed boundary, with all HTTP calls replaced."""
import json
import io
import unittest
from datetime import datetime
from unittest.mock import patch
from urllib.error import HTTPError

import sources as s


NOW = datetime.fromisoformat("2026-12-27T14:00:00Z")


def steam(app, date="26 Dec, 2026", currency="R$", route="app"):
    return f"""<a class="search_result_row ds_collapse_flag"
        data-ds-appid="{app}" data-ds-tagids="[19,122]" data-ds-itemkey="App_{app}"
        href="https://store.steampowered.com/{route}/{app}/Foo/?snr=abc">
        <div class="search_capsule"><img src="https://shared.akamai.steamstatic.com/foo.jpg"></div>
        <span class="title">A &amp; B {app}</span>
        <div class="search_released">{date}</div>
        <span class="search_review_summary positive"
          data-tooltip-html="Very Positive&lt;br&gt;93% of 1,000 user reviews for this game are positive."></span>
        <div class="discount_original_price">{currency} 1.299,99</div>
        <div class="discount_final_price">{currency} 99,90</div></a>"""


def epic(price=750, original=2500, currency="BRL", key="ABC"):
    return {"title": "Game Gold Edition", "id": key,
            "offerMappings": [{"pageSlug": "game-gold"}],
            "catalogNs": {"mappings": [{"pageSlug": "game-base"}]},
            "price": {"totalPrice": {"discountPrice": price, "originalPrice": original,
                                     "currencyCode": currency}}}


def promotion(start, end, percent=0, upcoming=False):
    key = "upcomingPromotionalOffers" if upcoming else "promotionalOffers"
    offer = {"startDate": start, "endDate": end, "discountSetting": {
        "discountType": "PERCENTAGE", "discountPercentage": percent}}
    return {key: [{"promotionalOffers": [offer]}]}


def epic_page(*offers):
    return {"data": {"Catalog": {"searchStore": {
        "elements": list(offers), "paging": {"total": len(offers)}}}}}


def flight(obj, story=""):
    data = f"3:T{len(story.encode()):x},{story}1:{json.dumps(obj)}\n"
    return "".join("<script>self.__next_f.push(" + json.dumps([1, x]) + ")</script>"
                   for x in (data[:17], data[17:]))


class SteamLimits(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(s, "_steam_ready", 0))
        self.enterContext(patch.object(s.time, "monotonic", return_value=100))
        self.sleep = self.enterContext(patch.object(s.time, "sleep"))
        self.open = self.enterContext(patch.object(s, "urlopen"))
        self.url = s.STEAM + "/search/results/"

    def response(self):
        response = io.BytesIO(b"{}")
        response.status, response.url = 200, self.url
        return response

    def test_global_interval_for_search_and_tracked(self):
        self.open.side_effect = [self.response(), self.response()]
        s._get(self.url)
        s._get(s.STEAM + "/api/appdetails", dict(appids=123))
        self.sleep.assert_called_once_with(3.5)

    def test_once_only_retry_after_and_no_aggressive_retry(self):
        for value, delay in [("15", 15), (None, 90)]:
            with self.subTest(value=value), patch.object(s, "_steam_ready", 0):
                headers = {"Retry-After": value} if value else {}
                error = HTTPError(self.url, 429, "limit", headers, None)
                self.open.side_effect = [error, self.response()]
                self.sleep.reset_mock()
                self.assertEqual(s._get(self.url), {})
                self.sleep.assert_called_once_with(delay)
        self.open.side_effect = HTTPError(self.url, 429, "limit", {"Retry-After": "120"}, None)
        self.sleep.reset_mock()
        with self.assertRaises(HTTPError):
            s._get(self.url)
        self.sleep.assert_not_called()
        with self.assertRaisesRegex(ValueError, "pausa"):
            s._get(self.url)

    def test_steam_retry_after_http_date(self):
        with patch.object(s, "_now", return_value=NOW):
            self.assertEqual(s._steam_delay("Sun, 27 Dec 2026 14:00:20 GMT"), 20)


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.get = self.enterContext(patch.object(s, "_get"))
        self.enterContext(patch.object(s, "_now", return_value=NOW))
        self.enterContext(patch.object(s.time, "sleep"))
        self.feeds = s.collectors(pages=1, appids=[32, "32"])

    def test_catalog_contract(self):
        self.assertNotIn("steam_tracked", s.collectors())
        self.assertTrue(all(callable(fn) for fn in self.feeds.values()))
        with self.assertRaises(ValueError):
            s.collectors(-1)
        with self.assertRaises(ValueError):
            s.collectors(appids=[0])["steam_tracked"]()
        self.get.assert_not_called()

    def test_steam_regional_sale_and_review_estimate(self):
        html = steam(1) + steam(2, currency="$") + steam(3, route="bundle") + steam(1)
        self.get.return_value = {"results_html": html, "total_count": 4}
        item, = self.feeds["steam"]()
        self.assertEqual((item["id"], item["title"], item["kind"]), ("steam:1", "A & B 1", "sale"))
        self.assertEqual((item["price"], item["regular"]), (9990, 129999))
        self.assertEqual((item["positive"], item["reviews"]), (930, 1000))
        self.assertEqual(item["tags"], ["Ação", "RPG"])
        self.assertEqual(self.get.call_args.args[1]["cc"], "br")
        self.assertEqual(self.get.call_args.args[1]["count"], 100)

    def test_steam_full_walk_and_partial_rejection(self):
        first = dict(items_html="".join(steam(i) for i in range(1, 101)), total_count=101)
        second = dict(items_html=steam(101), total_count=101)
        fetch = s.collectors(pages=0)["steam"]
        self.get.side_effect = [first, second]
        self.assertEqual(len(fetch()), 101)
        self.assertEqual([call.args[1]["start"] for call in self.get.call_args_list], [0, 100])
        self.get.side_effect = [first, first]
        with self.assertRaisesRegex(ValueError, "repetiu"):
            fetch()
        self.get.side_effect = [second]
        with self.assertRaisesRegex(ValueError, "interrompeu"):
            fetch()

    def test_steam_live_review_article_and_content_descriptor(self):
        html = steam(1).replace("of 1,000", "of the 24,949")
        html += steam(2).replace('data-ds-appid', 'data-ds-descids="[1,3]" data-ds-appid')
        self.get.return_value = dict(results_html=html, total_count=2, success=1, start=0)
        item, = self.feeds["steam"]()
        self.assertEqual((item["reviews"], item["positive"]), (24949, 23203))
        self.get.return_value["start"] = 100
        with self.assertRaises(ValueError):
            self.feeds["steam"]()
        self.get.return_value.update(start=0, total_count=120001)
        with self.assertRaisesRegex(ValueError, "1200"):
            s.collectors(0)["steam"]()

    def test_steam_partial_or_empty_html_raises(self):
        self.get.return_value = {"results_html": "<html>wait</html>", "total_count": 50}
        with self.assertRaises(ValueError):
            self.feeds["steam"]()

    def test_launch_local_day_no_imaginary_quarter_date(self):
        self.get.side_effect = [
            dict(results_html=steam(3, "Jan 1, 2027") + steam(4, "Q1 2027"), total_count=2),
            dict(results_html=steam(5) + steam(8, "Jan 2, 2027"), total_count=2)]
        rows = self.feeds["steam_releases"]()
        self.assertEqual([(x["id"], x["starts_at"]) for x in rows],
                         [("steam:3", "2027-01-01T03:00:00Z"), ("steam:5", "2026-12-26T03:00:00Z")])

    def test_tracked_price_and_lost_access(self):
        price = dict(initial=12999, final=12999, currency="BRL")
        game = dict(name="A", steam_appid=32, type="game", price_overview=price)
        self.get.return_value = {"32": {"success": True, "data": game}}
        fetch = self.feeds["steam_tracked"]
        item, = fetch()
        self.assertEqual(item["kind"], "regular")
        self.get.assert_called_once()
        price["final"] = 1500
        self.assertEqual(fetch()[0]["kind"], "sale")
        price["final"] = 0
        unavailable, = fetch()
        self.assertEqual((unavailable["kind"], unavailable["price"]), ("regular", None))
        price["currency"] = "USD"
        with self.assertRaises(ValueError):
            fetch()
        self.get.return_value = {"32": {}}
        with self.assertRaises(ValueError):
            fetch()

    def test_unavailable_tracked_id_does_not_discard_valid_prices(self):
        price = dict(initial=5000, final=1000, currency="BRL")
        game = dict(name="Jogo", steam_appid=4, type="game", price_overview=price)
        self.get.side_effect = [{"32": {"success": False}}, {"4": {"success": True, "data": game}}]
        missing, found = s.collectors(appids=[32, 4])["steam_tracked"]()
        self.assertEqual((missing["id"], missing["kind"], missing["price"]), ("steam:32", "regular", None))
        self.assertEqual((found["kind"], found["price"]), ("sale", 1000))

    def test_epic_offer_mapping_over_catalog_and_brl(self):
        self.get.return_value = epic_page(epic(), epic(currency="USD", key="DEF"), epic(0, key="GH"))
        item, = self.feeds["epic"]()
        self.assertEqual(item["url"], "https://store.epicgames.com/pt-BR/p/game-gold")
        self.assertEqual((item["price"], item["regular"]), (750, 2500))
        self.assertEqual(self.get.call_args.kwargs["body"]["variables"]["country"], "BR")
        self.get.return_value = {"errors": [{"message": "bad query"}]}
        with self.assertRaises(ValueError):
            self.feeds["epic"]()

    def test_epic_timed_giveaways_exclude_permanent_and_expired(self):
        old, now, later = "2026-12-01T00:00:00Z", NOW.isoformat(), "2026-12-28T00:00:00Z"
        current = promotion(now, later)
        self.get.return_value = epic_page(
            dict(epic(0), promotions=current),
            dict(epic(0, 0, key="permanent"), promotions=current),
            dict(epic(0, key="expired"), promotions=promotion(old, now)),
            dict(epic(100, key="paid"), promotions=current),
            dict(epic(0, key="wrong-rule"), promotions=promotion(old, later, 20)),
            dict(epic(key="next"), promotions=promotion(later, "2026-12-30T00:00:00Z", upcoming=True)))
        rows = self.feeds["epic_free"]()
        self.assertEqual([(x["kind"], x["price"]) for x in rows], [("free", 0), ("upcoming", None)])
        self.assertEqual(rows[0]["ends_at"], later)
        self.assertEqual(rows[1]["starts_at"], later)

    def test_epic_holiday_vault_requires_active_timed_promotion(self):
        current = promotion("2026-12-26T16:00:00Z", "2026-12-27T16:00:00Z")
        future = promotion("2026-12-27T16:00:00Z", "2026-12-28T16:00:00Z", upcoming=True)
        special = dict(epic(0, 0), promotions=current, status="ACTIVE", offerMappings=[],
                       catalogNs={"mappings": []}, categories=[{"path": "freegames/vaulted"}],
                       productSlug="unbeatable-e0ea49", title="UNBEATABLE")
        self.get.return_value = epic_page(
            special, dict(special, id="next", productSlug="[]", promotions=future),
            dict(special, id="inactive", status="INACTIVE"),
            dict(special, id="untimed", promotions={}),
            dict(special, id="ordinary", categories=[{"path": "freegames"}]),
            dict(special, id="hidden", productSlug="[]"))
        free, teaser = self.feeds["epic_free"]()
        self.assertEqual((free["kind"], free["price"], free["regular"]), ("free", 0, None))
        self.assertTrue(free["url"].endswith("/p/unbeatable-e0ea49"))
        self.assertEqual((teaser["kind"], teaser["price"]), ("upcoming", None))
        self.assertEqual(teaser["url"], "https://store.epicgames.com/pt-BR/free-games")
        self.assertEqual(free["ends_at"], teaser["starts_at"])

    def test_gamepass_never_confuses_subscription_and_price(self):
        pid = "9ABCD1234567"
        ids = [{"title": "PC"}, {"id": pid}]
        product = {"ProductId": pid, "LocalizedProperties": [{
            "ProductTitle": "Alpha", "Images": [{"ImagePurpose": "BoxArt", "Uri": "//store-images.s-microsoft.com/x"}]}]}
        self.get.side_effect = [ids, {"Products": [product]}, ids, {"Products": []}]
        item, = self.feeds["gamepass"]()
        self.assertEqual((item["kind"], item["price"], item["platform"]), ("subscription", None, "PC"))
        self.assertTrue(item["image"].startswith("https://"))
        self.assertEqual(self.get.call_args.args[1]["market"], "BR")
        with self.assertRaises(ValueError):
            self.feeds["gamepass"]()

    def test_gog_reject_unqualified_currency_and_unknown_store(self):
        game = dict(id=88, title="Alpha", storeLink="https://www.gog.com/en/game/alpha",
                    price={"base": "R$49.99", "final": "R$ 25,00"})
        self.get.return_value = dict(products=[game, dict(game, id=89, storeLink="https://example.org/game/fake")])
        item, = self.feeds["gog"]()
        self.assertEqual((item["id"], item["price"]), ("gog:88", 2500))
        game["price"]["final"] = "$2.99"
        with self.assertRaises(ValueError):
            self.feeds["gog"]()

    def test_catarse_island_joins_fields_for_same_project_only(self):
        def island(*objects):
            table = []
            for obj in objects:
                refs = {}
                for field, value in obj.items():
                    refs[field] = len(table)
                    table.append(value)
                table.append(refs)
            return '<script type="application/x-island" data-island-next="i3">' + json.dumps(table) + '</script>'

        project = dict(slug="nova", title="Vitória", status="Launch", categoryId=2,
                       summary="Um jogo de tabuleiro", goalAmount=35000, fundsCollected=39500,
                       startDate="2026-12-01T12:00:00Z", endDate="2026-12-28T12:00:00Z",
                       thumbnail="/_ugc/ugc/project/image.png")
        support = dict(slug="nova", goalAmount=35000, contributorsCount=105)
        unrelated = dict(support, slug="outro", contributorsCount=9999)
        listing = island(project)
        self.get.side_effect = [listing, island(project) + island(support, unrelated),
                                listing, island(project) + island(unrelated)]
        row, = self.feeds["catarse"]()
        self.assertIn("105 apoiadores", row["tags"])
        self.assertEqual(row["image"], "https://www.catarse.com.br/_ugc/ugc/project/image.png")
        self.assertEqual(self.feeds["catarse"](), [])

    def test_catarse_specific_story_and_funding(self):
        project = dict(slug="teste", title="Ação", categoryId=2, goalAmount=125000, fundsCollected=130000,
                       contributorsCount=100, status="Launch", startDate="2026-12-02T00:00:00Z",
                       endDate="2027-01-02T00:00:00Z", story="$3")
        catalog = flight([project, project])
        story = "<p>É um jogo de tabuleiro</p>"
        self.get.side_effect = [catalog, flight(project, story), catalog,
                                flight(dict(project, contributorsCount=99), story),
                                catalog, flight(project, "Aventura"), "<html>Erro</html>"]
        item, = self.feeds["catarse"]()
        self.assertEqual((item["id"], item["price"], item["platform"]), ("catarse:teste", None, "Tabuleiro"))
        self.assertEqual(self.feeds["catarse"](), [])
        self.assertEqual(self.feeds["catarse"](), [])
        with self.assertRaises(ValueError):
            self.feeds["catarse"]()


if __name__ == "__main__":
    unittest.main()
