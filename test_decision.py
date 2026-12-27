"""Run with python -m unittest test_decision."""

import json
import random
import unittest
from datetime import datetime, timedelta, timezone
from itertools import product

from decision import evaluate, plan


NOW = datetime(2026, 12, 27, 13, tzinfo=timezone.utc)
OFFER = dict(id="steam:42", group="jogo", title="Jogo", store="Steam", kind="sale",
             regular=10_000, price=2_000, positive=940, reviews=1000)


def observation(days, price):
    return {"at": (NOW - timedelta(days=days)).isoformat(), "price": price}


def evaluate_case(history=(), *, target=None, alternative=None, subscribed=False, **changes):
    result = evaluate(OFFER | changes, history, target=target, now=NOW,
                      alternative=alternative, subscribed=subscribed)
    json.dumps(result, allow_nan=False)
    return result


class DecisionTests(unittest.TestCase):
    def test_sparse_or_invalid_history_never_claims_record(self):
        result = evaluate_case([
            observation(0, 2000), observation(.2, 1900), observation(-1, 1),
            observation(366, 1), observation(3, 0), observation(5, True),
            {"at": "invalid", "price": 10}, {"at": "2026-12-10", "price": 10},
        ])
        self.assertEqual(result["observations"], 1)
        self.assertIsNone(result["low"])
        self.assertIsNone(result["median"])
        self.assertFalse(result["near_low"])
        self.assertEqual((result["discount"], result["savings"]), (80, 8000))

    def test_price_baseline_independent_of_refresh_order(self):
        rows = [observation(days, price) for days, price in
                [(0, 2000), (2, 3000), (2, 3500), (6, 3001), (120, 2400)]]
        result = evaluate_case(rows, positive=None, reviews=None, regular=None)
        self.assertEqual(result, evaluate_case(reversed(rows), positive=None, reviews=None, regular=None))
        self.assertEqual(result["observations"], 4)
        self.assertEqual(result["days"], 120)
        self.assertEqual(result["previous_low"], 2400)
        self.assertEqual(result["median"], 3001)
        self.assertEqual(result["low"], 2000)
        self.assertEqual(result["verdict"], "buy")
        self.assertIsNone(result["discount"])

    def test_persistent_sale_is_one_drop(self):
        series = [observation(i, price) for i, price in enumerate([2000, 2000, 2000, 4000])]
        self.assertEqual(evaluate_case(series)["drops"], 1)
        repeated = series + [observation(4, 2000), observation(5, 4800)]
        self.assertEqual(evaluate_case(repeated)["drops"], 2)
        self.assertLess(evaluate_case(repeated)["score"], evaluate_case(series)["score"])

    def test_import_is_not_a_local_observation(self):
        result = evaluate_case([observation(0, 2000)], external_low=1400)
        self.assertIsNone(result["low"])
        self.assertFalse(result["near_low"])
        self.assertEqual(result["verdict"], "wait")
        self.assertEqual(result["external_low"], 1400)
        self.assertIn("Steam Brasil", " ".join(result["reasons"]))

    def test_high_confidence_requires_recent_coverage(self):
        series = [observation(day, 2000) for day in range(12)]
        self.assertEqual(evaluate_case(series + [observation(120, 4000)])["confidence"], "Média")
        self.assertEqual(evaluate_case(series + [observation(32, 4000)])["confidence"], "Alta")

    def test_wilson_and_scale(self):
        broad = evaluate_case()
        perfect = evaluate_case(reviews=1, positive=1)
        self.assertAlmostEqual(broad["wilson"], 92.4, delta=.1)
        self.assertAlmostEqual(perfect["wilson"], 20.7, delta=.1)
        self.assertGreater(broad["score"], perfect["score"])
        self.assertEqual(broad["verdict"], "buy")
        self.assertEqual(perfect["verdict"], "watch")
        self.assertEqual(evaluate_case(positive=250)["verdict"], "wait")
        self.assertIsNone(evaluate_case(positive=1001)["wilson"])
        self.assertEqual(evaluate_case(positive=0)["wilson"], 0)

    def test_deadline_is_not_a_purchase_reason(self):
        short = (NOW + timedelta(seconds=1)).isoformat()
        self.assertEqual(evaluate_case(ends_at=short)["score"], evaluate_case()["score"])
        self.assertEqual(evaluate_case(ends_at=NOW.isoformat())["verdict"], "expired")
        self.assertEqual(evaluate_case(starts_at=short)["verdict"], "watch")
        self.assertEqual(evaluate_case(ends_at="bad")["verdict"], "unknown")

    def test_entitlements_and_non_purchases(self):
        for expected, kwargs in [
            ("claim", dict(price=0, kind="free", subscribed=True)),
            ("unknown", dict(price=0, kind="sale")),
            ("unknown", dict(price=None, kind="free")),
            ("unknown", dict(price=0, kind="free", stale=True)),
            ("unknown", dict(price=-1)), ("unknown", dict(price=False)),
            ("included", dict(subscribed=True)), ("wait", dict(owned=True)),
            ("watch", dict(kind="campaign")), ("watch", dict(kind="subscription")),
            ("watch", dict(kind="upcoming")),
        ]:
            with self.subTest(kwargs=kwargs):
                result = evaluate_case(**kwargs)
                self.assertEqual(result["verdict"], expected)
                self.assertFalse(result["eligible"])

    def test_personal_target_including_zero(self):
        self.assertEqual(evaluate_case(target=0)["verdict"], "wait")
        self.assertEqual(evaluate_case(target=1999)["verdict"], "wait")
        self.assertEqual(evaluate_case(target=2000, regular=None)["verdict"], "buy")
        self.assertEqual(evaluate_case(target=2000, positive=15)["verdict"], "wait")

    def test_only_available_alternatives_matter(self):
        other = OFFER | {"id": "other", "price": 1599, "store": "Epic"}
        result = evaluate_case(alternative=other, target=2000)
        self.assertEqual((result["verdict"], result["cheaper_by"]), ("wait", 401))
        self.assertEqual(evaluate_case(alternative=other | dict(kind="free", price=0))["cheaper_by"], 2000)
        for changes in [dict(stale=True), dict(group="DLC"), dict(price=2000),
                        dict(kind="subscription"), dict(ends_at=NOW.isoformat())]:
            self.assertIsNone(evaluate_case(alternative=other | changes)["cheaper_by"])


