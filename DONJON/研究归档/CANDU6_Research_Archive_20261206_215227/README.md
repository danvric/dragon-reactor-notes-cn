# CANDU-6 DONJON Research Archive

- Generated: 2026-12-06T21:57:32+08:00
- Source working directory: `/mnt/e/Programming/Ubuntu22/Version5.0/Donjon`
- Archive script version: `1.1.0`
- Manuscript drafts: **intentionally excluded**
- Original DONJON working files: read-only during archive generation

## Scope

This archive consolidates reproducibility scripts, model/input references, structured experiment ledgers, audit reports, restoration evidence, and a checksummed file inventory for the CANDU-6 refuelling-search project.

Large FMAP binary checkpoints are intentionally not copied into GitHub. Their paths, recorded SHA-256 values, sizes, and existence are retained in `00_管理与清单/checkpoint_registry.json`. Keep the original state/backup directories on durable local storage. The run-specific archive audits are the evidence that these checkpoint files were verified.

Compressed per-candidate raw stdout/result logs copied: `False`. If omitted, they remain listed in `file_inventory.csv` and are not deleted from the source directory.

## Run registry

| Gate | Status | Steps / evaluations | Key evidence |
|---|---|---:|---|
| GATE1 | PASS | 180/180 steps | metric matches 180; exact FMAP SHA matches 180 |
| GATE2 | PASS | 192/192 evaluations | checkpoints 192; burn vectors 192; raw pairs 192 |
| GATE3 | PASS | 20/20 steps; 468/468 calls | attempts 469; endpoint TIED_ON_PRIMARY_ENDPOINT |

## Folder map

- `00_管理与清单/`: full inventory, run registry, checkpoint register, archive manifest, GitHub instructions
- `01_代码与输入/`: stage runners, replay/audit scripts, and model/input files selected for reproducibility
- `02_基准与长轨迹/`: Round 2/3 baseline and selected-trajectory result files
- `03_Gate0_指标核验/`: metric-mapping audit evidence
- `04_Gate1_轨迹重放/`: 180-step replay state, summary, and restoration evidence
- `05_Gate2_匹配状态消融/`: matched-parent factorial-ablation state and audit evidence
- `06_Gate3_Beam2对照/`: 20-step Greedy vs Beam-2 pilot, result report, archive audit, and recovery evidence
- `07_其他实验记录/`: ancillary experiment artefacts selected by the collector

## Scientific interpretation constraints

1. `FORM-CHAN` is the project-mapped DONJON channel power form factor corresponding to the historical `MAX/AVG` field; it is not automatically CANDU CPPF.
2. The project screening threshold `FORM-CHAN <= 1.3999` and `Keff <= 1.0` are research screens, not plant operating limits, licensing conditions, or nuclear-safety criteria.
3. The current model uses fixed LZC settings; these experiments do not establish dynamic LZC/control validation or real-plant operating recommendations.
4. Gate 3 is a single 20-step pilot: selected-path primary endpoint tied (both 20/20 joint-screen feasible), while the candidate-pool joint-feasible counts were 149/240 Greedy and 177/240 Beam-2. Do not overstate this as statistically established general superiority.
5. A DONJON invocation attempt is not the same as a committed candidate row; preserve the distinction in reporting.

## Reproduction and data preservation

- Preserve all original `stage7_round3_replay_state`, `stage8_gate2_factorial_state`, `stage9_gate3_beam2_state`, and corresponding backup folders locally.
- Do not edit the historical scripts after archiving. Any future correction should be a new version with a new hash and a documented change note.
- Use `archive_manifest.json` and `file_inventory.csv` to identify exactly which files were copied and which were retained only as local artefacts.
- This archive intentionally does not contain manuscript drafts; manuscript work remains separate and must not be committed to this repository.
