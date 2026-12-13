# DRAGON5 & DONJON — Learning Notes and CANDU-6 Refuelling Research

This repository brings together a Chinese-language DRAGON Version 5 learning guide, code walkthroughs, and a DONJON-based computational study of long-cycle CANDU-6 refuelling optimisation.

## Repository contents

- **DRAGON5 user-guide rewrite** — clearer learning notes for selected IGE335 and IGE332 material.
- **Code walkthroughs** — examples and explanations maintained alongside the learning notes.
- **CANDU-6 research** — DONJON setup, experiment records, validation evidence, and structured results.
- **Learning resources** — self-check exercises and supplementary notes.

The detailed tutorials and research documentation are currently written primarily in Chinese. The original repository overview is preserved in [README.zh-CN.md](README.zh-CN.md).

## Research status

**Gate 0–3 computational work completed on 2026-12-06.** The next work is evidence archiving, statistical review, and paper writing; no additional DONJON Gate is currently planned.

| Gate | Scope | Recorded result |
|---|---|---|
| 0 — Metric mapping | Verify the meaning of historical MAX/AVG fields. | They map to DONJON `POWER::GETVAL FORM-CHAN`; `FORM-BUND` is a separate quantity. |
| 1 — Trajectory replay | Replay the Round 3 trajectory across 180 steps / 360 model-days. | 180/180 metric matches and 180/180 full FMAP checkpoint SHA matches. |
| 2 — Matched-parent ablation | 8 parent states × 4 conditions × 6 candidates. | 192 DONJON evaluations; 17 passed the project's joint screening criteria. |
| 3 — Limited-lookahead comparison | Greedy and Beam-2, each with a budget of 240 logical evaluations. | 468 candidates archived and 469 call attempts, including one recovery rerun. Both selected trajectories reached 20/20 jointly feasible main endpoints; the main endpoint was tied. |

## Interpretation and limitations

- The historical PPF / MAX/AVG scalar is verified as **FORM-CHAN**, not CANDU CPPF.
- `FORM-CHAN ≤ 1.3999` and `Keff ≤ 1.0` are screening criteria used in this study. They are **not** plant operating limits, licensing criteria, or nuclear-safety standards.
- The current calculations use fixed LZC conditions. They do not support operating recommendations for a real reactor.
- This repository is a learning and research record, not an official DRAGON or DONJON manual.

## Data and research integrity

The public repository stores code, documentation, structured results, audit records, and checkpoint-hash manifests. Large FMAP binary files remain in local backups. Paper drafts and submission manuscripts are intentionally not stored here.

## Getting started

- [DONJON project overview](DONJON/README.md)
- [Research project summary](DONJON/项目总览.md)
- [Historical experiment index](DONJON/SOMESTUFFS/README.md)

The linked technical documents are currently Chinese-language. Please treat the recorded assumptions, metric definitions, and screening boundaries as part of the result—not as optional context.

## License and source material

This is a personal learning and research repository. The reconstructed learning material is unofficial; the original IGE335 material remains the property of École Polytechnique de Montréal. The repository does not include the original English source manual and is not intended for commercial engineering use.
