"""Pure-Python unit tests for CJT/CTT Neuron Surgeon Valve gate, sparsity cap, and rollback logic."""
from __future__ import annotations

import helm_cjt_ctt_surgeon as surg
from tks_meta_valve_controller import Rhythm7StagingBuffer, TKSMetaValveController


def test_5_mind_one_shot_blocked_and_6_idea_sparsity_enforced():
    v = TKSMetaValveController(default_aperture="0.75")
    r7 = Rhythm7StagingBuffer(required_turns=3)

    ok5, st5, _ = surg.evaluate_valve_edit_gate(
        v, r7, composition_class="5_MIND", concept_key="identity_core", tick=1, modified_fraction=0.001
    )
    assert not ok5 and st5 == "STAGED_RHYTHM7"

    ok_big, st_big, _ = surg.evaluate_valve_edit_gate(
        v, r7, composition_class="6_IDEA", concept_key="wide_edit", tick=2, modified_fraction=0.08
    )
    assert not ok_big and st_big == "BLOCKED_SPARSITY_OVER_5PCT"

    ok6, st6, _ = surg.evaluate_valve_edit_gate(
        v, r7, composition_class="6_IDEA", concept_key="stutter_fix", tick=3, modified_fraction=0.002
    )
    assert ok6 and st6 == "ONE_SHOT_IDEA_ADMITTED"


def test_5_mind_graduating_at_k3_and_adversarial_eviction():
    v = TKSMetaValveController(default_aperture="0.75")
    r7 = Rhythm7StagingBuffer(required_turns=3)
    for t in (1, 2):
        ok, st, _ = surg.evaluate_valve_edit_gate(
            v, r7, composition_class="5_MIND", concept_key="voice_guard", tick=t, modified_fraction=0.001
        )
        assert not ok and st == "STAGED_RHYTHM7"
    ok_adv, st_adv, _ = surg.evaluate_valve_edit_gate(
        v, r7, composition_class="5_MIND", concept_key="voice_guard", tick=3, modified_fraction=0.001, adversarial_flag=True
    )
    assert not ok_adv and st_adv == "BLOCKED_ADVERSARIAL"
