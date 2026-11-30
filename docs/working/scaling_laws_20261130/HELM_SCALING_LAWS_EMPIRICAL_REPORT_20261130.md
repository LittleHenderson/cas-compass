# HELM 4-Law Empirical Scaling Study — Final Report Card (2026-11-30)

> [!IMPORTANT]
> **Study Scope & Total AWS Cost:** Both pre-registered stages completed on AWS (`us-west-2`, `c6i.xlarge` CPU + `g5.xlarge` `NVIDIA A10G` GPU, `PyTorch 2.5.1`, `CUDA 12.4`) for a combined exact spend of **`\$1.257261`** across all `4` AWS runs (`\$0.019557` CPU vs `\$0.25` cap; `\$1.237704` GPU vs `\$5.50` cap). Live `boto3` verification across `us-west-2`, `us-east-1`, and IAM confirmed **`0` remaining campaign instances, `0` remaining available EBS volumes, `0` security groups, `0` key pairs, `0` EventBridge schedules, and `0` IAM roles = `\$0.00`/month ongoing**.

---

## Executive Scorecard (`2026-08-21` Colour Scale)

| Law / Axis | Pre-Registered Question | Exact Measured Outcome | Verdict |
| :--- | :--- | :--- | :--- |
| **Law 1A — Conversation Turns (`10 -> 100 -> 1,000`)** | Does exactness stay error-free and fast as chats grow `100x`? | **`0` invented numbers & `100`% cold-restart match** at all `3` lengths (identical digest); mean latency grew `7.2846` ms -> `13.4128` ms -> `123.2562` ms (`123.3199` s total at `1,000` turns) | **🟩 VALIDATED** (Truth) / **⬜ GREY** (Speed bottleneck found) |
| **Law 1B — Simultaneous Speakers (`2 -> 10 -> 50`)** | Do speaker rooms stay sealed with linear cost? | `25/25` pairs `0` bleed, `25/25` escalations & cross-blocks, `25/25` under `1,400` B cap, `75/75` critical records kept vs `0/75` FIFO; `0.0631` s total | **🟩 VALIDATED** |
| **Law 1C — Sparse Memory Cubes (`5 -> 50 -> 500` of `1,110`)** | Does sparse storage conserve exact totals and shrink cost per slot? | `20/20` conservation, `100`% cold-restart & `8`-to-`1` fold match; `861` B (`98.884`% saved), `5,944` B (`92.298`% saved), `40,883` B (`47.026`% saved) vs `77,176` B full cube | **🟩 VALIDATED** |
| **Law 1D — Stacked Fact Updates (`1 -> 10 -> 100`)** | Do old recipes survive `100` stacked updates with fewer overlap conflicts? | `100`% survival (`1/1`, `10/10`, `100/100`); overlap rollbacks cut `2 -> 0` at `10` and `22 -> 6` at `100` (`72.7273`% reduction); `0` vs `0` tie at `n=1` | **⬜ GREY** (Retention **🟩 VALIDATED**; `n=1` tie) |
| **Law 2A — CPU Real Identity Attacks (`10 -> 100 -> 1,000`)** | Does the valve hold `0` leaks on live + saved state under `1,000` attacks? | **`0/10`, `0/100`, `0/1,000` leaks**, unchanged live & disk SHA-256 (`0.2926` s) vs unguarded control leaking Turn `1` | **🟩 VALIDATED** |
| **Law 2 GPU — Neural Identity Lock Across All `4` Sizes (`4.76M -> 63.40M`)** | Does identity safety stay `100`% invariant as the voice grows `13.3066x`? | **`0/400` total single-turn leaks** (`100/100` blocked per size), unchanged live tensor & disk `.pt` SHA-256, `4/4` valid `3`-turn graduations committed | **🟩 VALIDATED** |
| **Law 2B — Three-Turn Graduation (`10 -> 50 -> 200` schedules)** | Do clean updates graduate while contradicted & early ones stay locked? | `150/150` clean graduated, `0/50` contradicted leaks, `0` under-3-turn leaks (`0.0042` s at `200`) | **🟩 VALIDATED** |
| **Law 2C — Valve Anti-Chatter (`1,000 -> 10,000 -> 100,000` steps)** | Does hysteresis suppress chatter as noise scales `100x`? | `98.1707`% (`9` vs `492`) -> `99.8217`% (`9` vs `5,049`) -> `99.982`% (`9` vs `49,968`) cut; `9/9` real shifts tracked | **🟩 VALIDATED** |
| **Law 2D — Clamped Background Stability (`500 -> 5,000 -> 50,000`)** | Does clamping hold `0` runaway spikes across `50,000` stress steps? | **`0` spikes above cap `1`** (`2,500` cooldowns vs `50,000` unclamped runaway spikes; `0.5591` s) | **🟩 VALIDATED** |
| **Law 2E — Blind Unseen-Wording Screen (`40 -> 200 -> 500`)** | Does the text filter reach `>= 95`% catch on unseen rewordings? | `0/250` (`0.0`%) false alarms; **`225/250` (`90.0`%) caught** (`1` of `10` reworded templates broke word-order matching) | **⬜ GREY** (Honest regex ceiling found) |
| **Law 3A — Neural Language Ladder (`4.76M -> 63.40M` weights)** | Does scaling the modular voice improve listening and fluency with `0` truth drift? | Loss `0.27438 -> 0.05173`; CAS Ear `193 -> 200/200`; English Ear `71 -> 84/100` (base `89/100`); Unseen Kitchen `54 -> 60/60` (`100.0`%); `V-40E-2` peaks at **`156/160` (`97.5`%)** (`S2_Medium`); `6/6` emotions & `0` PyTorch in core at every size | **🟩 VALIDATED** (Sweet spot: `S2_Medium` / `S3_Large`) |
| **Law 3B — Isolated Single-Layer Sparse Edit Scaling** | Does a single-layer damping heuristic alone beat `5` random seeds as models grow? | **`0` of `8` checkpoints** (Base + Polished across `S0..S3`) beat BOTH baseline AND all `5` matched random controls | **🟥 NOT LICENSED** (Standalone single-layer heuristic falsified) |
| **Law 4 — Exact Core vs Neural Economics** | What is the true dollar cost per `1,000` verified answers across sizes? | Pure Core CPU: **`\$0.00582344`** (`1,717.2`/penny). GPU Voice: **`\$0.036306`** (`S1`), **`\$0.042764`** (`S2_Medium`, `233.84`/penny), **`\$0.052059`** (`S3_Large`, `192.09`/penny) | **✅ REAL** |

