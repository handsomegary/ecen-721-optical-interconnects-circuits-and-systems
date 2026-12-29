"""Explicitly authorized full TT scoring of evidence-bound near-pass candidates.

The old campaign and its local interlock remain immutable. A hash-checked,
verbatim extraction of its pure measurement/scoring body supplies this NEW
full evaluator. No local success receipt is invented and no deployed function
or global is patched. File/job/model provenance still belongs to the runner.
"""

import ast
import hashlib
import importlib.util
import math
import os
from pathlib import Path
import re


SOURCE_SCORING_SHA256 = '3ebf20d699e4e3c9c0c3320b820553f3edcba7fb2eaaeeb1a2a6d71a24b9e866'
SOURCE_MANIFEST_SHA256 = '2cf0532f5960c5bfd19082fb72cd35778552814b2ce48f55cfc1bfe06912739b'
SOURCE_PACKAGE = Path(os.environ.get('PAM4_SAR7_THREE_DAY_PACKAGE',
    Path(__file__).resolve().parent.parent / 'PAM4_SAR7_THREE_DAY_TT_20261118')).resolve()
RECEIPT_KEYS = frozenset({'candidate_id', 'portable_deck_sha256', 'phase', 'scoring',
                         'build_manifest_sha256', 'tran_sha256'})
NUMERICAL_FIELDS = ('decision_rail_levels_V', 'counts', 'codes', 'raw_decisions',
                    'common_mode_records', 'physical_read_windows', 'local_reset_records')


def _need(ok, message):
    if not ok:
        raise ValueError(message)


def _sha(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _source():
    """Load only the exact reviewed pure scorer; every call rechecks its bytes."""
    path, manifest = SOURCE_PACKAGE / 'campaign_scoring.py', SOURCE_PACKAGE / 'SHA256SUMS.txt'
    _need(path.is_file() and not path.is_symlink() and path.resolve() == path
          and manifest.is_file() and not manifest.is_symlink() and manifest.resolve() == manifest,
          'Use the real immutable original campaign scoring dependency')
    raw = path.read_bytes()
    _need(hashlib.sha256(raw).hexdigest() == SOURCE_SCORING_SHA256
          and hashlib.sha256(manifest.read_bytes()).hexdigest() == SOURCE_MANIFEST_SHA256,
          'Original campaign scoring/manifest pin differs')
    spec = importlib.util.spec_from_file_location('_sar7_near_frozen_scoring', path)
    module = importlib.util.module_from_spec(spec)
    exec(compile(raw, str(path), 'exec'), module.__dict__)
    return module, raw.decode('utf-8')


def required_nodes():
    return _source()[0].required_nodes()


def _pure_full(source, text):
    """Extract original statements without changing any numerical/gate logic."""
    tree = ast.parse(text)
    original = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                    and node.name == 'characterize')
    _need(len(original.body) >= 5 and isinstance(original.body[0], ast.Expr)
          and isinstance(original.body[1], ast.Expr) and isinstance(original.body[2], ast.If)
          and isinstance(original.body[3], ast.Assign)
          and ast.get_source_segment(text, original.body[3]) == "n = 10 if mode == 'local' else 12",
          'Unexpected frozen scorer/interlock boundary')
    # Verbatim lines115..200 in the pinned source. The old authorization
    # preamble is not part of this new independently authorized evaluator.
    lines = text.splitlines(keepends=True)
    body = ''.join(lines[original.body[3].lineno - 1:original.end_lineno])
    function_text = "def _full_measurement(values, wave, score):\n    mode = 'full'\n" + body
    namespace = dict(source.__dict__)
    exec(compile(function_text, '<hash-bound-pure-full-scoring>', 'exec'), namespace)
    return namespace['_full_measurement'], hashlib.sha256(body.encode('utf-8')).hexdigest()


def score_full(values, wave, score):
    """Apply the exact original full12-code84-bit TT gate, with no local claim."""
    source, text = _source()
    evaluate, body_sha = _pure_full(source, text)
    result = evaluate(values, wave, score)
    # The extracted return historically asserted that the old interlock ran.
    # Correct that non-numerical claim explicitly; no gate/check is changed.
    result['local_interlock_verified'] = False
    result['evaluation_authority'] = '20261121_explicit_near_pass_full_TT_authorization'
    result['scoring_source_sha256'] = SOURCE_SCORING_SHA256
    result['scoring_body_sha256'] = body_sha
    return result


