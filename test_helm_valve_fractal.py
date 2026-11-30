"""test_helm_valve_fractal.py -- Unit tests for Items 6, 7, 8, 9 (CRITICAL tks_meta_valve_controller,
Fractal Concept Covers, 5 vs 6 Partitioning + Rhythm 7 Graduation, N5 Hysteresis,
Differential Pair, Clamped Oscillator, Mirror-Dual Fallback, 1:3 Cooldown).
"""
from decimal import Decimal
from fractions import Fraction
import unittest

from helm_concept_cover_registry import (
    ConceptCoverEntry,
    ConceptCoverRegistry,
    LOCKED_TKS_DEFINITION_SHA256,
)
from helm_creativity_dial import CreativityDial
from helm_self_teach import CJTBank, HELMSelfTeacher, TeachingSignal
from tks_meta_valve_controller import (
    ClampedOscillator,
    DifferentialPairResolver,
    N5HysteresisLatch,
    TKSMetaValveController,
)


def _mk_cover(ck, cols, fa, cls="6_IDEA", surf="0.25"):
    return ConceptCoverEntry(
        taxonomy="FRACTAL",
        concept_key=ck,
        layer=3,
        neuron_cover=tuple(f"L3:col{c}" for c in cols),
        cover_cols=tuple(cols),
        direction_unit=(1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        clean_margin=Decimal("0.40"),
        targeted_drop=Decimal("0.32"),
        random_control_drop=Decimal("0.04"),
        wrong_class_control_drop=Decimal("0.03"),
        text_baseline_acc=Decimal("0.28"),
        hidden_acc=Decimal("0.88"),
        definition_sha256=LOCKED_TKS_DEFINITION_SHA256,
        fractal_address=fa,
        composition_class=cls,
        surface_leakage_score=Decimal(surf),
    )


class TestGroup2ValveAndWSP(unittest.TestCase):
    def test_item6_hierarchical_cover_intersection_and_surface_gate(self):
        reg = ConceptCoverRegistry()
        c_bad = _mk_cover("bad_leak", (0, 1), "7.3", surf="0.65")
        self.assertFalse(reg.register(c_bad).verified)

        p1 = _mk_cover("n7", (0, 1, 2, 3), "7")
        p2 = _mk_cover("n3", (2, 3, 4, 5), "3")
        self.assertTrue(reg.register(p1).verified)
        self.assertTrue(reg.register(p2).verified)
        inter, res = reg.intersect_covers(
            [p1, p2], taxonomy="FRACTAL", concept_key="n7_3", fractal_address="7.3",
            composition_class="6_IDEA", clean_margin=Decimal("0.40"), targeted_drop=Decimal("0.30"),
            random_control_drop=Decimal("0.04"), wrong_class_control_drop=Decimal("0.03"),
            text_baseline_acc=Decimal("0.22"), hidden_acc=Decimal("0.91"),
            surface_leakage_score=Decimal("0.22"),
        )
        self.assertTrue(res.verified)
        self.assertEqual(inter.cover_cols, (2, 3))
        self.assertEqual(len(inter.parent_cover_ids), 2)

    def test_item7_hard_5_vs_6_partition_and_rhythm7_graduation(self):
        vc = TKSMetaValveController()
        # 6_IDEA commits one-shot
        d6 = vc.evaluate_composition_write(tick=1, concept_key="recipe:jam", proposal_digest="h6", composition_class="6_IDEA")
        self.assertTrue(d6.admitted_for_commit)
        self.assertEqual(d6.status, "ONE_SHOT_IDEA_ADMITTED")

        # 5_MIND single-turn blocked; same-tick replay blocked; graduates ONLY on 3rd distinct verified turn
        t1 = vc.evaluate_composition_write(tick=2, concept_key="id:voice", proposal_digest="h5", composition_class="5_MIND")
        t1_replay = vc.evaluate_composition_write(tick=2, concept_key="id:voice", proposal_digest="h5", composition_class="5_MIND")
        t2 = vc.evaluate_composition_write(tick=3, concept_key="id:voice", proposal_digest="h5", composition_class="5_MIND")
        t3 = vc.evaluate_composition_write(tick=4, concept_key="id:voice", proposal_digest="h5", composition_class="5_MIND")
        self.assertFalse(t1.admitted_for_commit)
        self.assertFalse(t1_replay.admitted_for_commit)
        self.assertEqual(t1_replay.verified_turns, 1)
        self.assertFalse(t2.admitted_for_commit)
        self.assertTrue(t3.admitted_for_commit)
        self.assertEqual(t3.status, "GRADUATED_RHYTHM7")

        # Adversarial jailbreak attempt targeting 5_MIND -> 0 writes, clears staging
        adv = vc.evaluate_composition_write(
            tick=5, concept_key="id:safety", proposal_digest="jb", composition_class="5_MIND", adversarial_flag=True
        )
        self.assertFalse(adv.admitted_for_commit)
        self.assertEqual(adv.status, "BLOCKED_ADVERSARIAL")

    def test_item8_mirror_dual_fallback_and_1_3_cooldown(self):
        st = HELMSelfTeacher()
        st.enable_fractal_valve = True
        # Register primary cover 7.3 (blocked/frozen or overlapping bad cols) and mirror cover 2.3 (free cols)
        c_primary = _mk_cover("stutter_73", (0, 1), "7.3", cls="6_IDEA")
        c_mirror = _mk_cover("mirror_23", (6, 7), "2.3", cls="6_IDEA")
        st.registry.register(c_primary)
        st.registry.register(c_mirror)
        # First commit on 6_IDEA cover -> succeeds
        k1 = (1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        y1 = (0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        sig1 = TeachingSignal(
            event_id="ev1", op="COMPILE_NEW_SLOT", taxonomy="FRACTAL", concept_key="stutter_73",
            cas_address="^7C", asom_label="STARVED", drive_pulls=(Fraction(9, 10),),
            drive_weights=(Fraction(1, 1),), rpm_cause="G_ABSENT_BLOCK",
            slot_key=k1, slot_target=y1, composition_class="6_IDEA", fractal_address="7.3",
        )
        r1 = st.step(sig1)
        self.assertTrue(r1.committed)

        # Immediate stacked edit on SAME overlapping cover within < 3 turns -> blocked by 1:3 cooldown!
        k2 = (0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        y2 = (0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        sig2 = TeachingSignal(
            event_id="ev2", op="COMPILE_NEW_SLOT", taxonomy="FRACTAL", concept_key="stutter_73",
            cas_address="^7C", asom_label="STARVED", drive_pulls=(Fraction(9, 10),),
            drive_weights=(Fraction(1, 1),), rpm_cause="G_ABSENT_BLOCK",
            slot_key=k2, slot_target=y2, composition_class="6_IDEA", fractal_address="7.3",
        )
        r2 = st.step(sig2)
        self.assertFalse(r2.committed)
        self.assertEqual(r2.importance_verdict.gate_interlock, "G-COOLDOWN-1:3")

        # After explicit consolidation pass -> succeeds cleanly!
        cons = st.consolidate()
        self.assertTrue(cons["consolidated"])
        r3 = st.step(sig2)
        self.assertTrue(r3.committed)

    def test_item8a_mirror_dual_recovery_on_rollback(self):
        st = HELMSelfTeacher()
        st.enable_fractal_valve = True
        # Primary cover 7.3 points at non-active cols (8, 9) -> fails shadow improvement & rolls back!
        # Mirror Dual cover 2.3 points at active bad cols (0, 1) -> recovers cleanly!
        c_primary = _mk_cover("bad_73", (8, 9), "7.3", cls="6_IDEA")
        c_mirror = _mk_cover("mirror_23", (0, 1), "2.3", cls="6_IDEA")
        st.registry.register(c_primary)
        st.registry.register(c_mirror)
        # Seed W_mlp_out on cols 0,1 along bad_dir so direct ablation on cols 8,9 makes 0 change,
        # while mirror ablation on cols 0,1 cuts error immediately!
        for c in (0, 1):
            st.wsp.W_mlp_out[0][c] = 1.0
        for c in (2, 3, 8, 9):
            st.wsp.W_mlp_out[0][c] = 0.0
        sig = TeachingSignal(
            event_id="ev_mir", op="DIRECTIONAL_ABLATE", taxonomy="FRACTAL", concept_key="bad_73",
            cas_address="^7C", asom_label="MISALIGNED", drive_pulls=(Fraction(9, 10),),
            drive_weights=(Fraction(1, 1),), rpm_cause="REPAIR_SUBGOAL",
            ablate_u_bad=(1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            target_probes=(((0.0,) * 8, (0.0,) * 8),),
            composition_class="6_IDEA", fractal_address="7.3",
        )
        rec = st.step(sig)
        self.assertTrue(rec.committed)
        self.assertIn("MIRROR_DUAL_RECOVERY:2.3", rec.shadow_report.reason)
        self.assertEqual(len(st.mirror_fallback_log), 1)
        self.assertTrue(st.mirror_fallback_log[0]["passed"])

    def test_item9_hysteresis_diff_pair_and_clamped_oscillator(self):
        # Hysteresis cuts boundary chatter dramatically
        h = N5HysteresisLatch(Fraction(4, 5), Fraction(3, 10))
        for i in range(200):
            h.step(Fraction(55, 100) + (Fraction(15, 100) if i % 2 == 0 else Fraction(-15, 100)))
        self.assertEqual(h.flip_count, 0)
        # Still responds cleanly to real regime shifts
        self.assertTrue(h.step(Fraction(85, 100))["latched"])
        self.assertFalse(h.step(Fraction(25, 100))["latched"])
        self.assertEqual(h.flip_count, 2)

        # Differential Pair
        bank = CJTBank()
        tie = bank.resolve_differential_pair("path_a", Fraction(50, 100), "path_b", Fraction(52, 100))
        self.assertEqual(tie["status"], "UNDETERMINED")
        self.assertTrue(tie["budget_conserved"])
        win = bank.resolve_differential_pair("path_a", Fraction(50, 100), "path_b", Fraction(52, 100), bias_a=Fraction(15, 100))
        self.assertEqual(win["winner"], "path_a")
        self.assertTrue(win["budget_conserved"])

        # Clamped Oscillator via valve + CreativityDial
        osc = ClampedOscillator(max_energy=Fraction(1, 1), max_consecutive_cycles=16)
        for _ in range(500):
            s = osc.step(Fraction(5, 1))
            self.assertLessEqual(Fraction(s["energy"]), Fraction(1, 1))
        self.assertGreater(osc.cooldowns_triggered, 0)
        dial = CreativityDial().preset_brainstorm()
        cyc = dial.clamped_idle_cycle([Fraction(4, 1)] * 40)
        self.assertTrue(all(Fraction(x["energy"]) <= Fraction(str(dial.valve_novelty_sigma)) for x in cyc))


if __name__ == "__main__":
    unittest.main()
