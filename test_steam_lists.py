"""Fixtures locais. Nenhuma consulta a perfis reais."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import steam_lists as lists


SID = "70000000000000000"
URL = f"https://api.steampowered.com/IWishlistService/GetWishlist/v1/?steamid={SID}"
PAYLOAD = b'{"response":{"items":[{"appid":11},{"appid":"25"},{"appid":"11"}]}}'


class PublicLists(unittest.TestCase):
    @patch("steam_lists._public", return_value=PAYLOAD)
    def test_direct_id_and_urls(self, get):
        for profile in [SID, f"https://steamcommunity.com/profiles/{SID}/",
                        f"store.steampowered.com/wishlist/profiles/{SID}/?cc=br#sort=order"]:
            with self.subTest(profile=profile):
                self.assertEqual(lists.wishlist(profile), ["steam:11", "steam:25"])
                get.assert_called_once_with(URL)
                get.reset_mock()

    @patch("steam_lists._public")
    def test_vanity(self, get):
        xml = f"<profile><steamID64>{SID}</steamID64></profile>".encode()
        get.side_effect = [xml, PAYLOAD]
        self.assertEqual(lists.wishlist("https://steamcommunity.com/id/test_1/"), ["steam:11", "steam:25"])
        self.assertEqual([args[0][0] for args in get.call_args_list],
                         ["https://steamcommunity.com/id/test_1/?xml=1", URL])

    @patch("steam_lists._public")
    def test_invalid_address_never_used(self, get):
        for profile in ["", "https://other.example/id/test", "https://steamcommunity.com/id/..",
                        "https://steamcommunity.com/profiles/123", "ftp://steamcommunity.com/id/test"]:
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                lists.wishlist(profile)
        get.assert_not_called()

    @patch("steam_lists._public")
    def test_empty_and_unavailable_are_different(self, get):
        get.return_value = b'{"response":{"items":[]}}'
        self.assertEqual(lists.wishlist(SID), [])
        for payload in [b'{"response":{}}', b'{"response":{"items":[{}]}}', b"unavailable"]:
            get.return_value = payload
            with self.assertRaises(ValueError):
                lists.wishlist(SID)

    @patch("steam_lists.urlopen", side_effect=TimeoutError())
    def test_timeout(self, get):
        with self.assertRaisesRegex(ValueError, "conexão"):
            lists.wishlist(SID)
        get.assert_called_once()


class LocalLists(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.fav = self.folder / "favs.json"
        self.output = self.folder / "prefs.json"
        self.manifest = self.folder / "appmanifest_123.acf"

    def test_v1_formats(self):
        for values in [[11, "25", "11"], {"ssr_favs": '["11","25"]'}, {"appids": [11, 25]}]:
            self.fav.write_text(json.dumps(values), encoding="utf-8-sig")
            self.assertEqual(lists.favorites(self.fav), ["steam:11", "steam:25"])
        for values in [[True], [0], [1.5], ["123x"], {}]:
            self.fav.write_text(json.dumps(values), encoding="utf-8")
            with self.assertRaises(ValueError):
                lists.favorites(self.fav)

    def test_no_manifests_or_mismatched_id(self):
        with self.assertRaises(ValueError):
            lists.installed(self.folder)
        self.manifest.write_text('"appid" "999"', encoding="utf-8")
        with self.assertRaises(ValueError):
            lists.installed(self.folder)

    @patch("steam_lists._public", return_value=PAYLOAD)
    def test_merge_and_never_overwrite(self, get):
        self.manifest.write_text('"AppState"\n{\n\t"appid"\t\t"123"\n}', encoding="utf-8")
        self.fav.write_text('{"appids":[11,33]}', encoding="utf-8")
        args = ["--wishlist", SID, "--favorites", str(self.fav), "--steamapps", str(self.folder),
                "--steamapps", str(self.folder), "-o", str(self.output)]
        with redirect_stdout(StringIO()):
            lists.main(args)
        before = self.output.read_bytes()
        self.assertEqual(json.loads(before), dict(saved=["steam:11", "steam:33", "steam:25"],
                         owned=["steam:123"], targets={}, hidden=[], budget=10000, gamepass=False))
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            lists.main(args)
        self.assertEqual(before, self.output.read_bytes())
        get.assert_called_once_with(URL)

    @patch("steam_lists._public", return_value=b'{"response":{}}')
    def test_private_profile_never_creates_output(self, _get):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            lists.main(["--wishlist", SID, "-o", str(self.output)])
        self.assertFalse(self.output.exists())

    def test_profile_too_large_never_truncates(self):
        self.fav.write_text(json.dumps(list(range(1, 10_002))), encoding="utf-8")
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            lists.main(["--favorites", str(self.fav), "-o", str(self.output)])
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
