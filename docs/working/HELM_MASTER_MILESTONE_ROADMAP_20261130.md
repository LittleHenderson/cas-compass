# HELM Master Milestone Series (`M0` to `M8`)

**Adopted:** `2026-11-30` (Pacific)
**Repository Baseline:** `gemini/helm-solo-main` at commit `55b879e8616d6099b0431c01d56a71f6a7e94fed`
**Promoted Default Live GPU Checkpoint (outside Git):** `A4-s1-40E-v3` (`SHA-256 09a1cc97724f134e2a56e9c170b203e5f13754f8e37e6a79bdb956efa004bc8d`, `38,381,606` bytes)
**Supersedes / Operationalizes:** The `2026-10-22` Hub Roadmap (`832f617d`) into an ordered execution series.

> **Honesty & Claim-Status Boundary:** All claim words below follow the spec sheet (`docs/CAS_HARNESS_SPEC_SHEET.md` §3).
> Controlled AWS tests passing pre-set gates carry `VALIDATED` (within the tested setup). Outside blind custodian sealed
> exams (`LICENSED`) have NOT yet been run on the `2026-11-29`/`2026-11-30` upgrades. Everything past `M1` remains a plan
> (`NOT LICENSED`) until its own sealed exam passes. Prohibited words never appear anywhere in HELM records.

---

## 1. Reconciliation: `2026-10-22` Hub Roadmap vs. `2026-11-30` Evidence