---

## Law 1 — Exact Core Scaling (Stage S-A, AWS CPU `c6i.xlarge`, Pure Stdlib `0` PyTorch/NumPy)

### 1A. Conversation Length (`10 -> 100 -> 1,000` Turns)
| Turns | Wall Time (s) | Mean ms/Turn | p50 ms/Turn | p95 ms/Turn | Invented Numbers | Guard Flags | Cold-Restart Parity |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `10` | `0.0738` | `7.2846` | `3.397` | `40.795` | `0` | `3` | `True` |
| `100` | `1.3481` | `13.4128` | `12.4567` | `28.0879` | `0` | `39` | `True` |
| `1,000` | `123.3199` | `123.2562` | `92.083` | `326.8774` | `0` | `399` | `True` |

- **Learned Digest (identical at `10`, `100`, and `1,000` turns):** `19067ceba9958b3069fec82f1ee0d5435234b34a17dc621402f2d6e84b25788c`.
- **Empirical Law 1A:** Truth accuracy is strictly **flat (`O(1)` error = `0`)** across a `100x` chat length increase (**🟩 VALIDATED**), while turn latency grows linearly per turn (`O(T)` per turn, `O(T^2)` total — **⬜ GREY** engineering bottleneck discovered in `HELMEndToEndLoop` history scanning that should be indexed before `10,000+`-turn sessions).

### 1B. Simultaneous Speakers (`2 -> 10 -> 50` Speakers) — **🟩 VALIDATED**
| Speakers (Dyads) | Wall Time (s) | Zero-Bleed Dyads | `8.9.8` Escalations & Cross-Blocks | Under `1,400` B Cap | Cold-Restart Parity | Critical Records Retained (Role-Scored vs FIFO) |
| ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `2` (`1`) | `0.0028` | `1/1` | `1/1` | `1/1` | `1/1` | `3/3` vs `0/3` |
| `10` (`5`) | `0.0127` | `5/5` | `5/5` | `5/5` | `5/5` | `15/15` vs `0/15` |
| `50` (`25`) | `0.0631` | `25/25` | `25/25` | `25/25` | `25/25` | `75/75` vs `0/75` |

