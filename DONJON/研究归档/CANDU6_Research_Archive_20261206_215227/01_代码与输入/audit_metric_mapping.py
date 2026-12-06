#!/usr/bin/env python3
"""One-candidate DONJON audit: map parsed MAX/AVG to POWER form-factor fields.

Run from the DONJON root after copying this file next to the verified
stage6_criticality_closed_loop.py. It performs exactly one physical DONJON
candidate evaluation, then restores key input/deck/result/checkpoint files.
"""
from __future__ import annotations
import json, re, sys, traceback, hashlib
from pathlib import Path
from types import SimpleNamespace
import stage6_criticality_closed_loop as s6

ROOT = Path.cwd().resolve()
OUT_JSON = ROOT / "metric_mapping_audit.json"
OUT_LOG = ROOT / "metric_mapping_audit.log"
BACKUP_DIR = ROOT / "metric_mapping_audit_backup"
if OUT_JSON.exists() or OUT_LOG.exists() or BACKUP_DIR.exists():
    raise SystemExit("Refusing to overwrite an existing audit report/log/backup. Move the previous audit artifacts first.")

# The exact selected Round-3 step-1 action (candidate 3), from the archived result.
ACTION = [("L10", 8), ("N14", 8), ("U10", -8), ("U13", 8)]
EXPECTED_BASE_SHA256 = "5def67be80e094c4504e75cb7429dfbd317b954bbc6e9c1565d3d41ab3d7df52"
EXPECTED_KEFF = 0.9968243
EXPECTED_PARSED_MAXAVG = 1.3286

queries = r"""
GREP: POWER :: GETVAL "FORM-CHAN" 1 >>AUD_FC<< ;
ECHO "AUDIT FORM-CHAN: " AUD_FC ;
GREP: POWER :: GETVAL "FORM-BUND" 1 >>AUD_FB<< ;
ECHO "AUDIT FORM-BUND: " AUD_FB ;
GREP: POWER :: GETVAL "PMAX-CHAN" 1 >>AUD_PC<< ;
ECHO "AUDIT PMAX-CHAN: " AUD_PC ;
GREP: POWER :: GETVAL "PMAX-BUND" 1 >>AUD_PB<< ;
ECHO "AUDIT PMAX-BUND: " AUD_PB ;
GREP: POWER :: GETVAL "PTOT" 1 >>AUD_PT<< ;
ECHO "AUDIT PTOT: " AUD_PT ;
"""

# This object is enough to instantiate the verified runner; run_candidate is
# invoked directly, so no search loop, progress file, or candidate pool runs.
args = SimpleNamespace(steps=1, budget=2, seed=20261205, timeout=300,
                       state_dir="__metric_mapping_audit_unused__", fresh=False)
exp = s6.Stage6Experiment(ROOT, args)
EXPECTED_STAGE6_SHA256 = "615998f651f5143cd493e278ab7cf8dd07c93a61c793ac7339dc207be9027edd"
actual_stage6_sha256 = hashlib.sha256(Path(s6.__file__).read_bytes()).hexdigest()
if actual_stage6_sha256 != EXPECTED_STAGE6_SHA256:
    raise SystemExit(f"Stage 6 runner SHA256 mismatch: {actual_stage6_sha256}")
if exp.base_state_sha256 != EXPECTED_BASE_SHA256:
    raise SystemExit(f"Initial FMAP hash mismatch: {exp.base_state_sha256}")
if "FLPOW:" not in exp.constants["MID"]:
    raise SystemExit("Cannot find FLPOW in the pinned MID deck; refusing to run.")

# Backup files touched by run_candidate, including files that may not exist.
touched = [exp.setburn, exp.deck_data, exp.deck_root, exp.result, exp.in_path, exp.out_path]
backups = {}
backup_manifest = {"schema": "metric-mapping-audit-backup-v1", "files": {}}
BACKUP_DIR.mkdir(parents=True, exist_ok=False)
for path in touched:
    if path.exists():
        data = path.read_bytes()
        mode = path.stat().st_mode
        backups[path] = (data, mode)
        backup_path = BACKUP_DIR / path.relative_to(ROOT)
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        backup_path.write_bytes(data)
        backup_path.chmod(mode)
        backup_manifest["files"][str(path.relative_to(ROOT))] = {
            "exists": True, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "backup_copy": str(backup_path.relative_to(ROOT))
        }
    else:
        backups[path] = None
        backup_manifest["files"][str(path.relative_to(ROOT))] = {"exists": False}
(BACKUP_DIR / "manifest.json").write_text(
    json.dumps(backup_manifest, indent=2, ensure_ascii=False), encoding="utf-8")
real_subprocess_run = s6.subprocess.run
captured_stdout = []

def capture_run(*a, **kw):
    cp = real_subprocess_run(*a, **kw)
    captured_stdout.append(cp.stdout or "")
    # DONJON may write ECHO records into Candu6.result rather than stdout.
    if exp.result.is_file():
        captured_stdout.append(exp.result.read_text(encoding="utf-8", errors="replace"))
    return cp

