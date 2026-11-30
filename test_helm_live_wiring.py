"""test_helm_live_wiring.py -- Integration tests for HELM_SELF_TEACH and HELM_MEMORY_ROLE_SCORED wiring."""
from __future__ import annotations

from decimal import Decimal
from fractions import Fraction
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import helm_end_to_end_loop as E  # noqa: E402
import helm_memory_compact as hmc  # noqa: E402
from helm_memory import HELMConversationalMemory  # noqa: E402
from helm_self_teach import TeachingSignal  # noqa: E402


class TestSelfTeachLiveWiring(unittest.TestCase):
    def test_default_off_parity(self):
        old = os.environ.pop("HELM_SELF_TEACH", None)
        try:
            loop_default = E.HELMEndToEndLoop()
            loop_off = E.HELMEndToEndLoop(self_teach=False)
            self.assertFalse(loop_default.self_teach_on)
            self.assertIsNone(loop_default.self_teacher)
            self.assertFalse(loop_off.self_teach_on)
            r1 = loop_default.process_turn("There is 4 of flour and 2 of water.", tick=1)
            r2 = loop_off.process_turn("There is 4 of flour and 2 of water.", tick=1)
            self.assertEqual(r1["receipt_hash"], r2["receipt_hash"])
            self.assertNotIn("self_teach_receipt", r1)
            with self.assertRaises(RuntimeError):
                loop_default.self_teach_direct({})
        finally:
            if old is not None:
                os.environ["HELM_SELF_TEACH"] = old

    def test_on_witness_and_direct_and_absent_clamp(self):
        loop = E.HELMEndToEndLoop(self_teach=True)
        self.assertTrue(loop.self_teach_on)
        self.assertIsNotNone(loop.self_teacher)
        r1 = loop.process_turn("We made 2 bread from 4 cups flour and 2 cups water and ran out of flour.", tick=1)
        self.assertEqual(r1["loop_status"], "WITNESS_ADMITTED", r1)
        self.assertIn("self_teach_receipt", r1)
        st1 = r1["self_teach_receipt"]
        self.assertTrue(st1["admitted"])
        self.assertTrue(st1["committed"])
        self.assertGreater(loop.bias_version, 1)

        bver_before = loop.bias_version
        st_abs = loop.self_teach_direct(
            TeachingSignal(
                event_id="live-absent-1",
                op="COMPILE_NEW_SLOT",
                taxonomy="LIVE_LOOP",
                concept_key="missing_cover",
                cas_address="cas://helm/live/absent",
                asom_label="NOT_EMITTED",
                drive_pulls=(Fraction(1, 1),),
                drive_weights=(Fraction(1, 1),),
                rpm_cause="NONE",
                noise_entropy=Decimal("0.05"),
                prerequisites=("cover_verified", "ingredient"),
                present_prerequisites=(),
            ),
            tick=2,
        )
        self.assertFalse(st_abs["admitted"])
        self.assertEqual(st_abs["importance_score"], 0.0)
        self.assertEqual(loop.bias_version, bver_before)