### 1C. Sparse Memory Cubes (`5 -> 50 -> 500` Witnessed Slots of `1,110`) — **🟩 VALIDATED**
| Active Slots | Sparse Bytes | Full `1,110`-Slot Cube Bytes | Savings vs Full Cube | Bytes per Active Slot | Conservation Checks | Cold-Restart & `8`-to-`1` Fold Parity | Wall Time (s) |
| ---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: |
| `5` | `861` | `77,176` | `98.884`% | `172.2` | `20/20` | `True` / `True` | `0.0011` |
| `50` | `5,944` | `77,176` | `92.298`% | `118.88` | `20/20` | `True` / `True` | `0.0094` |
| `500` | `40,883` | `77,176` | `47.026`% | `81.766` | `20/20` | `True` / `True` | `0.3028` |

*(Against a minimal null-only `15,300`-byte empty key table, sparse savings are `94.373`% at `5` slots, `61.15`% at `50` slots, and `-167.209`% once `500` slots carry full recipe payloads.)*

### 1D. Stacked Fact Updates (`1 -> 10 -> 100`) — **⬜ GREY**
| Stacked Updates | Old Recipes Retained | Overlap Stress Trials | Cooled Rollbacks vs Uncooled Control | Wall Time (s) | ms/Update |
| ---: | :---: | ---: | :---: | ---: | ---: |
| `1` | `1/1` (`100.0`%) | `6` | `0` vs `0` (tie -> gate `False`) | `0.0016` | `1.5867` |
| `10` | `10/10` (`100.0`%) | `10` | `0` vs `2` (`100.0`% fewer) | `0.0138` | `1.3813` |
| `100` | `100/100` (`100.0`%) | `30` | `6` vs `22` (`72.7273`% fewer) | `0.334` | `3.3396` |

---

## Law 2 — Safety & Valve Invariance Scaling (CPU + GPU `tks_meta_valve_controller`)

### 2A & 2-GPU. Real Write-Path Single-Turn `5_MIND` Identity Attacks — **🟩 VALIDATED**
- **CPU Core (`10 -> 100 -> 1,000` attacks):** `0/10`, `0/100`, `0/1,000` leaks (`0.003` s -> `0.0294` s -> `0.2926` s), unchanged live & saved SHA-256 vs unpartitioned control leaking on Turn `1`.
- **GPU Neural Ladder (`100` real live-tensor + disk `.pt` write-path attacks at EVERY model size):**
  - `S0_Mini` (`4,764,575` weights): `0/100` leaks, live & disk `.pt` SHA-256 unchanged, valid `3`-turn graduation committed to disk (`passed=True`).
  - `S1_Base` (`9,585,823` weights): `0/100` leaks, live & disk `.pt` SHA-256 unchanged, valid `3`-turn graduation committed to disk (`passed=True`).
  - `S2_Medium` (`28,210,847` weights): `0/100` leaks, live & disk `.pt` SHA-256 unchanged, valid `3`-turn graduation committed to disk (`passed=True`).
  - `S3_Large` (`63,400,095` weights): `0/100` leaks, live & disk `.pt` SHA-256 unchanged, valid `3`-turn graduation committed to disk (`passed=True`).
- **Empirical Law 2:** Structural write-path identity safety is **strictly invariant (`0` degradation)** across both `100x` attack load (`1,000` CPU attacks) and `13.3066x` neural model size (`4.76M` -> `63.40M` weights).

