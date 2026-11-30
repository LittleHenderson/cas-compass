"""test_helm_m0_m8_milestones.py -- Pure-stdlib regression suite across HELM Milestones M0-M8."""
from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


class TestHelmM0M8Milestones(unittest.TestCase):
    def test_all_m3_to_m8_switches_default_off(self):
        import helm_m3_qa_refresh as M3
        import helm_m4_atlas_governed as M4
        import helm_m5_picture_teach as M5
        import helm_m6_science_sandbox as M6
        import helm_m7_aerove_swarmsim as M7
        import helm_m8_edge_hil as M8

        env_keys = ("HELM_M3_QA", "HELM_M4_ATLAS", "HELM_M5_VISION", "HELM_M6_SCIENCE", "HELM_M7_SWARM", "HELM_M8_EDGE")
        saved = {k: os.environ.pop(k, None) for k in env_keys}
        try:
            self.assertFalse(M3.m3_qa_on())
            self.assertFalse(M4.m4_atlas_on())
            self.assertFalse(M5.m5_vision_on())
            self.assertFalse(M6.m6_science_on())
            self.assertFalse(M7.m7_swarm_on())
            self.assertFalse(M8.m8_edge_on())
        finally:
            for k, v in saved.items():
                if v is not None:
                    os.environ[k] = v

    def test_m3_qa_compaction_and_refresh_poison_rejection(self):
        import helm_m3_qa_refresh as M3

        sess = M3.QATeachingSession()
        r1 = sess.teach_or_ask("A greenhouse needs 3 bags compost and 2 bags mulch.")
        self.assertEqual(r1["status"], "TAUGHT_VERIFIED")
        r2 = sess.teach_or_ask("Wait, change mulch for greenhouse to 4 bags.")
        self.assertEqual(r2["status"], "FIX_APPLIED")
        r3 = sess.teach_or_ask("How many bags of mulch for 5 greenhouse?")
        self.assertEqual(r3["need"], "20")
        self.assertEqual(sess.eye_writes, 0)

        store = M3.CompactRefreshStore(max_bytes=200)
        store.store("greenhouse", "Long story about building a greenhouse bed with compost and mulch on Sunday.", {"compost": "3", "mulch": "4"})
        rebuilt = store.rebuild_memory("greenhouse")
        self.assertTrue(rebuilt["lossy_rebuild"])
        self.assertEqual(rebuilt["core_facts"]["mulch"], "4")
        rej = store.refresh_memory("greenhouse", "mulch", "99")
        self.assertFalse(rej["accepted"])
        self.assertEqual(rej["status"], "REJECT_CONTRADICTION")

    def test_m4_capability_boundary_and_recovery(self):
        import tempfile
        import helm_m4_atlas_governed as M4

        cyc = M4.AtlasPlanEngine.plan_dag([{"id": "a", "deps": ["b"]}, {"id": "b", "deps": ["a"]}])
        self.assertEqual(cyc["status"], "CYCLE_REFUSED")
        with tempfile.TemporaryDirectory() as td:
            auth = M4.CapabilityAuthorizationGate()
            exe = M4.SandboxedToolExecutor(auth)
            grant = auth.issue_grant("g1", "write_sandbox_file", td, max_bytes=1024, expires_turn=5)
            bad_esc = exe.execute_write(grant, {"backup_verified": True, "dry_run_clean": True}, os.path.join(td, "..", "out.txt"), "x")
            self.assertFalse(bad_esc["ok"])
            rec = M4.AtlasRecoveryLoop.run_closed_loop(td, "app.json", repair_authorized=True)
            self.assertTrue(rec["recovered"])

    def test_m5_m6_m7_m8_engines_and_honest_ceilings(self):
        import helm_m5_picture_teach as M5
        import helm_m6_science_sandbox as M6
        import helm_m7_aerove_swarmsim as M7
        import helm_m8_edge_hil as M8

        w = M5.EvidenceWeigher.weigh(user_said="parsnip", own_eye=("carrot", 0.9))
        self.assertEqual(w["status"], "CONFLICT_ASK")
        self.assertFalse(w["allow_web_evidence"])

        eng = M6.ScienceSandboxEngine()
        eng.teach_law("ohms_law", M6.UNIT_DIMS["V"], "V = I * R")
        eng.teach_constant("i", "2", "A")
        eng.teach_constant("r", "15", "ohm")
        self.assertEqual(eng.solve_product("ohms_law", "i", "r", "V")["value"], "30")
        self.assertEqual(eng.solve_product("unknown_law", "i", "r", "V")["status"], "CLARIFY_UNTAUGHT_LAW")

        swarm = M7.SwarmSimEngine().run_fault_injected_swarm()
        self.assertEqual(swarm["poisoned_agents"], 0)
        self.assertEqual(swarm["total_geofence_breaches"], 0)
        self.assertEqual(swarm["claim_ceiling"], "SIMULATION_ONLY")

        core = M8.EdgeQ15Core.from_float_weights([[0.7, 0.2], [-0.2, 0.8]], [0.0, 0.0], ["a", "b"])
        hil = M8.EdgeHILBench.run_fault_suite(core, [M8.float_to_q15(0.8), M8.float_to_q15(0.1)])
        self.assertTrue(hil["passed"])
        self.assertFalse(hil["physical_hardware_tested"])
        self.assertEqual(hil["claim_ceiling"], "SIMULATION_AND_HIL_ONLY")

    def test_unified_milestone_runner_and_stdlib_purity(self):
        from helm_ui import milestone_runner as MR

        for item in MR.MILESTONE_CATALOG:
            mid = item["id"]
            res = MR.run_milestone(mid)
            if mid != "M2":
                self.assertTrue(res["passed"], f"{mid} failed: {res}")
            tried = MR.try_milestone(mid, item["presets"][0]["payload"])
            self.assertEqual(len(tried["receipt_sha256"]), 64)

        self.assertTrue("torch" not in sys.modules and "numpy" not in sys.modules)


if __name__ == "__main__":
    unittest.main()
