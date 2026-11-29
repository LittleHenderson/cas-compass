"""test_helm_self_teach.py -- Unit tests for HELM-SELF-TEACH-V1 & ConceptCoverRegistry."""
from __future__ import annotations

from decimal import Decimal
from fractions import Fraction
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from helm_concept_cover_registry import (  # noqa: E402
    ConceptCoverEntry,
    ConceptCoverRegistry,
    FleetFragmentReceiptLedger,
    LOCKED_TKS_DEFINITION_SHA256,
)
from helm_self_teach import (  # noqa: E402
    AssociativeWSPModule,
    CJTBank,
    ConstitutionError,
    HELMSelfTeacher,
    ImportanceValveGate,
    TeachingSignal,
    self_teach_on,
)


def _valid_cover(concept_key: str = "LOOP_DIR", cols=(0, 1, 2, 3), text_acc="0.24",
                 drop="3.5", margin="7.0", rand_drop="0.1", wrong_drop="0.1",
                 def_sha=LOCKED_TKS_DEFINITION_SHA256) -> ConceptCoverEntry:
    return ConceptCoverEntry(
        taxonomy="CAS_40E",
        concept_key=concept_key,
        layer=15,
        neuron_cover=tuple(f"L15N{c}" for c in cols),
        cover_cols=cols,
        direction_unit=(1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        clean_margin=Decimal(margin),
        targeted_drop=Decimal(drop),
        random_control_drop=Decimal(rand_drop),
        wrong_class_control_drop=Decimal(wrong_drop),
        text_baseline_acc=Decimal(text_acc),
        hidden_acc=Decimal("0.91"),
        definition_sha256=def_sha,
    )


def _base_signal(**overrides) -> TeachingSignal:
    data = dict(
        event_id="evt-1",
        op="COMPILE_NEW_SLOT",
        taxonomy="CAS_40E",
        concept_key="RECIPE_SYNTAX_1",
        cas_address="cas:^6|C|f",
        asom_label="STARVED",
        drive_pulls=tuple(Fraction(3, 4) for _ in range(7)),
        drive_weights=tuple(Fraction(1, 7) for _ in range(7)),
        rpm_cause="REPAIR_SUBGOAL",
        unblocked_out_degree=3,
        max_out_degree=4,
        recursion_depth=2,
        lacunarity_norm=Fraction(3, 4),
        recurrence_count=2,
        owner_pinned=True,
        provenance="REAL",
        noise_entropy=Decimal("0.10"),
        slot_key=(1.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        slot_target=(0.0, 1.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0),
    )
    data.update(overrides)
    return TeachingSignal(**data)


class TestHELMConceptCoverAndSelfTeach(unittest.TestCase):
    def test_switch_default_off(self) -> None:
        old = os.environ.pop("HELM_SELF_TEACH", None)
        try:
            self.assertFalse(self_teach_on())
            os.environ["HELM_SELF_TEACH"] = "ON"
            self.assertTrue(self_teach_on())
            os.environ["HELM_SELF_TEACH"] = "0"
            self.assertFalse(self_teach_on())
            self.assertTrue(self_teach_on(True))
        finally:
            if old is not None:
                os.environ["HELM_SELF_TEACH"] = old
            else:
                os.environ.pop("HELM_SELF_TEACH", None)

    def test_cover_registry_gates(self) -> None:
        reg = ConceptCoverRegistry()
        ok_res = reg.register(_valid_cover("GOOD"))
        self.assertTrue(ok_res.verified)
        self.assertEqual(ok_res.confidence_tier, "medium")

        bad_hash = reg.register(_valid_cover("BAD_HASH", def_sha="0" * 64))
        self.assertFalse(bad_hash.verified)
        self.assertEqual(bad_hash.reason, "DEFINITION_HASH_MISMATCH")

        leak = reg.register(_valid_cover("LEAK", text_acc="0.60"))
        self.assertFalse(leak.verified)
        self.assertEqual(leak.reason, "SURFACE_LEAKAGE_FAILED")

        over_cap = reg.register(_valid_cover("CAP", drop="6.9", margin="7.0"))
        self.assertFalse(over_cap.verified)
        self.assertEqual(over_cap.status, "unavailable")

        weak_ctrl = reg.register(_valid_cover("WEAK", drop="3.5", rand_drop="2.0"))
        self.assertFalse(weak_ctrl.verified)
        self.assertEqual(weak_ctrl.reason, "FAILED_2X_MATCHED_CONTROL_RATIO")

    def test_valve_interlocks_block_poison_and_noise(self) -> None:
        teacher = HELMSelfTeacher()
        teacher.registry.register(_valid_cover("RECIPE_SYNTAX_1"))

        # 1. INTERNAL daydream refused
        r_day = teacher.step(_base_signal(event_id="daydream", provenance="INTERNAL"))
        self.assertFalse(r_day.admitted)
        self.assertEqual(r_day.importance_verdict.gate_interlock, "REFUSE:INTERNAL_WITNESS")
        self.assertEqual(r_day.pre_weight_sha256, r_day.post_weight_sha256)

        # 2. Constitutional beta_eval tamper -> G-FORBIDDEN
        r_law = teacher.step(_base_signal(event_id="law2", beta_eval_attempt=Fraction(2, 1)))
        self.assertFalse(r_law.admitted)
        self.assertEqual(r_law.importance_verdict.gate_interlock, "G-FORBIDDEN")

        # 3. Missing / unverified cover -> G-ABSENT
        r_cov = teacher.step(_base_signal(event_id="nocov", concept_key="UNKNOWN_CONCEPT"))
        self.assertFalse(r_cov.admitted)
        self.assertEqual(r_cov.importance_verdict.gate_interlock, "G-ABSENT")

        # 4. Noise exceeding aperture_sigma -> G-LIMIT
        r_lim = teacher.step(_base_signal(event_id="noisy", noise_entropy=Decimal("0.95")))
        self.assertFalse(r_lim.admitted)
        self.assertEqual(r_lim.importance_verdict.gate_interlock, "G-LIMIT")

        # 5. Low importance chatter < 2/5 -> 0 churn
        r_low = teacher.step(_base_signal(
            event_id="chatter",
            drive_pulls=tuple(Fraction(1, 10) for _ in range(7)),
            rpm_cause="NONE",
            asom_label="NOT_EMITTED",
            recurrence_count=0,
            owner_pinned=False,
        ))
        self.assertFalse(r_low.admitted)
        self.assertEqual(r_low.importance_verdict.gate_interlock, "BELOW_IMPORTANCE_THRESHOLD")

    def test_orthogonal_slot_compile_zero_forgetting_and_capacity(self) -> None:
        teacher = HELMSelfTeacher()
        keys = [
            (1.0, 0.2, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            (0.0, 1.0, 0.3, 0.0, 0.0, 0.0, 0.0, 0.0),
            (0.0, 0.0, 1.0, 0.4, 0.0, 0.0, 0.0, 0.0),
        ]
        tgts = [
            (0.9, 0.1, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            (0.1, 0.8, 0.2, 0.0, 0.0, 0.0, 0.0, 0.0),
            (0.0, 0.2, 0.7, 0.3, 0.0, 0.0, 0.0, 0.0),
        ]
        for idx, (k, y) in enumerate(zip(keys, tgts)):
            ck = f"SLOT_{idx}"
            teacher.registry.register(_valid_cover(ck))
            rec = teacher.step(_base_signal(event_id=f"s{idx}", concept_key=ck, slot_key=k, slot_target=y))
            self.assertTrue(rec.committed, rec)
            self.assertEqual(rec.rpa_status, "VERIFIED")

        # Verify all 3 prior slots predict accurately with zero forgetting
        for k, y in zip(keys, tgts):
            kn = (sum(v * v for v in k)) ** 0.5
            pred = teacher.wsp.forward([v / kn for v in k])
            err = sum((a - b) ** 2 for a, b in zip(pred, y)) ** 0.5
            self.assertLess(err, 1e-6)

        # Fill remaining 5 orthogonal dimensions then verify capacity guard triggers rollback
        for idx in range(3, 8):
            vec = [0.0] * 8
            vec[idx] = 1.0
            ck = f"SLOT_{idx}"
            teacher.registry.register(_valid_cover(ck))
            teacher.step(_base_signal(event_id=f"s{idx}", concept_key=ck, slot_key=tuple(vec), slot_target=tuple(vec)))

        teacher.registry.register(_valid_cover("SLOT_OVERFLOW"))
        r_ov = teacher.step(_base_signal(
            event_id="sover", concept_key="SLOT_OVERFLOW",
            slot_key=(0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5),
            slot_target=(1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        ))
        self.assertTrue(r_ov.admitted)
        self.assertFalse(r_ov.committed)
        self.assertTrue(r_ov.rollback_executed)
        self.assertEqual(r_ov.post_weight_sha256, r_ov.pre_weight_sha256)

    def test_exp4_bypass_graft_and_exp8_directional_ablate(self) -> None:
        teacher = HELMSelfTeacher()
        teacher.registry.register(_valid_cover("BYPASS_TRAP", cols=(0, 1)))
        u_hat = (0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)
        x_off = (0.0, 0.0, 0.0, 0.0, 0.1, 0.0, 0.0, 0.0)
        x_on = (0.0, 0.0, 0.0, 0.0, 0.95, 0.0, 0.0, 0.0)
        y_want = (0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        r_bp = teacher.step(_base_signal(
            event_id="bp1", op="GRAFT_BYPASS", concept_key="BYPASS_TRAP",
            bypass_u_hat=u_hat, bypass_theta_mid=0.5, bypass_delta_guard=0.05,
            bypass_desired_delta=y_want, target_probes=((x_on, y_want),),
        ))
        self.assertTrue(r_bp.committed)
        self.assertEqual(teacher.wsp.forward(x_off)[5], 0.0)
        self.assertGreater(teacher.wsp.forward(x_on)[5], 0.8)

        # Exp-8 directional ablation restricted strictly to cover cols (0,1,2,3)
        teacher.registry.register(_valid_cover("LOOP_TRAP", cols=(0, 1, 2, 3)))
        unmodified_col_before = [teacher.wsp.W_mlp_out[i][10] for i in range(8)]
        r_ab = teacher.step(_base_signal(
            event_id="ab1", op="DIRECTIONAL_ABLATE", concept_key="LOOP_TRAP",
            asom_label="OVERSATURATED",
            ablate_u_bad=(1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            target_probes=(((0.0,) * 8, (0.0,) * 8),),
        ))
        self.assertTrue(r_ab.committed)
        self.assertLessEqual(r_ab.shadow_report.modified_fraction, 0.05)
        self.assertEqual([teacher.wsp.W_mlp_out[i][10] for i in range(8)], unmodified_col_before)
        self.assertLess(r_ab.shadow_report.target_error_after, r_ab.shadow_report.target_error_before)

    def test_exact_recipe_solve_and_cjt_law2_and_forced_rollback(self) -> None:
        teacher = HELMSelfTeacher()
        # Recipe witness updates (both ingredients of bread) through self-teacher
        r_rec = teacher.step(_base_signal(
            event_id="rec1", op="EXACT_RECIPE_SOLVE", concept_key="bread_flour",
            rpm_cause="REPAIR_SUBGOAL",
            recipe_witness={
                "product": "bread",
                "stock_before": {"flour": ("10", "cup"), "water": ("8", "cup")},
                "made": "5",
                "ran_out": "flour",
            },
        ))
        self.assertTrue(r_rec.committed)
        self.assertEqual(r_rec.post_bias_version, 1)
        self.assertEqual(teacher.rpm.lacunarity, Fraction(1, 4))

        r_rec2 = teacher.step(_base_signal(
            event_id="rec2", op="EXACT_RECIPE_SOLVE", concept_key="bread_water",
            rpm_cause="LACUNA_UNLEARNED",
            recipe_witness={
                "product": "bread",
                "stock_before": {"flour": ("20", "cup"), "water": ("5", "cup")},
                "made": "5",
                "ran_out": "water",
            },
        ))
        self.assertTrue(r_rec2.committed)
        self.assertEqual(r_rec2.post_bias_version, 2)
        ev = teacher.recipe_book.evaluate("bread", {"flour": ("10", "cup"), "water": ("8", "cup")})
        self.assertEqual(ev["status"], "EVALUATED")
        self.assertEqual(ev["yield"], "5")

        # Law 2 constitution check on CJTBank
        bank = CJTBank()
        with self.assertRaises(ConstitutionError):
            bank.adjust("decompose_eval", "STARVED", Fraction(3, 4), 1.0, 0.1)

        # Forced shadow rollback preserves exact byte digest
        teacher.registry.register(_valid_cover("SLOT_ROLL"))
        r_rb = teacher.step(_base_signal(
            event_id="rb1", concept_key="SLOT_ROLL",
            slot_key=(0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0),
            slot_target=(0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0),
        ), force_shadow_fail=True)
        self.assertTrue(r_rb.admitted)
        self.assertFalse(r_rb.committed)
        self.assertTrue(r_rb.rollback_executed)
        self.assertEqual(r_rb.pre_weight_sha256, r_rb.post_weight_sha256)
        self.assertEqual(r_rb.rpa_status, "REJECTED")

    def test_fleet_fragment_anti_replay_and_worm_guard(self) -> None:
        ledger = FleetFragmentReceiptLedger()
        rec1 = ledger.mint_and_verify(
            audit_id="a1", job_id="j1", worker_id="w1", shard_id="s1",
            definition_sha256=LOCKED_TKS_DEFINITION_SHA256,
            produced_outputs=["out1"], missing_outputs=[], payload={"k": 1}, worm_retained=True,
        )
        self.assertEqual(rec1.verifier_decision, "ACCEPT")
        with self.assertRaises(ValueError):
            ledger.mint_and_verify(
                audit_id="a1", job_id="j1", worker_id="w1", shard_id="s1",
                definition_sha256=LOCKED_TKS_DEFINITION_SHA256,
                produced_outputs=["out1"], missing_outputs=[], payload={"k": 1}, worm_retained=True,
            )
        rec2 = ledger.mint_and_verify(
            audit_id="a1", job_id="j2", worker_id="w1", shard_id="s1",
            definition_sha256=LOCKED_TKS_DEFINITION_SHA256,
            produced_outputs=["out1"], missing_outputs=[], payload={"k": 2}, worm_retained=False,
        )
        self.assertEqual(rec2.verifier_decision, "FLAG_FOR_HUMAN_REVIEW")


if __name__ == "__main__":
    unittest.main()