def _binding(receipt, index, portable_sha, manifest_sha):
    _need(type(index) is int and index >= 0 and _sha(portable_sha) and _sha(manifest_sha),
          'Invalid expected candidate/build/manifest binding')
    _need(type(receipt) is dict and set(receipt) == RECEIPT_KEYS,
          'Unexpected original local receipt fields')
    _need(type(receipt['candidate_id']) is int and receipt['candidate_id'] == index
          and receipt['portable_deck_sha256'] == portable_sha and receipt['phase'] == 'local'
          and receipt['build_manifest_sha256'] == manifest_sha and _sha(receipt['tran_sha256']),
          'Local candidate/build/manifest/RAW receipt binding differs')


def _local_evidence(result, source):
    """Validate all numerical evidence and recompute historical local checks.

    Scientific failures are legitimate evidence. Malformed/inconsistent rows,
    counts or gate flags raise instead of silently qualifying a candidate.
    """
    _need(type(result) is dict and result.get('schema') == source.SCHEMA
          and result.get('mode') == 'local', 'Wrong original local scoring schema')
    rails = result.get('decision_rail_levels_V')
    _need(type(rails) is list and len(rails) == 2 and all(_number(v) for v in rails)
          and 0 < rails[0] < rails[1] and rails[0] * 4 == rails[1], 'Wrong original20/80 rail evidence')
    low, high = rails
    collections = [result.get(key) for key in ('codes', 'raw_decisions', 'common_mode_records',
                                               'physical_read_windows', 'local_reset_records')]
    _need(all(type(rows) is list and len(rows) == 10 for rows in collections),
          'Original local result needs all ten code/raw/CM/window/reset records')
    codes, raw, cms, windows, resets = collections
    errors, resolved, cmp_count, reg_count, agreement = [], 0, 0, 0, 0
    valid_cm, valid_window, valid_reset = [], [], []
    for i, (word, bits, cm, window, reset) in enumerate(zip(*collections, strict=True)):
        _need(all(type(row) is dict and type(row.get('conversion')) is int and row['conversion'] == i
                  for row in (word, bits, cm, window, reset)), 'Changed or reordered local conversion evidence')
        expected = source.EXPECTED_CODES[i]
        _need(word.get('expected_code') == expected and type(word['expected_code']) is int,
              'Changed original local target code')
        decisions = bits.get('bits_msb_to_lsb')
        _need(type(decisions) is list and len(decisions) == 7
              and all(bit is None or type(bit) is int and bit in (0, 1) for bit in decisions),
              'Malformed original raw decision word')
        resolved += sum(bit is not None for bit in decisions)
        decoded = None if None in decisions else sum(bit << (6 - b) for b, bit in enumerate(decisions))
        cmp, reg = word.get('comparator_code'), word.get('registered_565_code')
        _need(all(value is None or type(value) is int and 0 <= value <= 127 for value in (cmp, reg))
              and cmp == decoded, 'Comparator word disagrees with original raw decisions')
        same = cmp is not None and cmp == reg
        _need(word.get('comparator_registered_agreement') is same
              and word.get('comparator_error') == (None if cmp is None else cmp - expected)
              and word.get('registered_error') == (None if reg is None else reg - expected),
              'Local reported word/error/association differs from evidence')
        cmp_count += cmp is not None
        reg_count += reg is not None
        agreement += same
        if cmp is not None:
            errors.append(abs(cmp - expected))
        _need(all(_number(cm.get(key)) for key in ('active_last_read_change_mV', 'readout_565_change_mV')),
              'Nonfinite or absent common-mode evidence')
        cm_valid = abs(cm['active_last_read_change_mV']) <= 10 and abs(cm['readout_565_change_mV']) <= 10
        _need(cm.get('valid') is cm_valid, 'Common-mode valid flag disagrees with measured values')
        valid_cm.append(cm_valid)
        _need(all(_number(window.get(key)) for key in ('reset_V', 'track_V', 'conv_V', 'minimum_original_clock_V')),
              'Nonfinite or absent physical read-window evidence')
        window_valid = window['reset_V'] <= low and window['track_V'] <= low and window['minimum_original_clock_V'] >= high
        _need(window.get('valid') is window_valid, 'Read-window flag disagrees with measured rails')
        valid_window.append(window_valid)
        pair = reset.get('raw_pair_V')
        _need(type(pair) is list and len(pair) == 2 and all(_number(v) for v in pair)
              and _number(reset.get('at_s')) and _number(reset.get('original_clock_V')),
              'Nonfinite or absent bit1 reset evidence')
        reset_valid = max(pair) <= low and reset['original_clock_V'] <= low
        _need(reset.get('valid') is reset_valid, 'Reset flag disagrees with measured values')
        valid_reset.append(reset_valid)
    wrong, maximum = sum(error != 0 for error in errors), max(errors) if errors else None
    expected_counts = dict(conversions=10, expected_raw_trials=70, resolved_raw_trials=resolved,
        available_comparator_codes=cmp_count, available_registered_codes=reg_count,
        comparator_registered_agreements=agreement, wrong_comparator_codes=wrong,
        maximum_abs_comparator_code_error=maximum, valid_physical_read_windows=sum(valid_window),
        valid_common_mode_frames=sum(valid_cm), valid_local_raw_resets=sum(valid_reset))
    _need(result.get('counts') == expected_counts, 'Local aggregate counts disagree with numerical evidence')
    checks = dict(all_original_raw_bits_resolved=resolved == 70,
        all_comparator_registered_codes_agree=agreement == 10,
        maximum_abs_code_error_at_most_1=cmp_count == 10 and maximum <= 1,
        wrong_code_limit=cmp_count == 10 and wrong <= 5,
        all_original_physical_read_windows_valid=all(valid_window),
        all_active_and_readout_common_modes_within_10mV=all(valid_cm),
        conversion8_exact42_with_unmodified_ideal_prefix=(codes[8]['comparator_code'] ==
            codes[8]['registered_565_code'] == 42 and raw[8]['bits_msb_to_lsb'][:5] == [0, 1, 0, 1, 0]),
        all_local_bit1_raw_resets_valid=all(valid_reset))
    gate = result.get('gate')
    passed = all(checks.values())
    _need(type(gate) is dict and gate.get('checks') == checks and gate.get('passed') is passed
          and gate.get('local_fixture_pass') is passed and gate.get('full_tt_pass') is None
          and gate.get('failed_checks') == [name for name, value in checks.items() if not value]
          and result.get('formal_full_tt_screen_applicable') is False
          and result.get('local_interlock_verified') is False,
          'Local reported gate disagrees with historical numerical checks')
    # Only the two unnecessary local restrictions are omitted from selection.
    necessary = [value for name, value in checks.items()
                 if name not in ('wrong_code_limit', 'conversion8_exact42_with_unmodified_ideal_prefix')]
    return all(necessary) and cmp_count == 10 and wrong <= 6


