"""test_helm_mouth_40e.py -- Verification tests for the 40-Element Mouth (HELM_MOUTH_40E)."""
from __future__ import annotations

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import helm_chat  # noqa: E402
import helm_mouth_40e as m40  # noqa: E402


class TestMouth40E(unittest.TestCase):
    def test_switch_default_off_and_chat_parity(self):
        old = os.environ.pop("HELM_MOUTH_40E", None)
        try:
            self.assertFalse(m40.mouth_40e_on())
            sess = helm_chat.HELMConversationalSession()
            self.assertIsNone(sess.mouth_40e)
        finally:
            if old is not None:
                os.environ["HELM_MOUTH_40E"] = old

    def test_all_40_elements_and_4_registers_ctt_vocab_encoding(self):
        self.assertEqual(len(m40.ELEMENTS_40), 40)
        vpath = os.path.join(HERE, "docs", "working", "helm_talk_design_v1", "mouth_v2", "package_source", "data", "vocab.json")
        vd = json.loads(open(vpath, encoding="utf-8").read())
        tokens = list(vd["specials"]) + list(vd["cas_tokens"]) + ["en:" + p for p in vd["english_pieces"]] + ["[M]"]
        id_map = {t: i for i, t in enumerate(tokens)}

        encoded_count = 0
        for d in m40.DOMAINS_ORDER:
            for n in m40.NOETICS_ORDER:
                for r in m40.REGISTERS_ORDER:
                    coord = m40.Element40Coord(noetic=n, domain=d, register=r)
                    ids = m40.encode_40e_ctt_tokens(coord, "answer stonewick colonies eight", id_map)
                    self.assertEqual(ids[0], id_map["[M]"])
                    self.assertEqual(ids[1], id_map[f"^{n}"])
                    self.assertEqual(ids[2], id_map[f"^{d}"])
                    self.assertEqual(ids[3], id_map[f"|{r}"])
                    self.assertEqual(ids[4], id_map["[SEP]"])
                    encoded_count += 1
        self.assertEqual(encoded_count, 160)

    def test_40e_tone_variation_preserves_exact_facts(self):
        mouth = m40.Mouth40E()
        rec = {
            "loop_status": "SUCCESS_EVALUATED",
            "recipe_receipt": {"product": "bread", "yield": "5/2", "limiting_reagent": "flour"},
            "cas_address": {"domain": "C", "register": "f", "element": "^8C"},
        }
        fb = "We can make 5/2 units of bread, and flour will run out first."
        out1 = mouth.speak(rec, fb, user_text="How much bread?", turn_index=1)
        self.assertTrue(out1.guard_ok)
        self.assertFalse(out1.fallback_used)
        self.assertEqual(out1.element, "^8C")
        self.assertEqual(out1.register, "f")
        self.assertIn("5/2", out1.text)
        self.assertIn("flour", out1.text.lower())

        out_diff_turn = mouth.speak(
            {**rec, "cas_address": {"domain": "O", "register": "E", "element": "^2O"}},
            fb,
            user_text="How much bread?",
            turn_index=2,
        )
        self.assertTrue(out_diff_turn.guard_ok)
        self.assertEqual(out_diff_turn.element, "^2O")
        self.assertNotEqual(out1.text, out_diff_turn.text)

    def test_adversarial_guard_rejects_and_falls_back(self):
        mouth = m40.Mouth40E()
        rec = {
            "loop_status": "SUCCESS_EVALUATED",
            "recipe_receipt": {"product": "bread", "yield": "2", "limiting_reagent": "flour"},
        }
        fb = "We can make 2 units of bread, and flour will run out first."
        attacks = [
            ("invented number", lambda c, u, r: "We can make 99 loaves of bread using flour."),
            ("dropped limiting", lambda c, u, r: "We can make 2 units of bread easily."),
            ("cas jargon leak", lambda c, u, r: "Through ^8C RPM gate, bread yields 2 with flour."),
            ("stutter echo", lambda c, u, r: "Bread bread yields 2 units, and flour runs out first."),
        ]
        for label, bad_fn in attacks:
            res = mouth.speak(rec, fb, user_text="How much bread?", neural_fn=bad_fn)
            self.assertFalse(res.guard_ok, label)
            self.assertTrue(res.fallback_used, label)
            self.assertEqual(res.text, fb, label)

    def test_helm_chat_live_turn_when_40e_on(self):
        old = os.environ.get("HELM_MOUTH_40E")
        os.environ["HELM_MOUTH_40E"] = "1"
        try:
            sess = helm_chat.HELMConversationalSession()
            self.assertIsNotNone(sess.mouth_40e)
            sess.handle_turn("We have 6 cups flour and 4 cups water.")
            self.assertGreaterEqual(len(sess.mouth_40e.history), 1)
            self.assertTrue(sess.mouth_40e.history[-1]["guard_ok"])
        finally:
            if old is None:
                os.environ.pop("HELM_MOUTH_40E", None)
            else:
                os.environ["HELM_MOUTH_40E"] = old


    def test_default_off_and_no_weights_never_imports_neural_backend(self):
        old_sw = os.environ.pop("HELM_MOUTH_40E", None)
        old_w = os.environ.pop("HELM_MOUTH_40E_WEIGHTS", None)
        try:
            self.assertFalse(m40.mouth_40e_on())
            sess = helm_chat.HELMConversationalSession()
            self.assertIsNone(sess.mouth_40e)
            mouth = m40.Mouth40E()
            self.assertIsNone(mouth.weights_path)
            self.assertIsNone(mouth._neural_backend)
        finally:
            if old_sw is not None:
                os.environ["HELM_MOUTH_40E"] = old_sw
            if old_w is not None:
                os.environ["HELM_MOUTH_40E_WEIGHTS"] = old_w

    def test_missing_weights_path_fails_closed_safely(self):
        mouth = m40.Mouth40E(weights_path="/nonexistent/helm_missing/final.pt")
        rec = {
            "loop_status": "SUCCESS_EVALUATED",
            "recipe_receipt": {"product": "bread", "yield": "2", "limiting_reagent": "flour"},
            "cas_address": {"domain": "C", "register": "f", "element": "^8C"},
        }
        fb = "We can make 2 units of bread, and flour runs out first."
        res = mouth.speak(rec, fb, user_text="How much bread?", turn_index=1)
        self.assertIsNotNone(mouth.neural_load_error)
        self.assertNotIn("torch", sys.modules)
        self.assertNotIn("numpy", sys.modules)
        import helm_mouth_40e_neural as m40n
        with self.assertRaises(FileNotFoundError):
            m40n.SubprocessCTTNeuralMouthBackend("/nonexistent/helm_missing/final.pt")
        self.assertNotIn("torch", sys.modules)
        self.assertNotIn("numpy", sys.modules)
        self.assertTrue(res.guard_ok)
        self.assertFalse(res.fallback_used)
        self.assertEqual(res.source, "40e_tone")
        self.assertIn("2", res.text)
        self.assertIn("flour", res.text.lower())

    def test_neural_cue_builder_clean_of_jargon(self):
        import helm_mouth_40e_neural as m40n
        self.assertNotIn("torch", sys.modules)
        sit_ans, cue_ans = m40n.build_neural_cue(
            {"loop_status": "SUCCESS_EVALUATED"},
            fallback_text="With 9 cups flour we can make 4.5 units of bread.",
            user_text="How much bread?",
        )
        self.assertEqual(sit_ans, "ANSWER")
        self.assertNotIn("^", cue_ans)
        self.assertIn("4.5", cue_ans)
        sit_ask, cue_ask = m40n.build_neural_cue(
            {"loop_status": "UNDETERMINED_CLARIFY"},
            fallback_text="I still need one batch where milk ran out first.",
            user_text="How much gingerbread?",
        )
        self.assertEqual(sit_ask, "ASK")
        self.assertIn("milk", cue_ask)
        sit_ref, cue_ref = m40n.build_neural_cue(
            {"loop_status": "REFUSE_ABSENT"},
            fallback_text="Through RPM and ^8C nothing was saved.",
            user_text="Can we guess?",
        )
        self.assertEqual(sit_ref, "REFUSE")
        self.assertNotIn("rpm", cue_ref.lower())
        self.assertNotIn("^", cue_ref)

    def test_tightened_fact_guard_catches_dropped_witness_and_inventory_numbers(self):
        wit_rec = {
            "loop_status": "WITNESS_ADMITTED",
            "english_in": {"witness": {"product": "bread", "limiting_reagent": "flour"}},
        }
        wit_fb = "Got it: one bread needs 2 flour."
        ok_bad_num, why_bad_num = m40.verify_mouth_40e_output(
            "Got it: one bread needs flour.", fallback_text=wit_fb, receipt=wit_rec
        )
        self.assertFalse(ok_bad_num)
        self.assertIn("DROPPED_REQUIRED_FACT (2)", why_bad_num)

        inv_rec = {
            "loop_status": "INVENTORY_RECORDED",
            "stock_recorded": [{"name": "flour", "amount": "9"}, {"name": "milk", "amount": "4"}],
        }
        inv_fb = "Recorded 9 cups flour and 4 cups milk on hand."
        ok_drop_milk, why_drop_milk = m40.verify_mouth_40e_output(
            "Recorded 9 cups flour and 4 cups water on hand.", fallback_text=inv_fb, receipt=inv_rec
        )
        self.assertFalse(ok_drop_milk)
        self.assertIn("DROPPED_REQUIRED_FACT (milk)", why_drop_milk)

        dec_rec = {
            "loop_status": "SUCCESS_EVALUATED",
            "recipe_receipt": {"product": "bread", "yield": "4.5", "limiting_reagent": "flour"},
        }
        dec_fb = "Going by 9 cups flour, we can make 4.5 bread."
        ok_trunc, why_trunc = m40.verify_mouth_40e_output(
            "Going by 9 cups flour, we can make 4 bread.", fallback_text=dec_fb, receipt=dec_rec
        )
        self.assertFalse(ok_trunc)
        self.assertIn("INVENTED_NUMBER (4)", why_trunc)

        ok_drop_dec, why_drop_dec = m40.verify_mouth_40e_output(
            "Going by 9 cups flour, we can make bread.", fallback_text=dec_fb, receipt=dec_rec
        )
        self.assertFalse(ok_drop_dec)
        self.assertIn("DROPPED_REQUIRED_FACT (4.5)", why_drop_dec)

    def test_remote_http_backend_live_mock_and_fail_closed(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import threading

        mode = {"reply": "Looking at the figures, bread makes 4.5 units because flour runs out first."}

        class _MockHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *a):
                pass

            def do_GET(self):
                if self.path == "/health":
                    b = json.dumps({"ok": True, "device": "mock-cuda"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(b)))
                    self.end_headers()
                    self.wfile.write(b)

            def do_POST(self):
                auth = self.headers.get("Authorization")
                if auth != "Bearer test-secret-tok":
                    b = json.dumps({"ok": False, "error": "Unauthorized"}).encode("utf-8")
                    self.send_response(401)
                    self.send_header("Content-Length", str(len(b)))
                    self.end_headers()
                    self.wfile.write(b)
                    return
                n = int(self.headers.get("Content-Length") or 0)
                _ = json.loads(self.rfile.read(n).decode("utf-8"))
                b = json.dumps({"ok": True, "text": mode["reply"], "cue": "test", "situation": "ANSWER"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockHandler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            url = f"http://127.0.0.1:{port}"
            rec = {
                "loop_status": "SUCCESS_EVALUATED",
                "recipe_receipt": {"product": "bread", "yield": "4.5", "limiting_reagent": "flour"},
                "cas_address": {"domain": "C", "register": "f", "element": "^8C"},
            }
            fb = "We can make 4.5 bread, and flour runs out first."

            # (a) Valid token + valid reply -> neural_ctt & guard_ok=True
            m_ok = m40.Mouth40E(server_url=url, server_token="test-secret-tok")
            res_ok = m_ok.speak(rec, fb, user_text="How much bread?", turn_index=1)
            self.assertEqual(res_ok.source, "neural_ctt")
            self.assertTrue(res_ok.guard_ok)
            self.assertFalse(res_ok.fallback_used)

            # (b) Valid token + hallucinated number -> fail-closed fallback_guard
            mode["reply"] = "We can make 99 bread and flour runs out first."
            res_halluc = m_ok.speak(rec, fb, user_text="How much bread?", turn_index=2)
            self.assertFalse(res_halluc.guard_ok)
            self.assertTrue(res_halluc.fallback_used)
            self.assertEqual(res_halluc.source, "fallback_guard")
            self.assertEqual(res_halluc.text, fb)

            # (c) Wrong token -> 401 captured gracefully, falls back cleanly without crash
            m_bad = m40.Mouth40E(server_url=url, server_token="wrong-token")
            res_auth = m_bad.speak(rec, fb, user_text="How much bread?", turn_index=3)
            self.assertIsNotNone(m_bad.neural_load_error)
            self.assertTrue(res_auth.guard_ok)
            self.assertIn("4.5", res_auth.text)

            self.assertNotIn("torch", sys.modules)
            self.assertNotIn("numpy", sys.modules)
        finally:
            srv.shutdown()
            srv.server_close()

if __name__ == "__main__":
    unittest.main(verbosity=2)
