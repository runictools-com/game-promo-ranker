from datetime import datetime, timezone
from copy import deepcopy
import unittest
from price_history_view import attach_low


class HistoryViewTests(unittest.TestCase):
    now = datetime(2026, 9, 13, 3, tzinfo=timezone.utc)

    def history(self, local=1000, external=1200):
        return {'games': {'42': dict(low_cents=local, currency='BRL', country='BR',
                    low_at='2026-09-12T02:00:00Z', first_seen='2026-09-11T02:00:00Z',
                    last_checked='2026-09-13T02:00:00Z', last_price_cents=local,
                    observation_dates=['2026-09-11', '2026-09-12'], new_low_at=None)},
                'historical': {'42': dict(low_cents=external, currency='BRL', country='BR', shop_id=61,
                    low_at='2026-01-01T00:00:00Z', checked_at='2026-09-13T01:00:00Z',
                    source='IsThereAnyDeal / Augmented Steam', source_url='https://isthereanydeal.com/game/example/history/')}}

    def test_lower_local_minimum_keeps_local_provenance_without_mutation(self):
        history = self.history()
        original = deepcopy(history)
        low = attach_low({}, '42', history, self.now)['price_low']
        self.assertEqual(low['price_cents'], 1000)
        self.assertFalse(low['historical'])
        self.assertEqual(low['source'], 'GamePromo')
        self.assertIsNone(low['source_url'])
        self.assertIsNone(low['history_checked_at'])
        self.assertEqual(low['low_at'], history['games']['42']['low_at'])
        self.assertTrue(low['at_low'])
        self.assertEqual(history, original)

    def test_external_wins_lower_price_and_tie_with_its_own_provenance(self):
        for cents in (800, 1000, 0):
            with self.subTest(cents=cents):
                history = self.history(external=cents)
                original = deepcopy(history)
                external = history['historical']['42']
                low = attach_low({}, '42', history, self.now)['price_low']
                self.assertEqual(low['price_cents'], cents)
                self.assertTrue(low['historical'])
                self.assertEqual(low['source'], external['source'])
                self.assertEqual(low['source_url'], external['source_url'])
                self.assertEqual(low['history_checked_at'], external['checked_at'])
                self.assertEqual(low['low_at'], external['low_at'])
                self.assertEqual(low['at_low'], cents == 1000)
                self.assertEqual(history, original)

    def test_zero_local_minimum_beats_external(self):
        low = attach_low({}, '42', self.history(local=0), self.now)['price_low']
        self.assertEqual(low['price_cents'], 0)
        self.assertFalse(low['historical'])
        self.assertEqual(low['source'], 'GamePromo')

    def test_incomplete_external_falls_back_to_local_without_mutation(self):
        for field in ('low_at', 'checked_at', 'source', 'source_url'):
            for value in (None, '', []):
                with self.subTest(field=field, value=value):
                    history = self.history(external=800)
                    history['historical']['42'][field] = value
                    original = deepcopy(history)
                    low = attach_low({}, '42', history, self.now)['price_low']
                    self.assertEqual(low['price_cents'], 1000)
                    self.assertFalse(low['historical'])
                    self.assertEqual(history, original)

    def test_invalid_external_timestamp_falls_back(self):
        for value in ('invalid', '2026-09-13T01:00:00', '2026-09-14T01:00:00Z'):
            with self.subTest(value=value):
                history = self.history(external=800)
                history['historical']['42']['checked_at'] = value
                low = attach_low({}, '42', history, self.now)['price_low']
                self.assertFalse(low['historical'])

    def test_invalid_local_region_does_not_override_valid_external(self):
        history = self.history(local=0)
        history['games']['42']['currency'] = 'USD'
        low = attach_low({}, '42', history, self.now)['price_low']
        self.assertEqual(low['price_cents'], 1200)
        self.assertTrue(low['historical'])
        self.assertIsNone(low['last_checked'])
        self.assertFalse(low['at_low'])

    def test_external_only_zero_has_no_synthetic_observations(self):
        history = self.history(external=0)
        history.pop('games')
        original = deepcopy(history)
        low = attach_low({}, '42', history, self.now)['price_low']
        self.assertEqual(low['price_cents'], 0)
        self.assertTrue(low['historical'])
        self.assertEqual(low['observation_days'], 0)
        self.assertIsNone(low['first_seen'])
        self.assertIsNone(low['last_checked'])
        self.assertFalse(low['at_low'])
        self.assertFalse(low['new_low'])
        self.assertEqual(history, original)

    def test_invalid_external_price_or_provenance_falls_back(self):
        for field, value in (('low_cents', True), ('low_cents', -1), ('low_cents', '0'),
                             ('currency', 'USD'), ('country', 'US'), ('shop_id', 1),
                             ('source_url', 'https://example.com/history/')):
            with self.subTest(field=field, value=value):
                history = self.history(external=0)
                history['historical']['42'][field] = value
                low = attach_low({}, '42', history, self.now)['price_low']
                self.assertEqual(low['price_cents'], 1000)
                self.assertFalse(low['historical'])

    def test_malformed_containers_or_no_valid_candidate_are_unavailable(self):
        for history in (None, [], {'games': [], 'historical': []},
                        {'games': {'42': []}, 'historical': {'42': []}},
                        {'historical': {'42': {'low_cents': 0, 'currency': 'BRL', 'country': 'BR', 'shop_id': 61}}}):
            with self.subTest(history=history):
                original = deepcopy(history)
                self.assertIsNone(attach_low({}, '42', history, self.now)['price_low'])
                self.assertEqual(history, original)

    def test_first_record_shows_minimum_without_claiming_new_record(self):
        record=dict(low_cents=1000,currency='BRL',country='BR',first_seen='2026-09-13T02:00:00Z',
                    low_at='2026-09-13T02:00:00Z',last_checked='2026-09-13T02:00:00Z',last_price_cents=1000,
                    observation_dates=['2026-09-12'],new_low_at=None)
        game=attach_low({},'42',{'games':{'42':record}},datetime(2026,9,13,3,tzinfo=timezone.utc))
        self.assertEqual(game['price_low']['price_cents'],1000)
        self.assertFalse(game['price_low']['new_low'])
        self.assertEqual(game['price_low']['observation_days'],1)

    def test_old_minimum_survives_stale_current_price(self):
        record=dict(low_cents=0,currency='BRL',country='BR',first_seen='2026-01-01T00:00:00Z',
                    last_checked='2026-01-01T00:00:00Z',last_price_cents=0,new_low_at='2026-01-01T00:00:00Z')
        game=attach_low({},'42',{'games':{'42':record}},datetime(2026,9,13,3,tzinfo=timezone.utc))
        self.assertEqual(game['price_low']['price_cents'],0)
        self.assertFalse(game['price_low']['at_low'])
        self.assertFalse(game['price_low']['new_low'])

    def test_no_foreign_or_missing_minimum(self):
        self.assertIsNone(attach_low({},'42',{'games':{'42':{'low_cents':100,'currency':'USD','country':'US'}}})['price_low'])
