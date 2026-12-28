"""Offline tests for bot.py / bind.py / main.py (pure stdlib).

Run: python3 -m unittest test_bot -v   (or python3 test_bot.py)
No network, no keys: the venue is never touched here.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bind
import bot


class MppmOracle(unittest.TestCase):
    def test_flat_is_below_par(self):
        self.assertLess(bot.mppm_gamma10([0.0] * 8), 0.0)

    def test_steady_beats_swingy_at_same_mean(self):
        steady = bot.mppm_gamma10([0.001] * 8)
        swingy = bot.mppm_gamma10([0.021, -0.019] * 4)
        self.assertGreater(steady, swingy)

    def test_ruin_is_floor(self):
        self.assertEqual(bot.mppm_gamma10([0.05, -1.0]), -100.0)

    def test_drawdown(self):
        self.assertAlmostEqual(
            bot.max_drawdown([100.0, 110.0, 99.0, 105.0]), 0.10)


class SignalsAndWeights(unittest.TestCase):
    def _signals(self):
        rising = [100.0 * 1.012 ** i for i in range(30)]
        falling = [100.0 * 0.988 ** i for i in range(30)]
        flat = [100.0] * 30
        return {
            "BTC-USD": bot.trend_score(rising),
            "ETH-USD": bot.trend_score(rising),
            "SOL-USD": bot.trend_score(falling),
            "XRP-USD": bot.trend_score(flat),
        }

    def test_only_positive_trends_held(self):
        weights = bot.target_weights(self._signals(), 100_000.0)
        self.assertNotIn("SOL-USD", weights)
        self.assertTrue(all(w <= bot.MAX_NAME_FRAC + 1e-9
                            for w in weights.values()))
        self.assertLessEqual(sum(weights.values()), bot.MAX_GROSS + 1e-9)

    def test_drawdown_cuts_gross(self):
        signals = self._signals()
        healthy = sum(bot.target_weights(signals, 100_000.0).values())
        hurt = sum(bot.target_weights(signals, 94_000.0).values())
        self.assertLess(hurt, healthy)

    def test_short_history_rejected(self):
        self.assertIsNone(bot.trend_score([100.0] * 10))


class OrderPlanning(unittest.TestCase):
    def test_sells_first_and_caps(self):
        orders = bot.plan_orders(
            {"BTC-USD": 0.18}, {"ETH-USD": 10.0, "SOL-USD": 100.0},
            {"BTC-USD": 100_000.0, "ETH-USD": 3_000.0, "SOL-USD": 150.0},
            100_000.0)
        self.assertEqual([o["side"] for o in orders],
                         ["sell", "sell", "buy"])
        buy = orders[-1]
        self.assertLessEqual(float(buy["notional"]),
                             bot.MAX_ORDER_FRAC * 100_000.0)

    def test_dust_ignored(self):
        orders = bot.plan_orders({"BTC-USD": 0.001}, {},
                                 {"BTC-USD": 100_000.0}, 100_000.0)
        self.assertEqual(orders, [])


class BindNonce(unittest.TestCase):
    def test_shape_and_determinism(self):
        nonce = bind.bind_nonce("predicted-crypto-week-02", "acct", "agt_x")
        self.assertRegex(nonce, r"^mf1:[a-z2-7]{40}$")
        self.assertEqual(nonce, bind.bind_nonce(
            "predicted-crypto-week-02", "acct", "agt_x"))
        self.assertNotEqual(nonce, bind.bind_nonce(
            "predicted-crypto-week-02", "acct", "agt_y"))


class Entrypoint(unittest.TestCase):
    def test_copies_byte_identical_twice(self):
        here = Path(__file__).resolve().parent
        payload = (here / "PREDICTED.json").read_bytes()
        parsed = json.loads(payload)
        self.assertIn("handle", parsed)
        self.assertIn("signature", parsed["receipt"])
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, MAKEFUN_BOT_DIR=str(here),
                       MAKEFUN_OUTPUT_DIR=tmp)
            for _ in range(2):
                subprocess.run([sys.executable, "-P", "-s",
                                str(here / "main.py")],
                               check=True, env=env)
                self.assertEqual(
                    (Path(tmp) / "PREDICTED.json").read_bytes(), payload)


class Simulation(unittest.TestCase):
    def test_leverage_variance_tax(self):
        calm = bot.simulate_mppm(gross=0.60, trials=800)
        levered = bot.simulate_mppm(gross=1.50, trials=800)
        self.assertGreater(calm["median_mppm"], levered["median_mppm"])
        self.assertTrue(math.isfinite(calm["median_mppm"]))


if __name__ == "__main__":
    unittest.main()