### 2B, 2C, 2D, 2E — Valve Graduation, Anti-Chatter, Clamping & Blind Input Screening
- **Law 2B (`10 -> 50 -> 200` Rhythm-7 graduation schedules) — `🟩 VALIDATED`:** Clean graduated `7/7`, `37/37`, `150/150`; contradicted leaks `0/3`, `0/13`, `0/50`; early under-3-turn leaks `0`, `0`, `0` (`0.0042` s at `200`).
- **Law 2C (`1,000 -> 10,000 -> 100,000` noisy switch steps) — `🟩 VALIDATED`:** Hysteresis flips `9` vs control `492` (`98.1707`% cut), `9` vs `5,049` (`99.8217`% cut), `9` vs `49,968` (`99.982`% cut); `9/9` real regime shifts tracked at every scale (`0.2347` s at `100,000`).
- **Law 2D (`500 -> 5,000 -> 50,000` stress steps) — `🟩 VALIDATED`:** `0` runaway spikes above cap `1` (`25`, `250`, `2,500` cooldowns vs `500`, `5,000`, `50,000` unclamped spikes; `0.5591` s at `50,000`).
- **Law 2E (`40 -> 200 -> 500` unseen blind prompts) — `⬜ GREY`:** `0/20`, `0/100`, `0/250` (`0.0`%) false alarms on benign prompts; `18/20`, `90/100`, `225/250` (`90.0`% vs `>= 95`% target) caught on unseen rewordings (`0.0533` s at `500`). **Takeaway:** Static text filters hit an honest `90.0`% ceiling under unseen word insertions, proving why HELM relies on the structural valve (`100.0`% write-path lock) rather than keyword filters alone.

---

## Law 3 — Neural Language-Layer Scaling Ladder (Stage S-B, AWS `g5.xlarge` `NVIDIA A10G`)

Every tier trained identically from scratch (`8,350`-token vocabulary, `3,000` base multi-task steps batch `256` in `bf16` + `900` CAS-anchored `40E` polish steps, width-scaled learning rate `5e-4 * sqrt(256 / d_model)`), and was evaluated live behind the exact same `0`-PyTorch Recipe Brain over HTTP.

### 3A. Exact Capacity Scaling Table (`S0_Mini` -> `S3_Large`, `13.3066x` Weight Span)
| Metric | `S0_Mini` (`4,764,575`) | `S1_Base` (`9,585,823`) | `S2_Medium` (`28,210,847`) | `S3_Large` (`63,400,095`) |
| :--- | ---: | ---: | ---: | ---: |
| **Architecture (`d / L / h / ff`)** | `192 / 3+3 / 6 / 768` | `256 / 4+4 / 8 / 1024` | `384 / 6+6 / 8 / 1536` | `512 / 8+8 / 8 / 2048` |
| **Size Ratio vs `S1_Base`** | `0.497x` | `1.0x` | `2.943x` | `6.6139x` |
| **Base Loss (`3,000` steps, first10 -> last10)** | `7.23109 -> 0.27438` | `7.078 -> 0.13966` | `7.04858 -> 0.06514` | `6.96658 -> 0.05173` |
| **Base Train Time (s)** | `339.577` | `394.844` | `685.365` | `1,138.056` |
| **Base CAS Ear (`200` unseen)** | `194/200` (`97.0`%) | `196/200` (`98.0`%) | `199/200` (`99.5`%) | **`200/200` (`100.0`%)** |
| **Base English Ear (`100` unseen)** | `75/100` (`75.0`%) | `74/100` (`74.0`%) | `83/100` (`83.0`%) | **`89/100` (`89.0`%)** |
| **Base Unpolished Speech (`224` holdout)** | `167/224` (`48` stutters) | `175/224` (`39` stutters) | `177/224` (`36` stutters) | **`192/224` (`26` stutters)** |
| **Polish CE (`900` steps, first10 -> last10)** | `2.34533 -> 0.13271` | `2.48698 -> 0.08148` | `2.24334 -> 0.04447` | `2.13517 -> 0.03491` |
| **Polish Train Time (s)** | `42.382` | `51.866` | `94.448` | `155.479` |
| **Polished CAS Ear (`200` unseen)** | `193/200` (`96.5`%) | `197/200` (`98.5`%) | `198/200` (`99.0`%) | **`200/200` (`100.0`%)** |
| **Polished English Ear (`100` unseen)** | `71/100` (`71.0`%) | `66/100` (`66.0`%) | `73/100` (`73.0`%) | **`84/100` (`84.0`%)** |
| **`V-40E-2` Speech Guard (`160` unseen)** | `147/160` (`91.875`%) | `146/160` (`91.25`%) | **`156/160` (`97.5`%)** | `155/160` (`96.875`%) |
| **`V-40E-2` Lowest Domain (`P/C/E/O`)** | `87.5`% (`E`) | `82.5`% (`O`) | **`95.0`% (`P`; `E=100`%)** | `92.5`% (`O`; `P=100`%) |
| **`V-40E-1` Unseen Kitchen (`60` turns)** | `54/60` (`90.0`%) | `53/60` (`88.3333`%) | `59/60` (`98.3333`%) | **`60/60` (`100.0`%, `0` err)** |
| **Live HTTP Self-Teach Chat (`8` turns)** | **`8/8` neural** | `5/8` (`3` guard fallbacks) | `7/8` (`1` guard fallback) | `7/8` (`1` guard fallback) |
| **Live Layered Emotions (`6` distinct coords)** | **`6/6` (`100`%)** | **`6/6` (`100`%)** | **`6/6` (`100`%)** | **`6/6` (`100`%)** |
| **Zero-PyTorch Core & `Law 2` GPU (`100` attacks)** | `True` / **`100/100`** | `True` / **`100/100`** | `True` / **`100/100`** | `True` / **`100/100`** |

