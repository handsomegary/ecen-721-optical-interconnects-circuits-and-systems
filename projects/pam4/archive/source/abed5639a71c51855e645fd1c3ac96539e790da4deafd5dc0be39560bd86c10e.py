#!/usr/bin/env python3
"""Summarize missing and measured Phase-A cases; never declares project pass."""
import argparse
import json
from pathlib import Path
import statistics
import admit
import readback_guard


def summarize(plan, root, plan_sha256=None, admission_path=None):
    reports, missing, invalid = {}, [], {}
    for c in plan['cases']:
        path = root / c['case_id'] / 'measurements.json'
        if not path.exists():
            missing.append(c['case_id']); continue
        try:
            d = readback_guard.verify_run(root / c['case_id'], expected_case=c,
                expected_plan_sha256=plan_sha256, admission_path=admission_path)
        except (ValueError, KeyError, TypeError, OSError, OverflowError) as error:
            invalid[c['case_id']] = str(error)
            continue
        reports[c['case_id']] = d
    noise = {}
    for delta in (-.5, 0., .5):
        chosen = [d for d in reports.values() if d['case']['kind'] == 'pam4_noise' and d['case']['delta_ui'] == delta]
        by_seed = {d['case']['noise_seed']: d for d in chosen}
        points = {}
        for point in ('primary', 'secondary'):
            values = [d['results'][point]['metrics']['ideal7bit_ADC_then_FFE']['symbol_errors'] for d in chosen]
            paired = []
            for seed, d in sorted(by_seed.items()):
                ref = next((r for r in reports.values() if r['case']['kind'] == 'pam4_noise' and
                            r['case']['delta_ui'] == 0 and r['case']['noise_seed'] == seed), None)
                if ref:
                    paired.append({'seed': seed, 'delta_symbol_errors':
                        d['results'][point]['metrics']['ideal7bit_ADC_then_FFE']['symbol_errors'] -
                        ref['results'][point]['metrics']['ideal7bit_ADC_then_FFE']['symbol_errors']})
            points[point] = {'seed_count': len(values), 'observed_errors_min_max': [min(values), max(values)] if values else None,
                             'mean_errors': statistics.mean(values) if values else None, 'per_seed_paired_delta': paired,
                             'units': 'symbol errors per2032 scored symbols',
                             'complete_predeclared_20_seed_set': set(by_seed) == set(range(1001, 1021))}
        noise[str(delta)] = points
    return {'measurement_status': 'complete_characterization' if not missing and not invalid else 'INCOMPLETE_NOT_A_PASS',
            'measured_cases': len(reports), 'planned_cases': len(plan['cases']), 'missing_case_ids': missing,
            'invalid_case_reasons': invalid,
            'integrity_scope': 'Retained runner-attested inputs/provenance, measured counts, actual compact CSVs and raw inventory/retirement receipts; not execution cryptographic proof.',
            'paired_noise_ranges': noise, 'course_pass': None, 'physical_PN_compensation_pass': None,
            'final_independent_holdout_tested': False,
            'limitations': ['PhaseAcharacterization only; no physical compensator.',
                           'Seed ranges are not confidence intervals or a target-BER proof.',
                           'Incomplete/unmeasured cases are never counted as passing.']}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--plan', required=True); p.add_argument('--run-root', required=True); p.add_argument('--output', required=True)
    p.add_argument('--admission', help='Optional exact admission manifest metadata binding; no model/source contents read')
    a = p.parse_args(); target = Path(a.output)
    with target.open('x', encoding='utf-8') as f:
        json.dump(summarize(json.loads(Path(a.plan).read_text()), Path(a.run_root),
                  admit.sha256_file(a.plan), a.admission), f, indent=2, allow_nan=False); f.write('\n')
