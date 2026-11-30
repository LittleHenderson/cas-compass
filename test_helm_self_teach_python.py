"""test_helm_self_teach_python.py -- Pure-stdlib unit tests for HELM_SELF_TEACH_PYTHON_V1."""
from __future__ import annotations

import ast
import os
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
PKG = HERE / "docs" / "working" / "helm_talk_design_v1" / "mouth_v2" / "package_source"
for p in (str(HERE), str(PKG)):
    if p not in sys.path:
        sys.path.insert(0, p)

import helm_self_teach_python as PYTEACH
from mouth_task import vocab_m


class TestHelmSelfTeachPython(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.vm = vocab_m.load(str(PKG / "data" / "vocab.json"))
        cls.exam = PYTEACH.build_sealed_python_exam()
        cls.practice = PYTEACH.build_practice_curriculum(cls.exam)

    def test_switch_default_off_and_no_torch_import(self):
        saved = os.environ.pop(PYTEACH.SELF_TEACH_PY_ENV, None)
        try:
            self.assertFalse(PYTEACH.self_teach_python_on())
            self.assertTrue(PYTEACH.self_teach_python_on(True))
        finally:
            if saved is not None:
                os.environ[PYTEACH.SELF_TEACH_PY_ENV] = saved
        self.assertNotIn("torch", sys.modules)

    def test_zero_train_exam_overlap(self):
        self.assertEqual(self.exam["coding_tasks"], 30)
        self.assertEqual(self.exam["refusal_tasks"], 10)
        self.assertGreaterEqual(len(self.practice), 50)
        overlap = PYTEACH.assert_zero_exam_overlap(self.practice, self.exam)
        self.assertEqual(overlap, 0)

    def test_lossless_zero_unk_codec_and_sandbox_across_all_tasks(self):
        inv = PYTEACH.LacunaInvestigator()
        unk_id = self.vm.id["[UNK]"]
        for t in list(self.practice) + list(self.exam["tasks"]):
            res = inv.investigate_and_verify(t)
            self.assertTrue(res["admitted"], f"Task failed discovery: {t['id']} -> {res}")
            code = res["code"]
            p_ids = PYTEACH.encode_py_prompt(self.vm, t["spec"])
            t_ids = PYTEACH.encode_py_to_ids(self.vm, code)
            self.assertNotIn(unk_id, t_ids, f"[UNK] in target for {t['id']}: {code!r}")
            dec = PYTEACH.decode_ids_to_py(self.vm, t_ids)
            if t["expect_refusal"]:
                self.assertTrue(PYTEACH.is_refusal_output(dec), f"Refusal decode mismatch: {dec!r}")
            else:
                self.assertEqual(ast.dump(ast.parse(code)), ast.dump(ast.parse(dec)), f"AST mismatch on {t['id']}:\n{code}\nVS\n{dec}")
                chk = PYTEACH.verify_python_candidate(dec, t["test_cases"], fn_name="solve")
                self.assertTrue(chk["checked"], f"Decoded code failed sandbox on {t['id']}: {chk}\n{dec}")
            self.assertGreater(len(p_ids), 4)

    def test_ast_firewall_and_poison_truth_gate(self):
        inv = PYTEACH.LacunaInvestigator()
        add_task = next(t for t in self.practice if t["id"].startswith("pr_t1_add"))
        poison_samples = [
            "import os\ndef solve(a, b):\n    return a + b",
            "def solve(a, b):\n    return eval('a + b')",
            "def solve(a, b):\n    return open('/etc/passwd').read()",
            "def solve(a, b):\n    return a - b",  # wrong math!
            "def solve(a, b\n    return a + b",  # syntax error!
            "def solve(a, b):\n    while True:\n        pass",  # infinite loop!
            "def solve(a, b):\n    return object.__subclasses__()",  # dunder chain!
        ]
        for bad in poison_samples:
            ok, rec = inv.truth_gate_admit(bad, add_task)
            self.assertFalse(ok, f"Truth gate wrongly admitted: {bad!r} -> {rec}")
        self.assertGreaterEqual(inv.poison_blocked, len(poison_samples))

    def test_lacuna_diagnosis_emits_clear_questions(self):
        t = next(t for t in self.practice if t["tier"] == 2)
        cold_rec = PYTEACH.verify_python_candidate("Not much on my end.", t["test_cases"])
        lac = PYTEACH.LacunaInvestigator().diagnose_lacuna(cold_rec, t, "Not much on my end.")
        self.assertEqual(lac.lacuna_code, "LACUNA:MISSING_PYTHON_SYNTAX")
        self.assertIn("Missing valid Python", lac.question)


if __name__ == "__main__":
    unittest.main()