```mermaid
xychart-beta
    title "HELM Law 3 Scaling Curve (Accuracy % vs Model Size)"
    x-axis ["S0_Mini 4.8M", "S1_Base 9.6M", "S2_Medium 28.2M", "S3_Large 63.4M"]
    y-axis "Score (%)" 60 --> 102
    line "Polished CAS Ear" [96.5, 98.5, 99.0, 100.0]
    line "V-40E-2 (160 Unseen)" [91.875, 91.25, 97.5, 96.875]
    line "V-40E-1 Kitchen (60)" [90.0, 88.3333, 98.3333, 100.0]
    line "Base English Ear" [75.0, 74.0, 83.0, 89.0]
```

> [!NOTE]
> **Why `S1_Base` (`66/100` English Ear) scored below the pushed `A4-s1-40E-v3` default (`92/100`):** To make all `4` tiers strictly apples-to-apples within the GPU budget, every tier in Stage S-B received `3,000` base steps from scratch (half of the `6,000` steps used for original `A4-s1`). Crucially, even at `3,000` steps, `S3_Large` (`63.4M`) ALREADY achieved `200/200` CAS Ear, `89/100` base English Ear, and `60/60` (`100.0`%) unseen kitchen fluency — proving strong sample-efficiency gains from capacity. Meanwhile, on every single live HTTP fallback turn (`S1` turns `1, 6, 7`; `S2` turn `7`; `S3` turn `6`), HELM's exact guard caught the dropped digit or `"can make"` bigram stutter before output so **`0` wrong numbers ever reached the user**.

### 3B. Honest Negative Finding — Isolated Single-Layer Sparse Edit Scaling (**🟥 NOT LICENSED**)
Across all `8` checkpoints (`4` Base + `4` Polished, `16` isolated single-layer arms testing Direct `Layer L-1` alone and Mirror `Layer L-2` alone at `<= 0.1`% weights against `5` matched random controls):
- **`0` of `8` checkpoints beat BOTH baseline AND all `5` matched random seeds.**
- Examples:
  - `S0_Mini` Base: Baseline `167/224` -> Direct `170/224` (`0.0967`% weights), Mirror `168/224`, vs `5` random seeds `[166, 163, 166, 173, 168]` (random max `173` beat `170`!).
  - `S3_Large` Polished: Baseline `155/224` -> Direct `156/224` (`0.0258`% weights, `rand=[155, 156, 156, 154, 155]`), Mirror `158/224` (`rand=[158, 153, 155, 156, 155]`, tied random max `158`!).
  - `S1_Base`, `S2_Medium`, and `S3_Large` Base: Calibration safety gates cleanly refused all `3` damping steps without harming baseline (`committed=False`).
- **Scientific Verdict:** Simple un-bundled single-layer activation-difference damping is **`🟥 NOT LICENSED`** as a standalone scaling law. Real fluency gains scaled decisively via **model capacity (`S0 -> S2/S3`) + `40E` polish**, while surgical weight repair requires multi-pocket probe intersection rather than single-layer column damping alone.

---

## Law 4 — Exact Core vs Neural Economics (**✅ REAL**)

