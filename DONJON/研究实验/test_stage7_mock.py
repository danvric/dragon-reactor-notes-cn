#!/usr/bin/env python3
"""Mock end-to-end / interruption regression test for Stage 7; never runs DONJON."""
from __future__ import annotations
import csv
import hashlib
import json
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np

import stage7_expanded_pool_search as s7
s6 = s7.s6


def blob_sha(data: bytes) -> str:
    return hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()


def main():
    with tempfile.TemporaryDirectory(prefix='stage7-mock-') as td:
        root = Path(td)
        (root/'data/Candu6_proc').mkdir(parents=True)
        (root/'Linux_x86_64').mkdir()
        (root/'换料闭环').mkdir()
        channels = []
        for letter in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
            for i in range(100):
                channels.append(f'{letter}{i:02d}')
                if len(channels) == 380:
                    break
            if len(channels) == 380:
                break
        (root/'channels_list.txt').write_text('\n'.join(channels), encoding='utf-8')

        values = np.asarray([100.0 + c*0.7 + a*2.0 + ((c*a) % 17)*0.01
                             for c in range(380) for a in range(12)], dtype=float)
        base_text = 'INST-BVAL\n' + '\n'.join(' '.join(f'{x:.5f}' for x in values[i:i+8])
                                                 for i in range(0, len(values), 8)) + '\nBUNDLE-POW\n0\n'
        base_bytes = base_text.encode()
        (root/'SetBurnup_orig.c2m').write_bytes(base_bytes)
        (root/'data/Candu6_proc/SetBurnup.c2m').write_bytes(b'protected-setburn')
        (root/'data/Candu6.x2m').write_bytes(b'protected-data-deck')
        (root/'Candu6.x2m').write_bytes(b'protected-root-deck')
        (root/'Linux_x86_64/Candu6.result').write_bytes(b'protected-result')
        (root/'rdonjon').write_text('mock', encoding='utf-8')

        head = 'PROCEDURE assertS ;\nLINKED_LIST GEOM MATEX FMAP ;\nMODULE TINST: ;\n'
        mid = 'LINKED_LIST CPOREFL ;\nFLUX := FLUD: SYSTEM TRACK :: EDIT 0 ;\nPOWER NEWFLUX := FLPOW: FMAP FLUX TRACK MATEX :: EDIT 2 ;\n'
        tail = 'GREP: FLUX :: GETVAL "K-EFFECTIVE" 1 >>Keff<< ;\nEND: ;\nQUIT .\n'
        source = f'''MEAN = {[100.0]*20!r}\nSCALE = {[100.0]*20!r}\nCOEF_K = {[0.001]*20!r}\nCOEF_P = {[0.001]*20!r}\nB = [0.99, 1.3]\nHEAD = {head!r}\nMID = {mid!r}\nTAIL = {tail!r}\n'''.encode()
        (root/'换料闭环/ai_loop16.py').write_bytes(source)
        s6.EXPECTED_V16_BLOB_SHA1 = blob_sha(source)

        csv_path = root/'换料闭环/ai_loop16_v16.csv'
        with csv_path.open('w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow(['Step','Day','k','PrevK','Real_Keff','Real_PPF'])
            for step in range(1,181):
                w.writerow([step,step*2,4,4,0.996+step*0.00002,1.33+(step%5)*0.01])
        s6.EXPECTED_V16_CSV_BLOB_SHA1 = blob_sha(csv_path.read_bytes())
        s6.EXPECTED_BASE_STATE_SHA256 = hashlib.sha256(base_bytes).hexdigest()

        args = SimpleNamespace(steps=2, budget=12, seed=7, timeout=30, state_dir='state',
                               fresh=False, self_test_only=False, report_only=False, dry_run=False)
        exp = s7.Stage7Experiment(root, args)
        protected_before = {p: p.read_bytes() for p in [exp.setburn, exp.deck_data, exp.deck_root, exp.result]}
        calls = []
        step2_parent_inputs = []

        def fake_run_impl(call_number, fail=False):
            deck = (root/'data/Candu6.x2m').read_text(encoding='utf-8')
            m = re.search(r"SEQ_BINARY FMSCPTO :: FILE '([^']+)'", deck)
            assert m, 'missing output sequence declaration'
            out_path = Path(m.group(1))
            if fail:
                return SimpleNamespace(returncode=5, stdout='mock forced failure')
            out_path.write_bytes(b'FMAP-MOCK-' + str(call_number).encode())
            keff = 0.9990 + call_number*0.000001
            ppf = 1.3500 + (call_number%3)*0.001
            new_burn = values + call_number*0.1
            lines = [f'K-EFFECTIVE: {keff:.7f}', f'MAX/AVG = {ppf:.4f}']
            lines.extend(f'> | BVB {i} {new_burn[i-1]:.5f}' for i in range(1, s6.NTOT+1))
            (root/'Linux_x86_64/Candu6.result').write_text('\n'.join(lines), encoding='utf-8')
            return SimpleNamespace(returncode=0, stdout='mock DONJON completed')

        def fail_once_run(cmd, cwd, stdout, stderr, text, errors, timeout, check):
            calls.append(cmd)
            if (root/'FMSCPTI').exists():
                step2_parent_inputs.append((root/'FMSCPTI').read_bytes())
            return fake_run_impl(len(calls), fail=(len(calls) == 17))

        with patch.object(s6.subprocess, 'run', side_effect=fail_once_run):
            try:
                exp.run()
                raise AssertionError('forced step-2 failure did not propagate')
            except RuntimeError as exc:
                assert 'DONJON step 2 candidate 5 exit=5' in str(exc), str(exc)
        partial = json.loads((root/'state/progress.json').read_text())
        assert partial['completed_steps'] == 1, partial['completed_steps']
        assert len(partial['steps_data'][0]['candidate_rows']) == 12
        interrupted_cache = root/'state/step_002_candidate_cache'
        assert all((interrupted_cache/f'candidate_{i:02d}.json').is_file() for i in range(1,5))
        assert not (interrupted_cache/'candidate_05.json').exists()
        assert not (root/'FMSCPTI').exists() and not (root/'FMSCPTO').exists()
        assert all(p.read_bytes() == b for p,b in protected_before.items()), 'protected files not restored after interruption'

        resumed_calls = []
        resumed_parent_inputs = []
        def resume_run(cmd, cwd, stdout, stderr, text, errors, timeout, check):
            resumed_calls.append(cmd)
            if (root/'FMSCPTI').exists():
                resumed_parent_inputs.append((root/'FMSCPTI').read_bytes())
            return fake_run_impl(100 + len(resumed_calls), fail=False)
        with patch.object(s6.subprocess, 'run', side_effect=resume_run):
            exp.run()
        assert len(calls) == 17 and len(resumed_calls) == 8
        assert len(resumed_parent_inputs) == 8
        assert len(set(resumed_parent_inputs)) == 1, 'resumed candidates did not share one parent FMAP checkpoint'
        assert all(p.read_bytes() == b for p,b in protected_before.items()), 'protected files not restored after resume'
        assert not (root/'FMSCPTI').exists() and not (root/'FMSCPTO').exists()
        report = json.loads((root/'stage7_round3_results.json').read_text())
        assert report['completed_steps'] == 2
        assert sum(len(s['candidate_rows']) for s in report['steps_data']) == 24
        assert report['donjon_invocation_attempts'] == 25, report.get('donjon_invocation_attempts')
        assert not (root/'state/step_001_candidate_cache').exists()
        assert not (root/'state/step_002_candidate_cache').exists()
        assert report['summary']['paired_core_vs_wide']['core_joint_candidate_total'] >= 0
        assert (root/'state/fmap_step_002.bin').is_file()
        print('MOCK END-TO-END PASS: 6+6 candidates/step; interrupted at step 2 candidate 5; resumed only candidates 5-12 (8 calls), reused four committed results; same parent FMAP; invocation counter, cleanup and protected-file restore verified.')

if __name__ == '__main__':
    main()
