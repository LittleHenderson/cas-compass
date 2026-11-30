"""test_helm_noetic_fractal.py -- Unit tests for Items 1-5 (Core Fractal Algebra,
Mirror Involution, Dual Polarity, 7-Category Blind-Spot Meter, Unity Eye Loop Detector).
"""
from fractions import Fraction
import os
import sys
import unittest

import helm_cas_address as hca
from helm_agentic_executor import DynamicGoalPlanner, PreFlightRPMGate, StoichiometricToolRegistry, UnityEyeSupervisor
from helm_eye_act import UnityEyeAct
import helm_noetic_fractal as hnf
from helm_self_teach import RPMState


class TestGroup1CoreNoeticFractal(unittest.TestCase):
    def test_pure_stdlib_no_torch_or_numpy(self):
        self.assertNotIn("torch", sys.modules)
        self.assertNotIn("numpy", sys.modules)

    def test_canon_lock_rejects_ch14_drift(self):
        expected = {
            1: "Mind", 2: "Positive", 3: "Negative", 4: "Vibration",
            5: "Female", 6: "Male", 7: "Rhythm", 8: "Above", 9: "Below", 10: "Idea",
        }
        for k, name in expected.items():
            self.assertEqual(hnf.CANONICAL_NOETICS[k].name, name)
            self.assertNotIn(hnf.CANONICAL_NOETICS[k].name, hnf.FORBIDDEN_CH14_DRIFT_NAMES)

    def test_fractal_address_parse_zero_alias_and_horizon(self):
        a = hnf.FractalAddress.parse("0.3")
        self.assertEqual(a.path, (10, 3))
        b = hnf.FractalAddress.parse("5.1^C")
        self.assertEqual((b.path, b.world, b.element), ((5, 1), "C", None))
        c = hnf.FractalAddress.parse("D6:7.3.8")
        self.assertEqual((c.path, c.world, c.element, c.element_code), ((7, 3, 8), "D", 6, "D6"))
        with self.assertRaises(hnf.FractalHorizonExceeded):
            hnf.FractalAddress(path=(1,) * 13)
        with self.assertRaises(hnf.InvalidFractalAddress):
            hnf.FractalAddress(path=(11,))

    def test_all_45_non_commutative_pairs_and_40x40_simplex(self):
        res = hnf.verify_all_45_non_commutative_pairs()
        self.assertTrue(res["all_distinct"])
        self.assertEqual(res["non_commuting"], 45)
        op51 = hnf.compose_fractal("5.1")
        op15 = hnf.compose_fractal("1.5")
        self.assertNotEqual(op51.matrix_10, op15.matrix_10)
        self.assertNotEqual(op51.sha256, op15.sha256)
        v40 = [Fraction(1, 40)] * 40
        out40 = hnf.compose_fractal("7.3.8^C").apply_40(v40)
        self.assertEqual(sum(out40), Fraction(1, 1))
        self.assertTrue(all(x >= 0 for x in out40))

    def test_mirror_involution_all_1110_paths_and_planner_wiring(self):
        paths = (
            [(a,) for a in range(1, 11)]
            + [(a, b) for a in range(1, 11) for b in range(1, 11)]
            + [(a, b, c) for a in range(1, 11) for b in range(1, 11) for c in range(1, 11)]
        )
        self.assertEqual(len(paths), 1110)
        for p in paths:
            self.assertEqual(hnf.mirror_path(hnf.mirror_path(p, "full"), "full"), p)
        rpm = RPMState()
        byp = rpm.propose_mirror_bypasses("7.3")
        self.assertIn("2.3", byp)
        self.assertIn("7.6", byp)
        self.assertIn("2.6", byp)
        _g = PreFlightRPMGate()
        planner = DynamicGoalPlanner(_g, StoichiometricToolRegistry(_g))
        m_rep = planner.propose_mirror_repair("7.3")
        self.assertGreaterEqual(len(m_rep), 2)

    def test_dual_polarity_apathy_vs_ambivalence_and_inversion(self):
        apathy = hnf.DualPolarity(Fraction(0), Fraction(0))
        amb = hnf.DualPolarity(Fraction(9, 10), Fraction(9, 10))
        self.assertEqual(apathy.net_pull, Fraction(0))
        self.assertEqual(amb.net_pull, Fraction(0))
        self.assertEqual(apathy.state_class, "APATHY")
        self.assertEqual(amb.state_class, "HIGH_TENSION_AMBIVALENCE")
        self.assertEqual(amb.ambivalence, Fraction(9, 10))
        self.assertEqual(amb.charge, Fraction(9, 5))
        self.assertGreater(apathy.fisher_rao_to(amb), 2.0)
        self.assertEqual(hnf.invert_polarity_path((2, 3)), (3, 2))
        self.assertEqual(hnf.invert_polarity_path((3, 2)), (2, 3))
        seam = hnf.co_present_seam(hnf.DualPolarity(Fraction(9, 10), Fraction(1, 10)),
                                   hnf.DualPolarity(Fraction(1, 10), Fraction(9, 10)))
        self.assertEqual(seam["seam_type"], "CO_PRESENT")
        self.assertFalse(seam["merged"])

    def test_7_category_blind_spot_meter(self):
        m = hnf.FractalBlindSpotMeter()
        self.assertEqual(m.fractal_lacunarity, Fraction(1, 1))
        m.record("6.5")  # STRUCTURE only
        self.assertEqual(m.checked_categories, ("STRUCTURE",))
        self.assertEqual(m.fractal_lacunarity, Fraction(6, 7))
        m.record("1.2.4.8.10.1")  # covers remaining 6 categories including REFLEXIVE (1 repeated)
        self.assertEqual(m.fractal_lacunarity, Fraction(0, 1))
        self.assertEqual(m.unchecked_categories, ())

    def test_unity_eye_loop_detector_zero_direct_writes(self):
        eye = UnityEyeAct("HOLD")
        # Healthy sequence -> 0 whispers
        for t in range(1, 5):
            w = eye.observe_fractal_loop(tick=t, status="SUCCESS", signature=f"ok_{t}", intensity=Fraction(2, 10))
            self.assertEqual(w, [])
        # Inject 3.3.3 self-fighting aversion loop
        w_av = []
        for t in range(5, 8):
            w_av = eye.observe_fractal_loop(tick=t, status="REFUSE_AVERSION", signature="ref_x", fractal_code="3.3")
        self.assertTrue(any(x["loop_type"] == "SELF_FIGHTING_AVERSION" and x["direct_writes"] == 0 for x in w_av))
        # Inject 7.7 stutter rhythm loop
        w_st = []
        for t in range(8, 11):
            w_st = eye.observe_fractal_loop(tick=t, status="STUTTER_FAIL", signature="repeat_bread", fractal_code="7.7")
        self.assertTrue(any(x["loop_type"] == "FAILURE_STUTTER_RHYTHM" and x["direct_writes"] == 0 for x in w_st))
        # Inject 8.9.8 escalation cascade
        w_es = []
        for idx, inten in enumerate((Fraction(3, 10), Fraction(6, 10), Fraction(9, 10)), 11):
            w_es = eye.observe_fractal_loop(
                tick=idx, status="ESCALATE", intensity=inten, fractal_code="8.9.8",
                trigger_id=f"msg_{idx-1}", output_id=f"msg_{idx}",
            )
        self.assertTrue(any(x["loop_type"] == "ESCALATION_CASCADE" and x["direct_writes"] == 0 for x in w_es))
        # Supervisor hook also preserves 0 direct writes
        sup = UnityEyeSupervisor()
        wh = sup.observe_attempt_for_loops(attempt=1, status="OK", recursion_depth=13)
        self.assertTrue(any(x["loop_type"] == "HORIZON_EXCEEDED" and x["direct_writes"] == 0 for x in wh))

    def test_cas_address_v2_default_off(self):
        old = os.environ.pop("HELM_NOETIC_FRACTAL", None)
        try:
            self.assertFalse(hca.fractal_address_on())
            r_off = hca.stamp_turn({"loop_status": "SUCCESS"}, "SUCCESS")
            self.assertEqual(r_off["address"]["schema"], "cas_address/1")
            os.environ["HELM_NOETIC_FRACTAL"] = "1"
            r_on = hca.stamp_turn({"loop_status": "SUCCESS", "fractal_address": "7.3.8"}, "SUCCESS")
            self.assertEqual(r_on["address"]["schema"], "cas_address/2")
            self.assertEqual(r_on["address"]["fractal_path"], "7.3.8")
        finally:
            if old is None:
                os.environ.pop("HELM_NOETIC_FRACTAL", None)
            else:
                os.environ["HELM_NOETIC_FRACTAL"] = old


if __name__ == "__main__":
    unittest.main()