def eligible(receipt, index, portable_sha, manifest_sha):
    """Bind exact local evidence, then test necessary full-TT prerequisites.

    Returns False for a genuine scientific failure. Raises for malformed or
    inconsistent evidence or any candidate/build/manifest/hash mismatch.
    The runner separately hash-pins the source receipt file and job proof.
    """
    source, _ = _source()
    _binding(receipt, index, portable_sha, manifest_sha)
    return _local_evidence(receipt['scoring'], source)


def reference_matches(first_receipt, second_receipt):
    """Exact numerical cross-account local replay comparison, no tolerance.

    Build, manifest, job, directory, model-root and RAW hashes may legitimately
    differ between accounts. Candidate, portable bytes and every official
    numerical array must match. A local gate failure is not changed to pass.
    Caller must attest both receipt files and executions independently.
    """
    source, _ = _source()
    for receipt in (first_receipt, second_receipt):
        _need(type(receipt) is dict and set(receipt) == RECEIPT_KEYS, 'Unexpected reference receipt fields')
        _binding(receipt, receipt['candidate_id'], receipt['portable_deck_sha256'], receipt['build_manifest_sha256'])
        _local_evidence(receipt['scoring'], source)
    if (first_receipt['candidate_id'] != second_receipt['candidate_id']
            or first_receipt['portable_deck_sha256'] != second_receipt['portable_deck_sha256']):
        return False
    return all(first_receipt['scoring'][key] == second_receipt['scoring'][key]
               for key in NUMERICAL_FIELDS)