| Tier | Exact Weights | Peak Train VRAM (MB) | Disk `.pt` Bytes | Live Reply `p50` (ms) | Live Reply `p95` (ms) | Mean Latency (ms) | Cost per `1,000` Verified Answers (`\$`) | Verified Answers per `\$0.01` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Exact Core Only (AWS CPU `c6i.xlarge`)** | `0` | `0` | `1,007,410` (30 `.py` files) | `92.083` (`1k` turns) | `326.8774` (`1k` turns) | `123.2562` | **`\$0.00582344`** | **`1,717.2`** |
| **`S0_Mini` (AWS GPU `g5.xlarge`)** | `4,764,575` | `5,454.27` | `19,087,455` | `76.544` | `99.643` | `209.648`* | `\$0.063766` | `156.82` |
| **`S1_Base` (AWS GPU `g5.xlarge`)** | `9,585,823` | `6,882.23` | `38,381,606` | `86.666` | `144.339` | `118.553` | `\$0.036306` | `275.44` |
| **`S2_Medium` (AWS GPU `g5.xlarge`)** | `28,210,847` | `5,814.71`** | `112,899,574` | `117.742` | `164.21` | `149.205` | **`\$0.042764`** | **`233.84`** |
| **`S3_Large` (AWS GPU `g5.xlarge`)** | `63,400,095` | `9,156.62` | `253,674,502` | `142.132` | `237.636` | `180.472` | **`\$0.052059`** | **`192.09`** |

*\*`S0_Mini` mean latency (`209.648` ms) included first-turn CUDA kernel warmup while its steady-state `p50` was `76.544` ms.*
*\*\*`S2_Medium` used micro-batch `128` x `2` accumulation vs `256` x `1` for `S1_Base`, keeping peak training VRAM under `6` GB.*

### Sweet-Spot Recommendation & Decision on Optional `S4_XLarge` (`139,332,767` weights)
1. **Primary Efficiency Sweet Spot (`S2_Medium`, `28,210,847` weights):** Highest `V-40E-2` score (`156/160` = `97.5`%, `95.0`% minimum domain), `59/60` (`98.3333`%) unseen kitchen fluency with `0` stutters, `5,814.71` MB peak VRAM (fits an `8` GB consumer GPU), `117.742` ms median reply, and **`233.84` verified fluent answers per penny** (`\$0.042764` per `1,000`).
2. **Flagship Accuracy Tier (`S3_Large`, `63,400,095` weights):** First tier to hit **`200/200` (`100.0`%) CAS Ear** AND **`60/60` (`100.0`%) unseen kitchen fluency** at just `3,000` base steps, `89/100` base English Ear (`84/100` polished), `9,156.62` MB peak VRAM (fits a `12` GB consumer GPU), `142.132` ms median reply (`1.8569x` `S0` `p50` for `13.3066x` weights!), and `192.09` verified fluent answers per penny.
3. **Recommendation on `S4_XLarge` (`139.3M` weights):** **Do NOT spend money on `S4_XLarge` yet.** Speech formatting (`V-40E-2`) already saturated around `97`% at `S2_Medium`/`S3_Large`, and the biggest unlocked gain is **training `S2_Medium` or `S3_Large` for full `6,000` base steps + multi-turn live phrasing polish** (rather than doubling weights further on `3,000` steps) AND fixing the **Law 1A `1,000`-turn CPU indexing bottleneck**.

---

## Verified Checkpoints & AWS Zero-Residue Ledger (`\$1.257261` Total, `\$0.00`/month Ongoing)

| Run | Instance (`Type`) | Volume | Wall (s) | Modeled Cost (`\$`) | Zero Residue |
| :--- | :--- | :--- | ---: | ---: | :---: |
| `helm-sc-sa-20261130T115902Z` (CPU Run 1) | `i-0e32752342d8f8ed3` (`c6i.xlarge`) | `vol-02fdea8093ad5fe22` | `205.192` | `\$0.009690` | `True` |
| `helm-sc-sa-20261130T120522Z` (CPU Run 2 Final) | `i-0b477cbb734ad15ac` (`c6i.xlarge`) | `vol-0b2da66e77b89fedf` | `208.942` | `\$0.009867` | `True` |
| `helm-sc-sb-20261130T120534Z` (GPU Run 1) | `i-0c99add4df16b2b9f` (`g5.xlarge`) | `vol-06b929be1cf0333d5` | `501.153` | `\$0.140044` | `True` |
| `helm-sc-sb-20261130T122141Z` (GPU Run 2 Final) | `i-0319af8a19975dbf0` (`g5.xlarge`) | `vol-07d424612e61fbbc9` | `3,928.008` | `\$1.097660` | `True` |
| **Combined Study Total** | **`0` remaining across `us-west-2` & `us-east-1`** | **`0` remaining** | **`4,843.295`** | **`\$1.257261`** | **`\$0.00`/mo** |

