# CANDU-6 DONJON Research Archive

- Generated: 2026-12-06T21:57:32+08:00
- Source working directory: `/mnt/e/Programming/Ubuntu22/Version5.0/Donjon`
- Archive script version: `1.1.0`
- Manuscript drafts: **intentionally excluded**
- Original DONJON working files: read-only during archive generation

## Scope

This archive consolidates research scripts, structured experiment ledgers, audit reports, restoration evidence, and a checksummed file inventory for the CANDU-6 refuelling-search project.

**Important: the local archive copy and the GitHub-published tree are not identical.** The manifest records 1,203 files copied into the local timestamped archive. A recursive check of commit `65c616a0195f0561b079f49c7bd4555f6321dbb2` found 923 files under this archive directory on GitHub. Of the 1,203 manifest entries marked `copied`, 287 model/input decks are absent from the GitHub tree (192 `.c2m` and 95 `.x2m`); seven additional archive-management files are present on GitHub but are not listed as copied payloads in the manifest. The absent paths match the repository-level `.gitignore` rules for `data/`, `Candu6.x2m`, `SetBurnup_orig.c2m`, and related inputs.

Those 287 files were copied to the local archive destination according to the manifest; their absence from GitHub does **not** by itself show that the local archive copy is missing. However, the GitHub repository alone is **not** a complete, self-contained DONJON model-input package. The collector includes a broad set of DONJON example decks, so the 287 files must not all be assumed necessary for reproducing this particular study. Before publishing any of them, verify provenance, modification status, and applicable licensing, then include only the confirmed minimal input set.

The GitHub tree does contain the Gate result ledgers, scripts, audit records, and the 840 Gate-1 burn-vector files. Large FMAP binary checkpoints are intentionally not copied into GitHub. Their paths, recorded SHA-256 values, sizes, and existence are retained in `00_管理与清单/checkpoint_registry.json`; exact checkpoint bytes remain on durable local storage. Compressed per-candidate raw stdout/result logs copied: `False`. These omissions limit stand-alone third-party replay from GitHub.

See [远端归档核验_20261206.md](./远端归档核验_20261206.md) for the path-by-path count and the Gate-0 evidence reconciliation.

## Run registry

| Gate | Status | Steps / evaluations | Key evidence |
|---|---|---:|---|
| GATE0 | RECONCILED_WITH_LIMITATION | same-run scalar cross-check; 660 later candidate comparisons | raw output supports the mapping; the standalone audit wrapper stopped during the later 4,560-value BURN-INST dump |
| GATE1 | PASS | 180/180 steps | metric matches 180; exact FMAP SHA matches 180 |
| GATE2 | PASS | 192/192 evaluations | checkpoints 192; burn vectors 192; raw pairs 192 |
| GATE3 | PASS | 20/20 steps; 468 committed candidate rows | 469 invocation attempts; one documented display-rounding-boundary retry; endpoint TIED_ON_PRIMARY_ENDPOINT |

## Folder map

- `00_管理与清单/`: full inventory, run registry, checkpoint register, archive manifest, GitHub instructions
- `01_代码与输入/`: stage runners, replay/audit scripts, and locally archived model/input references; not all input decks are committed to GitHub
- `02_基准与长轨迹/`: Round 2/3 baseline and selected-trajectory result files
- `03_Gate0_指标核验/`: metric-mapping audit evidence, including the incomplete wrapper status and raw stdout
- `04_Gate1_轨迹重放/`: 180-step replay state, summary, and restoration evidence
- `05_Gate2_匹配状态消融/`: matched-parent factorial-ablation state and audit evidence
- `06_Gate3_Beam2对照/`: 20-step Greedy vs Beam-2 pilot, result report, archive audit, and recovery evidence

## Scientific interpretation constraints

1. `FORM-CHAN` is the project-mapped DONJON channel power form factor corresponding to the historical `MAX/AVG` field; it is not automatically CANDU CPPF.
2. The project screening threshold `FORM-CHAN <= 1.3999` and `Keff <= 1.0` are research screens, not plant operating limits, licensing conditions, or nuclear-safety criteria.
3. The current model uses fixed LZC settings; these experiments do not establish dynamic LZC/control validation or real-plant operating recommendations.
4. Gate 3 is a single 20-step pilot: selected-path primary endpoint tied (both 20/20 joint-screen feasible), while the candidate-pool joint-feasible counts were 149/240 Greedy and 177/240 Beam-2. Do not overstate this as statistically established general superiority.
5. A DONJON invocation attempt is not the same as a committed candidate row; preserve the distinction in reporting.
6. Gate 0's original audit JSON remains marked `mapping=unresolved` because its wrapper failed during BURN-INST vector extraction after emitting the scalar outputs. Do not rewrite that historical status as an all-clean run; cite the raw-output reconciliation and later candidate-level cross-check separately.

## Reproduction and data preservation

- Preserve all original `stage7_round3_replay_state`, `stage8_gate2_factorial_state`, `stage9_gate3_beam2_state`, and corresponding backup folders locally.
- Do not edit the historical scripts after archiving. Any future correction should be a new version with a new hash and a documented change note.
- Use `archive_manifest.json` and `file_inventory.csv` to identify local copies and their hashes. A `copy_status=copied` entry means copied to the **local archive destination**, not proof that the file was committed to GitHub.
- The DONJON Version-5 distribution is published under LGPL by Polytechnique Montréal. This does not automatically settle the licensing/provenance of every locally collected example or modified model deck; do not change the repository-wide MIT license or force-add all ignored input files as a shortcut.
- This archive intentionally does not contain manuscript drafts; manuscript work remains separate and must not be committed to this repository.