class TestMemoryRoleScoredWiring(unittest.TestCase):
    def test_default_off_and_same_timestamp_pairs(self):
        old_rs = os.environ.pop("HELM_MEMORY_ROLE_SCORED", None)
        old_mc = os.environ.get("HELM_MEMORY_COMPACT")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                mem_off = HELMConversationalMemory(session_id="rs-off", max_turns=4, storage_dir=tmp)
                comp_off = hmc.Compactor(mem_off, cold_dir=os.path.join(tmp, "cold-off"))
                self.assertIsNone(comp_off.role_store)

                os.environ["HELM_MEMORY_COMPACT"] = "1"
                os.environ["HELM_MEMORY_ROLE_SCORED"] = "1"
                mem_on = HELMConversationalMemory(session_id="rs-on", max_turns=4, storage_dir=tmp)
                comp_on = hmc.Compactor(mem_on, cold_dir=os.path.join(tmp, "cold-on"), role_cap_bytes=1400)
                self.assertIsNotNone(comp_on.role_store)

                events = [
                    ("bread_line", "eval_outcome", "PASS", "2026-11-29T10:00:00Z", 0.95, "bread batch passed at 2 cup flour"),
                    ("bread_line", "eval_outcome", "FAIL", "2026-11-29T10:00:00Z", 0.95, "bread alternate batch failed ran-out check"),
                    ("soup_line", "eval_outcome", "PASS", "2026-11-29T10:01:00Z", 0.90, "soup stock batch passed cleanly"),
                    ("soup_line", "eval_outcome", "FAIL", "2026-11-29T10:01:00Z", 0.90, "soup secondary batch failed check"),
                    ("smalltalk_1", "chatter", "NOTE", "2026-11-29T10:02:00Z", 0.05, "hello kitchen weather check " * 4),
                    ("smalltalk_2", "chatter", "NOTE", "2026-11-29T10:03:00Z", 0.05, "nice afternoon breeze outside " * 4),
                    ("cake_line", "eval_outcome", "PASS", "2026-11-29T10:04:00Z", 0.85, "cake icing ratio verified exact"),
                    ("cake_line", "eval_outcome", "FAIL", "2026-11-29T10:04:00Z", 0.85, "cake dry run failed gate same tick"),
                ]
                for idx, (tgt, knd, role, ts, imp, txt) in enumerate(events, 1):
                    comp_on.role_store.add(tgt, knd, role, ts, txt, importance=imp, turn_id=idx)

                self.assertLessEqual(comp_on.role_store.total_bytes(), 1400)
                kept_outcomes = [r for r in comp_on.role_store.items() if r["kind"] == "eval_outcome"]
                self.assertEqual(len(kept_outcomes), 6)
                for tgt in ("bread_line", "soup_line", "cake_line"):
                    roles = {r["role"] for r in comp_on.role_store.query(target=tgt)}
                    self.assertEqual(roles, {"PASS", "FAIL"})

                snap = comp_on.role_store.export_state()
                dig1 = comp_on.role_store.retrieval_off_digest()
                reloaded = hmc.RoleLinkedScoredCapStore.import_state(snap)
                self.assertEqual(reloaded.retrieval_off_digest(), dig1)
        finally:
            if old_rs is None:
                os.environ.pop("HELM_MEMORY_ROLE_SCORED", None)
            else:
                os.environ["HELM_MEMORY_ROLE_SCORED"] = old_rs
            if old_mc is None:
                os.environ.pop("HELM_MEMORY_COMPACT", None)
            else:
                os.environ["HELM_MEMORY_COMPACT"] = old_mc

    def test_compactor_housekeep_prioritizes_trivial_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_mc = os.environ.get("HELM_MEMORY_COMPACT")
            os.environ["HELM_MEMORY_COMPACT"] = "1"
            try:
                mem = HELMConversationalMemory(session_id="rs-hk", max_turns=4, storage_dir=tmp)
                comp = hmc.Compactor(mem, cold_dir=os.path.join(tmp, "cold"), role_scored=True)
                mem.compactor = comp
                mem.record_turn("I baked loaves at the river bakery.", "I baked loaves at the river bakery.", "USER_NARRATIVE", {}, "Noted.")
                mem.record_turn("Just saying hi today in passing.", "Just saying hi today in passing.", "GENERAL_KNOWLEDGE_INQUIRY", {}, "Hi.")
                mem.record_turn("The yeast jar held twelve spoons.", "The yeast jar held twelve spoons.", "USER_NARRATIVE", {}, "Noted.")
                mem.record_turn("Hello again just checking the weather.", "Hello again just checking the weather.", "GENERAL_KNOWLEDGE_INQUIRY", {}, "Fine.")
                mem.record_turn("Current turn tail one stays active.", "Current turn tail one stays active.", "USER_NARRATIVE", {}, "Noted.")
                mem.record_turn("Current turn tail two stays active.", "Current turn tail two stays active.", "USER_NARRATIVE", {}, "Noted.")
                kept_texts = [t.user_raw_text for t in mem.turns]
                self.assertIn("I baked loaves at the river bakery.", kept_texts)
                self.assertGreaterEqual(len(comp.capsules), 1)
                self.assertGreaterEqual(len(comp.role_store.items()), 1)
            finally:
                if old_mc is None:
                    os.environ.pop("HELM_MEMORY_COMPACT", None)
                else:
                    os.environ["HELM_MEMORY_COMPACT"] = old_mc


if __name__ == "__main__":
    unittest.main(verbosity=2)