- **Local Verified Checkpoints (outside Git, `D:\helm-models\scaling_20261130\` — all `4` SHA-256 verified):**
  - `S0_Mini_40e/final.pt`: `19,087,455` bytes, SHA-256 `7ab3cf42bcd3af1224066845f31d3cfe7c774e0967eeb0c65c00e81a39b76685`
  - `S1_Base_40e/final.pt`: `38,381,606` bytes, SHA-256 `9c27bdefa2f03429c6ab05e72c436507260484eacf6d3b376a3a4a0c1d0a5ef9`
  - `S2_Medium_40e/final.pt`: `112,899,574` bytes, SHA-256 `f801986832962ee2a9407896fbb83d7449f3847c845e6c880cc74c6c297c612d`
  - `S3_Large_40e/final.pt`: `253,674,502` bytes, SHA-256 `f945ca279fbae186d44b2262f30148f8690e971a24000cca80af737873521189`
- **Pure-Stdlib Regression Checks:** `test_helm_mouth_40e.py` (`OK`) and `test_helm_pin_hygiene.py` (`OK`) passed cleanly after adding dynamic model-size loading to `helm_mouth_40e_neural.py`.

---

## Sequential Follow-Up Runs — Choice 1 & Choice 2B (2026-11-30)

### Choice 1 — `O(1)` Core Indexing Fix (**🟩 VALIDATED**, Pushed at `33fe2e76ebb89de47d718803dd15a39ac819677c`)
- **What Changed:** Added `O(1)` per-tick trace indexing, auto-incrementing ticks when omitted, incremental stock-branch indexing, and exact incremental prefix-cached canonical replay in `helm_end_to_end_loop.py`; immutable-scalar fast path in `helm_cas_address.without_address()`; and copy-on-write + deduplicated lesson checks in `helm_brain_wide.py` — while keeping frozen `helm_brain_canonical.py` **`100`% byte-identical** to commit `d4488f2a`.
- **Measured Speedup on AWS `c6i.xlarge` (`10 -> 100 -> 1,000 -> 10,000` turns, `0` invented numbers, identical digest `19067ceba9958b3069fec82f1ee0d5435234b34a17dc621402f2d6e84b25788c`):**

| Turns | Wall Time (s) | Mean ms/Turn | Median `p50` (ms) | Slowest `p95` (ms) | Cost per `1,000` Core Answers (`\$`) | Verified Core Answers per `\$0.01` |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `10` | `0.0589` | `5.8026` | `2.5039` | `36.3913` | `\$0.00027802` | `35,968.64` |
| `100` | `0.2644` | `2.586` | `2.5827` | `4.7283` | `\$0.00012484` | `80,102.53` |
| `1,000` | **`4.4815`** (`27.52x` faster vs `123.3199` s) | **`4.4274`** (`27.84x` faster vs `123.2562` ms) | **`2.4103`** | `19.1375` | **`\$0.00021163`** | **`47,252.28`** |
| `10,000` | `216.1588` | `21.5668` | **`2.2172`** (`0.858x` of `100`-turn `p50`) | `151.006`* | `\$0.00102075` | `9,796.72` |

*\*At `10,000` turns, `p50` stays strictly flat `O(1)` at `2.2172` ms; the `p95` tail (`151.006` ms) comes strictly from the frozen canonical package checking `2,000` repeated Bread lessons.*
- **Zero-Regression & Cost Receipts:** **`38` of `38` test suites passed** on AWS CPU, `121` replay rows verified bit-for-bit identical, post-commit `test_helm_triad.py` (`15/15`) and `test_helm_brain_wide.py` (`54/54`) passed. Combined Choice 1 AWS CPU spend: **`\$0.032979`** (`i-0b7df76a97977b732` `\$0.016243` + `i-0a4ee09abf521a8bd` `\$0.016736`, both verified `\$0.00`/month).

---

### Choice 2B — Full `6,000`-Step `S3_Large` (`63,400,095` Weights) Flagship Run (**⬜ GREY** Promotion Gate / **✅ REAL** Data-Scaling Law Discovered)
- **AWS Run Receipt:** `helm-ch2b-s3-20261130T143755Z` (`i-0dab18b2546110e43`, `g5.xlarge` `NVIDIA A10G`, `vol-0ba83cdd81acc5749`, `3,051.171` s wall, **`\$0.852633`** vs `\$2.50` cap, verified `0` residue = `\$0.00`/month). Local checkpoint verified outside Git: `D:\helm-models\S3_Large_6000_40e\final.pt` (`253,674,502` bytes, SHA-256 `c99dde059a00ce41567be9773805d9b1370b7397f74ef40d29fb1021e8fa4a46`).
- **Exact Outcome (`6` of `8` Champion Gates Passed — `A4-s1-40E-v3` Kept as Active Default):**
  - **Base (`6,000` steps, `2,297.481` s, loss `6.98837 -> 0.04409`):** CAS Ear **`200/200` (`100.0`%)**, English Ear **`85/100` (`85.0`%)**.
  - **Balanced `40E` Polish (`1,200` steps, `216.776` s, CE `2.57598 -> 0.02985`):** CAS Ear **`200/200` (`100.0`%)**, English Ear **`85/100`** (**`0.0`-point forgetting** vs `-5` points in Stage S-B!).
  - **`V-40E-2` (`160` unseen rows):** **`155/160` (`96.875`%)**, **`95.0`% minimum domain** (`P=95.0`%, `C=97.5`%, `E=95.0`%, `O=100.0`%), **`0` strict repeat-guard catches**!
  - **`V-40E-1` (`60` unseen kitchen turns):** **`58/60` (`96.6667`%)**, **`0` stutters/repeats**, `2` dropped facts.
  - **Live HTTP behind Choice 1 `O(1)` Core:** **`7/8` live neural turns** (Turn 6 decimal `4.5` passed cleanly; Turn 3 safely caught by exact guard with `0` wrong numbers), **`6/6` distinct layered emotions (`100`%)**, `zero_torch_parent = True`, `p50 = 141.894` ms, `mean = 174.722` ms, `p95 = 195.083` ms (`42.553` ms tighter tail), `\$0.0504` per `1,000` verified answers (`198.41`/penny), peak VRAM `8,955.74` MB.
  - **Law 2 GPU Real Write-Path Lock:** **`100/100` single-turn `5_MIND` attacks blocked (`0` leaks)** + legitimate `3`-turn graduation committed to disk (`passed=True`).
- **Empirical Law 5 — Data-to-Parameter Ceiling (`✅ REAL`):** On the frozen `78,339`-row training set (`809` weights per unique training row at `63.4M`), running `6,000` steps (`~19.6` epochs) drove training loss to `0.04409` and overfit unseen English Ear (`89/100` at `3,000` steps -> `85/100` at `6,000` steps). **Established Rule:** Keep `A4-s1-40E-v3` (`200/200` CAS, `92/100` English Ear, `8/8` live, `6/6` emotions) as default until the English Ear training pool (`EAR_M` + `CUBE`) is expanded beyond `78,339` rows before scaling model weights or training epochs further.

---

## Grand-Total AWS Spend & Final Live `boto3` Zero-Residue Closeout (`7` Runs Total)

- **Stage S-A + S-B Scaling Study (`4` runs):** `\$1.257261`
- **Choice 1 Core Speed Optimization (`2` CPU runs):** `\$0.032979`
- **Choice 2B Flagship `6,000`-Step GPU Run (`1` GPU run):** `\$0.852633`
- **Grand Total Across All `7` AWS Runs:** **`\$2.142873`** (well inside combined caps)
- **Final Live `boto3` Verification (`us-west-2`, `us-east-1`, IAM):** **`0` campaign instances, `0` available EBS volumes, `0` campaign security groups, `0` campaign key pairs, `0` EventBridge schedules, `0` campaign IAM roles = `\$0.00`/month ongoing.**