def candidate(sku, price, score, **changes):
    return dict(id=sku, group=sku, price=price, score=score, savings=100,
                kind="sale", verdict="buy") | changes


class PlanTests(unittest.TestCase):
    def test_groups_and_global_optimization(self):
        choices = [candidate("A", 601, 90), candidate("B", 500, 65),
                   candidate("C", 500, 66), candidate("D", 508, 68, group="C")]
        result = plan(choices, 1000)
        self.assertEqual(result["ids"], ["B", "C"])
        self.assertEqual((result["total"], result["savings"], result["remaining"]), (1000, 200, 0))
        self.assertEqual(plan(choices, 2000)["ids"], ["A", "B", "D"])
        self.assertEqual(plan(choices, 0)["ids"], [])

    def test_exclusions_and_tie_breaking(self):
        choices = [candidate(str(i), 50, 85, **flag) for i, flag in enumerate([
            dict(owned=True), dict(hidden=True), dict(stale=True), dict(subscribed=True),
            dict(saved=False), dict(eligible=False), dict(excluded=True), dict(verdict="wait"),
        ])]
        choices += [candidate("expensive", 200, 80), candidate("cheap", 199, 80)]
        self.assertEqual(plan(choices, 200)["ids"], ["cheap"])
        self.assertEqual(plan(choices, -1)["total"], 0)

    def test_large_lists_disclose_approximation_and_obey_budget(self):
        # Pesos iguais às notas formam uma fronteira muito densa.
        choices = [candidate(str(i), 1 << i, 1 << i) for i in range(7)]
        choices.extend(candidate(f"extra{i}", 100, 100) for i in range(50))
        result = plan(choices, 5000)
        self.assertFalse(result["exact"])
        self.assertLessEqual(result["total"], 5000)
        self.assertEqual(result["score"], result["total"])
        self.assertEqual(len(set(result["ids"])), result["count"])
        self.assertTrue(plan(choices, 6000)["exact"])

    def test_exact_matches_exhaustive_enumeration(self):
        rng = random.Random(2401)
        for _ in range(30):
            groups = [[candidate(f"{g}.{s}", rng.randint(1, 150), rng.randint(1, 100), group=str(g))
                       for s in range(2)] for g in range(5)]
            budget = rng.randint(20, 480)
            result = plan([row for group in groups for row in group], budget)
            options = product(*[[None, *group] for group in groups])
            expected = max((sum(r["score"] for r in p if r), -cost)
                           for p in options if (cost := sum(r["price"] for r in p if r)) <= budget)
            self.assertTrue(result["exact"])
            self.assertEqual((result["score"], -result["total"]), expected)


if __name__ == "__main__":
    unittest.main()