report = {
    "schema": "donjon-maxavg-metric-mapping-audit-v1",
    "initial_state_sha256": exp.base_state_sha256,
    "action": [{"channel": c, "direction": d} for c, d in ACTION],
    "expected_round3_step1_keff": EXPECTED_KEFF,
    "expected_round3_step1_parsed_maxavg": EXPECTED_PARSED_MAXAVG,
    "query_fields": ["FORM-CHAN", "FORM-BUND", "PMAX-CHAN", "PMAX-BUND", "PTOT"],
    "query_variables_declared": ["AUD_FC", "AUD_FB", "AUD_PC", "AUD_PB", "AUD_PT"],
    "returncode": None,
    "keff": None,
    "parsed_maxavg": None,
    "field_values": {},
    "mapping": "unresolved",
    "error": None,
    "recovery_backup_dir": str(BACKUP_DIR),
    "restoration": {},
}

try:
    # Declare all GREP targets in the deck header, before executable statements.
    declarations = "\n".join("REAL %s ;" % name for name in
                                ("AUD_FC", "AUD_FB", "AUD_PC", "AUD_PB", "AUD_PT"))
    if "REAL Keff ;" not in exp.constants["HEAD"]:
        raise RuntimeError("Pinned deck header lacks the expected REAL Keff declaration")
    exp.constants["HEAD"] = exp.constants["HEAD"].replace(
        "REAL Keff ;", "REAL Keff ;\n" + declarations, 1)
    exp.constants["MID"] += queries
    s6.subprocess.run = capture_run
    result = exp.run_candidate(step=1, action=ACTION, parent_checkpoint=None, candidate_id=3)
    report["returncode"] = result["returncode"]
    report["keff"] = result["keff"]
    report["parsed_maxavg"] = result["ppf"]
    report["candidate_checkpoint_sha256"] = result["checkpoint_sha256"]
    report["candidate_checkpoint_bytes"] = result["checkpoint_bytes"]
except Exception as exc:
    report["error"] = repr(exc)
    captured_stdout.append(traceback.format_exc())
finally:
    s6.subprocess.run = real_subprocess_run
    # Restore all touched files byte-for-byte; delete files that were absent.
    for path, saved in backups.items():
        try:
            if saved is None:
                path.unlink(missing_ok=True)
                report["restoration"][str(path)] = "restored-absent"
            else:
                data, mode = saved
                path.write_bytes(data)
                path.chmod(mode)
                actual = path.read_bytes()
                digest_ok = hashlib.sha256(actual).digest() == hashlib.sha256(data).digest()
                report["restoration"][str(path)] = "PASS" if digest_ok else "FAIL"
                if not digest_ok:
                    report["error"] = (report["error"] or "") + f" restoration mismatch: {path}"
        except Exception as exc:
            report["restoration"][str(path)] = f"ERROR: {exc!r}"
            report["error"] = (report["error"] or "") + f" restoration error: {path}: {exc!r}"

# Parse ECHO output captured from stdout and the live Candu6.result before restoration.
raw_parts = captured_stdout[:]
raw = "\n".join(raw_parts)
for key in ("FORM-CHAN", "FORM-BUND", "PMAX-CHAN", "PMAX-BUND", "PTOT"):
    pat = re.compile(r"AUDIT\s+" + re.escape(key) + r"\s*:\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[Ee][-+]?\d+)?)", re.I)
    hits = pat.findall(raw)
    if hits:
        report["field_values"][key] = float(hits[-1])

m = report.get("parsed_maxavg")
fc = report["field_values"].get("FORM-CHAN")
fb = report["field_values"].get("FORM-BUND")
def close(a, b, tol=5e-5):
    return a is not None and b is not None and abs(float(a)-float(b)) <= tol
if close(m, fc) and not close(m, fb):
    report["mapping"] = "MAX/AVG matches FORM-CHAN"
elif close(m, fb) and not close(m, fc):
    report["mapping"] = "MAX/AVG matches FORM-BUND"
elif close(m, fc) and close(m, fb):
    report["mapping"] = "MAX/AVG matches both FORM-CHAN and FORM-BUND (inspect output / equality)"
elif m is not None and (fc is not None or fb is not None):
    report["mapping"] = "MAX/AVG matches neither queried form factor"

report["raw_stdout"] = raw[-20000:]
report["expected_value_comparison"] = {
    "keff_within_5e-6_of_round3_step1": close(report.get("keff"), EXPECTED_KEFF, tol=5e-6),
    "maxavg_within_5e-5_of_round3_step1": close(m, EXPECTED_PARSED_MAXAVG, tol=5e-5),
}
report["all_restoration_pass"] = all(v in ("PASS", "restored-absent") for v in report["restoration"].values())
OUT_JSON.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
OUT_LOG.write_text(raw + "\n\nREPORT\n" + json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
print(json.dumps({k: report[k] for k in ("returncode", "keff", "parsed_maxavg", "field_values", "mapping", "expected_value_comparison", "all_restoration_pass", "error")}, indent=2, ensure_ascii=False))
print(f"Wrote {OUT_JSON.name} and {OUT_LOG.name}")
if report["error"] or not report["all_restoration_pass"]:
    raise SystemExit(2)
if not report["field_values"]:
    raise SystemExit("The DONJON queries produced no parseable audit fields; inspect the saved log.")
