"""Falhas de transporte e respostas incompletas não devem aparecer como descontos."""
import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import sources


class Response(io.BytesIO):
    status = 200
    url = "https://store.steampowered.com/test"


class Transport(unittest.TestCase):
    def setUp(self):
        self.request = self.enterContext(patch.object(sources, "urlopen"))
        self.wait = self.enterContext(patch.object(sources.time, "sleep"))

    def test_requests_use_bounded_retry_and_parameters(self):
        error = HTTPError(Response.url, 429, "limit", {"Retry-After":"3"}, None)
        self.request.side_effect = [error, Response(b'{"choices": []}')]
        self.assertEqual({"choices":[]}, sources._get(Response.url, {"q":"a b"}, body={"test":1}))
        req = self.request.call_args.args[0]
        self.assertIn("q=a+b", req.full_url)
        self.assertEqual({"test":1}, json.loads(req.data))
        self.assertEqual(2, self.request.call_count)
        self.wait.assert_called_once_with(3)

    def test_server_delay_is_respected_by_stopping_the_batch(self):
        for code, wait in [(429, "45"), (500, "2"), (503, "tomorrow")]:
            self.request.side_effect = HTTPError(Response.url, code, "remote", {"Retry-After":wait}, None)
            with self.assertRaises(HTTPError):
                sources._get(Response.url)
        self.wait.assert_not_called()

    def test_html_and_invalid_responses(self):
        self.request.return_value = Response("R$ 1,75".encode())
        self.assertEqual("R$ 1,75", sources._get(Response.url, html=True))
        for key, value in (("status", 204), ("url", "http://store.steampowered.com/test")):
            reply = Response(b"{}")
            setattr(reply, key, value)
            self.request.return_value = reply
            with self.assertRaises(ValueError):
                sources._get(Response.url)
        self.request.return_value = Response(b"x"*16_777_217)
        with self.assertRaises(ValueError):
            sources._get(Response.url)

    def test_failed_source_does_not_substitute_empty_catalog(self):
        for key, payload in [
            ("gamepass", {}), ("gamepass", [{"id":"bad"}]),
            ("gog", {"products":[], "productCount":50}),
            ("epic_free", {"data":{"Catalog":{"searchStore":{"elements":[]}}}}),
            ("epic_free", {"data":{"Catalog":{"searchStore":{"elements":[{"promotions":{}}]}}}}),
            ("epic", {"data":{"Catalog":{"searchStore":{"elements":{},"paging":{"total":0}}}}}),
            ("epic", {"data":{"Catalog":{"searchStore":{"elements":[],"paging":{"total":2}}}}}),
            ("epic", {"data":{"Catalog":{"searchStore":{"elements":[],"paging":{"total":0}}}}})
        ]:
            with self.subTest(key=key):
                self.request.return_value = Response(json.dumps(payload).encode())
                with self.assertRaises(ValueError):
                    sources.collectors()[key]()

    def test_invalid_event_window_is_not_a_giveaway(self):
        event = {"startDate":"2026-10-10T00:00:00Z", "endDate":"2026-10-09T00:00:00Z",
                 "discountSetting":{"discountPercentage":0}}
        with self.assertRaises(ValueError):
            sources._epic_window({"promotionalOffers":[{"promotionalOffers":[event]}]}, 0, sources._now())
        with self.assertRaises(ValueError):
            sources._timestamp("2026-01-01")
        for raw in ("1:T8,abc", "invalid"):
            with self.assertRaises(ValueError):
                sources._flight("<script>self.__next_f.push("+json.dumps([1,raw])+")</script>")
