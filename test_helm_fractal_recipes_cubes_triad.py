"""test_helm_fractal_recipes_cubes_triad.py -- Unit tests for Items 10, 11, 12, 13, 14."""
from fractions import Fraction
import unittest

import helm_fractal_cube as hfc
import helm_fractal_recipe as hfr
import helm_triad as ht


class TestGroup3RecipesCubesTriad(unittest.TestCase):
    def test_item10_unified_limiting_reagent_and_g_absent(self):
        rec = hfr.UnifiedFractalRecipe(
            goal_name="launch_feature",
            physical_reagents={"hours": Fraction(4), "budget": Fraction(100)},
            fractal_prereqs=(
                hfr.FractalPrereq("7.3", "rhythm_alignment", Fraction(7, 10)),
                hfr.FractalPrereq("3.5.8", "trigger_containment", Fraction(7, 10)),
            ),
        )
        # Unwitnessed internal fractals -> strictly UNDETERMINED, 0 invented assumptions!
        u = hfr.evaluate_unified_recipe(rec, physical_stock={"hours": Fraction(8), "budget": Fraction(200)}, witnessed_fractals={})
        self.assertEqual(u["limiting_factor"], "UNDETERMINED")
        self.assertEqual(u["invented_psychological_assumptions"], 0)
        self.assertEqual(len(u["clarify_questions"]), 2)

        # Physical shortage only -> PHYSICAL_LIMIT
        p = hfr.evaluate_unified_recipe(
            rec, physical_stock={"hours": Fraction(2), "budget": Fraction(200)},
            witnessed_fractals={"7.3": Fraction(9, 10), "3.5.8": Fraction(9, 10)},
        )
        self.assertEqual(p["limiting_factor"], "PHYSICAL_LIMIT")

        # Witnessed fractal block only -> FRACTAL_LIMIT
        f = hfr.evaluate_unified_recipe(
            rec, physical_stock={"hours": Fraction(8), "budget": Fraction(200)},
            witnessed_fractals={"7.3": Fraction(2, 10), "3.5.8": Fraction(9, 10)},
        )
        self.assertEqual(f["limiting_factor"], "FRACTAL_LIMIT")

        # Both physical AND fractal blocked -> COUPLED_LIMIT (Ch.5 Ex.20)
        c = hfr.evaluate_unified_recipe(
            rec, physical_stock={"hours": Fraction(0), "budget": Fraction(200)},
            witnessed_fractals={"7.3": Fraction(2, 10), "3.5.8": Fraction(2, 10)},
        )
        self.assertEqual(c["limiting_factor"], "COUPLED_LIMIT")

    def test_item11_sparse_fractal_cube_conservation_and_8_to_1_fold(self):
        c = hfc.FractalCubeNode("self:habit")
        self.assertEqual(c.addressable_capacity(), 1110)
        empty_bytes = c.serialized_bytes()
        c.write("5.1.3", "blind_spot_witnessed")
        c.write("7.3", "morning_cadence")
        c.write("2.3", "mixed_pull")
        rep = c.conservation_report()
        self.assertTrue(rep["conserved"])
        self.assertEqual(c.observed_ratio() + c.unknown_ratio(), Fraction(1, 1))
        self.assertEqual(c.observed_ratio(), Fraction(3, 10))
        self.assertEqual(c.unknown_ratio(), Fraction(7, 10))
        self.assertEqual(c.read("9.9.9"), "UNDETERMINED")
        self.assertLess(c.serialized_bytes(), empty_bytes + 600)

        # Cold-restart sha256 parity
        c_rt = hfc.FractalCubeNode.from_canonical_json(c.to_canonical_json())
        self.assertEqual(c.digest(), c_rt.digest())

        # 8-to-1 lossless fold
        cubes = [hfc.FractalCubeNode(f"c{i}") for i in range(8)]
        for i, cu in enumerate(cubes):
            cu.write(f"{(i % 10) + 1}.3", f"val_{i}")
        folded = hfc.fold_8_to_1_fractal_cubes(cubes)
        unfolded = hfc.unfold_8_to_1_fractal_cubes(folded)
        self.assertEqual([x.digest() for x in unfolded], [x.digest() for x in cubes])

    def test_item12_logic_gates_and_difficulty_dwp(self):
        # Substitute OR picks higher exact yield
        g_or = hfr.OrGate((
            hfr.LeafGate("butter", Fraction(2), "butter", ratio_yield=True),
            hfr.LeafGate("oil", Fraction(2), "oil", ratio_yield=True),
        ))
        ev_or = g_or.evaluate({"butter": Fraction(2), "oil": Fraction(6)})
        self.assertEqual(ev_or.status, "SATISFIED")
        self.assertEqual(ev_or.winning_branch, "oil")
        self.assertEqual(ev_or.score, Fraction(3, 1))

        # NOT allergy exclusion fails closed when present and stays UNDETERMINED when unchecked
        g_not = hfr.NotGate(hfr.LeafGate("peanuts_present"), label="no_peanuts")
        self.assertEqual(g_not.evaluate({}).status, "UNDETERMINED")
        self.assertEqual(g_not.evaluate({"peanuts_present": True}).status, "BLOCKED")
        self.assertEqual(g_not.evaluate({"peanuts_present": False}).status, "SATISFIED")

        # XOR mutually exclusive choice
        g_xor = hfr.XorGate(hfr.LeafGate("full_time_job"), hfr.LeafGate("full_time_business"))
        self.assertEqual(g_xor.evaluate({"full_time_job": True, "full_time_business": True}).status, "BLOCKED")
        self.assertEqual(g_xor.evaluate({"full_time_job": False, "full_time_business": True}).status, "SATISFIED")

        # Difficulty-tiered D/W/P
        easy = hfr.evaluate_dwp_difficulty_gate(desire="0.3", wisdom="0.4", power="0.5", difficulty="easy")
        hard = hfr.evaluate_dwp_difficulty_gate(desire="0.3", wisdom="0.4", power="0.5", difficulty="hard")
        self.assertTrue(easy["passed"])
        self.assertFalse(hard["passed"])
        self.assertEqual(hard["bottleneck_face"], "P")

    def test_item13_and_14_triad_dynamics_and_resistance(self):
        # Exact p. 523 verification: 0.512 vs 0.15
        bal = ht.manifestation_potential(Fraction(8, 10), Fraction(8, 10), Fraction(8, 10))
        unbal = ht.manifestation_potential(Fraction(1, 1), Fraction(6, 10), Fraction(5, 10))
        self.assertEqual(bal["potential_fraction"], Fraction(512, 1000))
        self.assertEqual(unbal["potential_fraction"], Fraction(15, 100))

        # All 8 directional states reachable
        seen = set()
        for du in (True, False):
            for pu in (True, False):
                for wu in (True, False):
                    st = ht.classify_directional_state(
                        (Fraction(5, 10), Fraction(5, 10), Fraction(5, 10)),
                        (Fraction(7, 10) if du else Fraction(3, 10),
                         Fraction(7, 10) if pu else Fraction(3, 10),
                         Fraction(7, 10) if wu else Fraction(3, 10)),
                    )
                    seen.add(st["direction_code"])
        self.assertEqual(len(seen), 8)

        # 70% conservation overheat early warning fires before 100% collapse
        mon = ht.ConservationLoadMonitor()
        s1 = mon.observe(Fraction(65, 100))
        s2 = mon.observe(Fraction(78, 100))
        s3 = mon.observe(Fraction(82, 100))
        self.assertFalse(s1["early_warning"])
        self.assertTrue(s3["early_warning"])
        self.assertEqual(s3["status"], "OVERHEAT_RISK")

        # Resistance thresholds
        self.assertEqual(hfr.evaluate_feasibility_resistance(scope=5, specificity=3, speed=4, resources=2).status, "FEASIBLE")
        self.assertEqual(hfr.evaluate_feasibility_resistance(scope=5, specificity=4, speed=4, resources=2).status, "WARN_ADAPT")
        self.assertEqual(hfr.evaluate_feasibility_resistance(scope=8, specificity=5, speed=5, resources=2).status, "HALT_BLOCK")
        self.assertEqual(hfr.evaluate_feasibility_resistance(scope=1, specificity=1, speed=1, resources=0).status, "HALT_BLOCK")


if __name__ == "__main__":
    unittest.main()