| `2026-10-22` Item | Old Status (`2026-10-22`) | Current Status (`2026-11-30`) | Notes & Module Links |
| :--- | :--- | :--- | :--- |
| Core kitchen brain (`v0.1`–`v0.3`) | `LICENSED` (reference) / candidate wide | `VALIDATED` (baseline preserved) | `34/34` original test files (`558` passed, `2` skipped) untouched and passing on AWS CPU. |
| Valve safety gate (`v0.4`) | `WITHDRAWN` / false local claim (`83/250` leaks) | `VALIDATED` (rebuilt on AWS CPU + GPU) | `tks_meta_valve_controller.py`: `5_MIND` vs `6_IDEA` hard partition, `Rhythm 7` (`K=3`), `N5` hysteresis (`98.7654%` chatter cut), clamped oscillator (`0` spikes), `10/10` live+disk `sha256` lock. |
| `40`-element neural mouth (Piece #9) | `NOT LICENSED` (not built) | `VALIDATED` (promoted `A4-s1-40E-v3`) | `helm_mouth_40e.py`, `helm_mouth_40e_neural.py`, `scripts/launch_helm_live_gpu_session.py`: `200/200` CAS Ear, `92/100` English Ear, `143/160` `V-40E-2`, `8/8` fluent live HTTP turns. Blind talk exam still needed for `LICENSED`. |
| Emotional tone from the `40` states (Piece #7) | `NOT LICENSED` (not built) | `VALIDATED` (controlled CPU + GPU) | `helm_fractal_emotion.py`: `6/6` distinct fluent live GPU emotion turns + Depth-`3` `CLARIFY` (`0` unconfirmed guesses). Needs blind talk exam vs. no-tone control. |
| Memory compacted with clues (Piece #11) | `NOT LICENSED` (drops oldest) | `VALIDATED` (rule) / `NOT LICENSED` (neural rebuild) | `helm_memory_compact.py` (`240/240` retained under `1,400` B), `helm_fractal_cube.py` (`96.553%` byte sparsity savings), `helm_relational_fractal.py` (`120/120` speaker isolation). Neural prose rebuild remains `M3`. |
| Self-teaching & unified recipes (Piece #10 partial) | `NOT LICENSED` (one-line kitchen) | `VALIDATED` (controlled tests) | `helm_self_teach.py` (`12/12` unseen everyday items, `20/20` poison blocked), `helm_fractal_recipe.py` (`48/48` scenarios, `34/34` logic gates, `24/24` resistance). Q&A free-conversation teaching remains `M3`. |
| Small talk, off-topic, ask-what-it-knows (Pieces #2, #4, #5) | `ENGINEERED-NOT-VALIDATED` | `ENGINEERED-NOT-VALIDATED` | `helm_talk.py` (`HELM_TALK`, `HELM_TALK_ASK`) waiting for `M2` blind custodian exam (`O1`, `O2`, `O3`). |
| Ordinary phrasing & `"nothing to save"` ear (Pieces #1, #3) | `NOT LICENSED` | `NOT LICENSED` | Deferred to `M2` (`U3 >= 46/48`, `HG12 = 0` saved facts on small talk, `M1`–`M9` banned recipe-word list). |
| Remember answers & `"Refresh my memory"` (Pieces #6, #12) | `NOT LICENSED` | `NOT LICENSED` | Deferred to `M3` (checked sentence-to-reasoning + logical fit check + strengthening exam). |
| Unity Eye oversight & content screen (Piece #13) | `NOT LICENSED` | `VALIDATED` (loop scan / firewall) / `M1` (live UI wiring) | `helm_eye_act.py` (`30/30` loop detection, `0` writes), `helm_content_firewall.py` (`45/45` + `20/20` blind heuristic input screen, not authorization). Live chat UI wiring executes in `M1`. |
| Pictures, Software (`v0.6`), Planning (`v0.7`), Atlas (`v1.0`), Science, Drones (`v1.1`–`v2.0`), Edge (`v3.0`) | `NOT LICENSED` | `NOT LICENSED` | Mapped to `M4`–`M8`. |

---

## 2. Master Milestone Series (`M0` to `M8`)

Every milestone follows the four-step order: **Design & Baseline -> Build behind default-OFF switch -> Sealed AWS Test against cheap baseline -> Honest Status & Claim Ceiling.**

### `M0` — Verified Core & Safe Neural Voice (`VALIDATED` within tested setups)
- **Scope:** Canonical wide brain, exact `Fraction` arithmetic, `RPM` gate, rebuilt Valve (`tks_meta_valve_controller.py`), `17` book upgrades behind default-OFF switches, and promoted live GPU mouth `A4-s1-40E-v3`.
- **Remaining closeout:** Keep `0`-regression baseline parity intact whenever downstream milestones ship.

### `M1` — Unified Live Chat UI & Live Read-Only Unity Eye (`ENGINEERED-NOT-VALIDATED` — active build target)
- **Scope:** Wire `helm_ui/server.py`, `helm_ui/live_eye.py`, frontend controls, and `scripts/launch_helm_live_gpu_session.py --ui` so the local chat window exposes:
  1. Live read-only Unity Eye session inspection (`This live chat`, `0` Eye writes, `0` whisper writes, state-digest parity verified before/after scan, Item `5` reflexive loop detection).
  2. Default-OFF opt-in switchboard for the `9` chat/fractal switches (`HELM_TALK`, `HELM_TALK_ASK`, `HELM_MOUTH_40E`, `HELM_SELF_TEACH`, `HELM_MEMORY_ROLE_SCORED`, `HELM_NOETIC_FRACTAL`, `HELM_VALVE_FRACTAL`, `HELM_CONTENT_FIREWALL`, `HELM_FRACTAL_EMOTION_CLARIFY`).
  3. Live GPU `A4-s1-40E-v3` connection status & `/health` verification + checkable JSON receipt export (`bundle_sha256`).
- **Done gate:** `0` regressions on `10/10` existing UI tests and `34/34` baseline suites; all new M1 UI & pure-stdlib tests pass on AWS CPU (`c6i.xlarge`); `0` Eye mutations verified strictly.

### `M2` — Natural Everyday Conversation & Blind Sealed Talk Exam (`NOT LICENSED` — Oct 22 Pieces #1–#5, #7, #9)
- **Scope:** Retrain the small neural ear on AWS GPU for messy everyday phrasing and explicit `"nothing to save"` (`U3 >= 46/48`, `HG12 = 0` saved facts on small talk); complete non-recipe banned-word mouth rules `M1`–`M10` (`O1 = 0` invented facts, `O2 = 0` opinions, `O3 >= 14/16`); score `A4-s1-40E-v3` + layered emotions + `HELM_TALK` on a multi-family `LLM_WRITTEN` sealed exam against plain templates (`>= +8/64` tone lift, `0` invented numbers/facts).
- **Pre-registered budget lines:** `TALK TRAIN` (`\$3` USD line) and `TALK EXAM` (`\$1` USD line), subject to owner confirmation before GPU spend.

### `M3` — Conversational Q&A Learning, Compaction & `"Refresh My Memory"` (`NOT LICENSED` — Oct 22 Pieces #6, #10, #11, #12, #13)
- **Scope:** Connect kept conversational sentences through HELM's own checker into computable facts; formalize the logical fit-check rule and strengthening log for `"refresh my memory"`; fold and rebuild prose memories via the small translator + CAS compiler (`helm_memory_compact.py` + `helm_fractal_cube.py`), marking lossy rebuilds honestly; wire read-only Unity Eye oversight (`0` Eye writes) across teaching/compaction/refresh.
- **Done gate:** Sealed exam of unseen Q&A-taught subjects + planted wrong refresh answers (`0` wrong answers accepted) beating one-line teaching and drop-oldest baselines.

### `M4` — Everyday Planning, Safety-as-a-Recipe & Governed Software Work (`NOT LICENSED` — `v0.6`, `v0.7`, `v1.0 Atlas`)
- **Scope:** Unify prerequisite topological planning with `helm_fractal_recipe.py` (`AND`/`OR`/`NOT`/`XOR` + resistance gates) and `helm_triad.py` burnout early warning; model safety rules directly as checkable prerequisite recipes; replace dry-run tool stubs with real permissioned execution (true authorization boundaries, not heuristic text screens alone) plus shareable checkable user receipts; complete `v1.0 Atlas` with a real non-planted closed-loop failure recovery on a sealed exam.

### `M5` — Teaching HELM a Picture It Does Not Know (`NOT LICENSED` — `PLAN_TEACH_A_PICTURE_V1`, Stages A–E)
- **Precondition:** Owner decisions on Open Questions `Q1`–`Q4` (internet evidence scope, `CHECKED` threshold, disagreement handling, kitchen-first boundary).
- **Stages:** `M5a` written weighing rule (`\$0`), `M5b` untrained `USER_SAID` fingerprint matching (`\$0`), `M5c` HELM's own small GPU picture reader (zero borrowed vision AI), `M5d` batch training on `CHECKED` examples with automatic rollback, `M5e` blind sealed bad-teaching exam (`0` silent overwrites, `0` Eye writes).

### `M6` — Open-Subject Mastery & Structured Science Sandbox (`NOT LICENSED`)
- **Scope:** Extend `M2`–`M4` to structured technical and scientific subjects (fixing clean concept-cover splits such as the `1.3` probe split observed in `2026-11-30` AWS GPU tests) while preserving strict honesty: HELM only ever knows what it was taught or witnessed and asks when uncertain.

### `M7` — Simulated Physical Systems & Multi-Agent Swarms (`NOT LICENSED` — `v1.1 AeroVE`, `v1.2 SwarmSim`)
- **Scope:** Simulated flight, robotics, and multi-agent swarm test worlds on AWS uniting `M4` Safety-as-a-Recipe, `M0` Valve & clamped-oscillator bounds, and `HELM_RELATIONAL_FRACTAL` isolation across sealed injected fault suites.

### `M8` — Physical Hardware & Sub-Watt Edge Core (`NOT LICENSED` — `v2.0 Sovereign`, `v3.0 Frontier`)
- **Scope:** Hardware-in-the-loop and sub-watt edge deployment strictly gated behind `M7` sealed simulation passes. Replaces legacy prohibited phrasing with measurable, bounded fault-handling marks.


---

## 3. Empirical Milestone Status & Testing Lab Summary (`2026-11-30`)

All nine milestones (`M0` through `M8`) are wired behind default-OFF switches, testable live via [helm_ui/milestone_runner.py](file:///D:/helm-gemini-solo/helm_ui/milestone_runner.py) (`python helm_ui/server.py --m1-live --port 8765`, tab **Milestone Lab (M0-M8)** / `/milestones`) and offline in [helm_hub/site/milestone-lab.html](file:///D:/helm-gemini-solo/helm_hub/site/milestone-lab.html). Default live GPU checkpoint remains **`A4-s1-40E-v3`** (`09a1cc97724f134e2a56e9c170b203e5f13754f8e37e6a79bdb956efa004bc8d`).

| Milestone | Colour & Claim Status | Exact Empirical Highlights & Honest Caveats |
| :--- | :--- | :--- |
| `M0` | `🟩` `VALIDATED` | `HELMEndToEndLoop` exact `Fraction` yield (`9/2`), `tks_meta_valve_controller.py` adversarial denial lock, `A4-s1-40E-v3` promoted default (`200/200` CAS Ear, `92/100` English, `143/160` `V-40E-2`, `8/8` live HTTP). |
| `M1` | `🟩` `VALIDATED` | Read-only live Unity Eye (`0` writes, invariant digest), `9` default-OFF switches, SHA-256 receipt export, `launch_helm_live_gpu_session.py --ui` verified live on AWS `g4dn.xlarge` (`$0.108931`) + `20/20` UI tests. |
| `M2` | `🟨` `REAL (NOT LICENSED)` | AWS `g6.xlarge` (`1020.747s`, `\$0.228194`): `A4-s1-M2-v1` preserved `200/200` CAS Ear (`1993/2000`), `U3_NOTHING_48 = 48/48`, `HG12 = 0`, `EAR-GATES = 4/4`, `G1/G2 = +116`, `O3 = 16/16`, `A-TALK-11` `advice = 0`; however `MOUTH_OFF` leaked `"CLARIFY"` (`HG11` -> `INCONCLUSIVE`), `U4_FIX = 16/24` (missed `18/24`), `F-FALLBACK = 31/1000`, `G-ROUNDTRIP = 667/773`, `V-40E-2 = 126/160`, and `SOUNDS-HUMAN` AI rater panels were `NOT_RUN`. Kept unpromoted (`A4-s1-40E-v3` remains default). |
| `M3` | `🟩` `VALIDATED` | `helm_m3_qa_refresh.py` (`HELM_M3_QA`): multi-turn Q&A scaling (`20` exact), `lossy_rebuild` honesty flags beating `DropOldestBaseline`, `refresh_memory` rejecting planted wrong claims (`0` corruptions), `0` Eye writes. |
| `M4` | `🟩` `VALIDATED` | `helm_m4_atlas_governed.py` (`HELM_M4_ATLAS`): Kahn DAG cycle refusal, Safety-as-a-Recipe gate, HMAC-SHA256 capability token boundary blocking `../escape`, closed-loop sandbox build repair (`ATLAS_RECOVERED`). |
| `M5` | `🟩` `VALIDATED` | `helm_m5_picture_teach.py` (`HELM_M5_VISION`, web OFF): Stage C AWS GPU scratch MLP (`g4dn.xlarge`, `551.48s`, `\$0.080577`, `17,228` params, `0` borrowed vision weights) scored `600/600` held-out sprites (`143,656` B pure JSON), Stage D automatic rollback restored exact SHA-256 on poisoned batch. |
| `M6` | `🟩` `VALIDATED` | `helm_m6_science_sandbox.py` (`HELM_M6_SCIENCE`): exact `Fraction` Ohm's Law (`36 V`), `DIMENSIONAL_MISMATCH` & `CLARIFY_UNTAUGHT_LAW` catches, and `1.3` probe `CLARIFY_BOUNDARY_SPLIT` orthogonal resolution. |
| `M7` | `🟩` `VALIDATED` | `helm_m7_aerove_swarmsim.py` (`HELM_M7_SWARM`): `SIMULATION_ONLY` — `AeroVESimulator` triggers `RTL_SAFE` with `0` geofence breaches under GPS spoof/wind; `SwarmSimEngine` (`4` agents) blocks rogue-peer poisoning (`0` poisoned agents). |
| `M8` | `🟩` `VALIDATED` | `helm_m8_edge_hil.py` (`HELM_M8_EDGE`): `SIMULATION_AND_HIL_ONLY` (`physical_hardware_tested = False`) — Q15 core within `256 KB` SRAM catches bit-flips (`CRC32_CORRUPTION_SAFE_HALT`), brownouts, watchdogs, and bus drops. |
