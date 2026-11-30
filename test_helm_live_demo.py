"""test_helm_live_demo.py -- Automated checks for the live self-teaching & role-scored memory chat demo."""
from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from scripts.helm_live_self_teach_demo import run_live_demo  # noqa: E402


class TestLiveDemo(unittest.TestCase):
    def test_live_demo_end_to_end(self):
        rep = run_live_demo(None)
        self.assertEqual(len(rep["turns"]), 8)
        self.assertGreater(rep["final_bias_version"], 1)
        self.assertFalse(rep["poison_test"]["admitted"])
        self.assertEqual(rep["poison_test"]["importance_score"], 0.0)
        self.assertTrue(rep["poison_test"]["bias_version_unchanged"])
        ms = rep["memory_role_scored"]
        self.assertLessEqual(ms["used_bytes"], 1400)
        self.assertEqual(ms["critical_outcomes_kept"], 6)
        self.assertEqual(ms["opposite_pairs_intact"], 3)
        self.assertTrue(ms["cold_restart_digest_match"])
        live_pass = 0
        for t in rep["turns"]:
            m = t["mouth_40e"]
            self.assertIsNotNone(m, t)
            self.assertTrue(bool(m["text"].strip()), t)
            self.assertTrue(m["guard_ok"] or m["fallback_used"], t)
            if m["guard_ok"] and not m["fallback_used"]:
                live_pass += 1
        self.assertGreaterEqual(live_pass, 6)
        yield_turns = [t for t in rep["turns"] if "How much " in t["user"]]
        self.assertEqual(len(yield_turns), 2)
        for yt in yield_turns:
            self.assertEqual(yt["status"], "SUCCESS_EVALUATED", yt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
