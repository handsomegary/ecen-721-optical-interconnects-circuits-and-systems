"""Seven fixed physical experiments using the reviewed full 12-conversion control."""

from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import re


CONTROL_SHA = '75889f32f0d3e5d07c29283de0be28a4fa896e3543c6ee0a7fe88a4cb0d38f9f'
EXPECTED = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1, 126, 64)
REFERENCE_COMMON = Decimal('0.45')
REFERENCE_HIGH = Decimal('0.4818708150445895')
REFERENCE_LOW = Decimal('0.4181291849554105')
LOCAL_CAP_F = 5e-17
CASES = (
    dict(index=0, name='unchanged_control', axis='control'),
    dict(index=1, name='sense_load_p_minus', axis='sense_load', p_ohm=498.5, n_ohm=501.5),
    dict(index=2, name='sense_load_p_plus', axis='sense_load', p_ohm=501.5, n_ohm=498.5),
    dict(index=3, name='reference_span_minus', axis='reference_span', scale=0.99),
    dict(index=4, name='reference_span_plus', axis='reference_span', scale=1.01),
    dict(index=5, name='bit0_input_drain_p', axis='bit0_drain', node='p', added_cap_F=LOCAL_CAP_F),
    dict(index=6, name='bit0_input_drain_q', axis='bit0_drain', node='q', added_cap_F=LOCAL_CAP_F),
)


def case_ids():
    return tuple(case['index'] for case in CASES)


def need(condition, message):
    if not condition:
        raise ValueError(message)


def single(lines, pattern):
    found = [i for i, line in enumerate(lines) if re.fullmatch(pattern, line)]
    need(len(found) == 1, 'Expected exactly one reviewed circuit element')
    return found[0]


def scalar(lines, name, nodes, kind, parameter, before, after):
    pattern = rf'({name}\s+\({nodes}\)\s+{kind}.*?\b{parameter}=)(\S+)'
    pos = single(lines, pattern)
    match = re.fullmatch(pattern, lines[pos])
    need(Decimal(match[2]) == before, 'Original component value changed')
    lines[pos] = match[1] + str(after)


def change_reference(lines, scale):
    # Each reference feeds exactly one driver per bit and arm plus the dummy.
    # The 0.45 V common reference, supply, sense bias and independent external
    # stimulus are left at their original values.
    for rail, source_name, dummy, positive, negative in (
        ('rhi', 'V_RHI', 'XDconvp', 'Z', 'O'), ('rlo', 'V_RLO', 'XDconvn', 'O', 'Z')
    ):
        actual = {line.split()[0] for line in lines
                  if re.match(rf'^\S+\s+\([^)]*\b{rail}\b[^)]*\)', line)}
        expected = {source_name, dummy}
        expected.update(f'XRef{bit}p{positive}' for bit in range(7))
        expected.update(f'XRef{bit}n{negative}' for bit in range(7))
        need(actual == expected, 'Reference has an unexpected connection')
    factor = Decimal(str(scale))
    high = REFERENCE_COMMON + (REFERENCE_HIGH - REFERENCE_COMMON) * factor
    low = REFERENCE_COMMON + (REFERENCE_LOW - REFERENCE_COMMON) * factor
    need(high + low == 2 * REFERENCE_COMMON, 'Reference common mode changed')
    scalar(lines, 'V_RHI', 'rhi 0', 'vsource', 'dc', REFERENCE_HIGH, high)
    scalar(lines, 'V_RLO', 'rlo 0', 'vsource', 'dc', REFERENCE_LOW, low)
    return high, low


def change_bit0_load(lines, node):
    # Make a private copy only for bit 0. All seven input/output pins and the
    # existing cell internals are identical, including both reset/equalize paths.
    old_name = 'SAR_CMP'
    new_name = 'SAR_CMP_B0_DRAIN_TRIM'
    need(node in ('p', 'q') and not any(new_name in row for row in lines), 'Invalid local load')
    start = single(lines, r'subckt SAR_CMP \(inp inn avdd bvdd clk bx by\)')
    stop = single(lines, r'ends SAR_CMP')
    need(start < stop, 'Invalid comparator cell boundaries')
    instance = single(lines, r'XCMP0 \(sensep sensen \S+ \S+ clk0 q0p q0n\) SAR_CMP')
    original = lines[start:stop+1]
    for match in (r'M1 \(p inp tail 0\) .*', r'M2 \(q inn tail 0\) .*',
                  r'CBX \(bx 0\) capacitor c=1f', r'CBY \(by 0\) capacitor c=1f'):
        single(original, match)
    need(not any('CDIAG_DRAIN' in row for row in original), 'Duplicate added local load')
    clone = [original[0].replace(old_name, new_name), *original[1:-1],
             f'CDIAG_DRAIN ({node} 0) capacitor c={LOCAL_CAP_F:.0e}', f'ends {new_name}']
    lines[instance] = lines[instance].removesuffix(old_name) + new_name
    lines[stop+1:stop+1] = clone


def build(full_baseline_bytes, frozen_meta_dict, index):
    """Return (portable bytes, metadata); original wave and scoring protocol are preserved."""
    need(type(index) is int and index in case_ids(), 'Unknown fixed transfer case')
    need(isinstance(full_baseline_bytes, bytes) and sha256(full_baseline_bytes).hexdigest() == CONTROL_SHA,
         'Requires the exact original 12-conversion physical case 0')
    need(frozen_meta_dict['portable_sha256'] == CONTROL_SHA and frozen_meta_dict['variant_index'] == 0
         and frozen_meta_dict['full_original_twelve'] is True, 'Wrong base metadata')
    wave = frozen_meta_dict['wave']
    need(tuple(cv['expected_code'] for cv in wave['conversions']) == EXPECTED
         and wave['period_s'] == 1/1.75e9 and wave['strobe_s'] == 0.25e-12
         and wave['nominal_reference_span_V'] == 0.06374163008917902,
         'Original physical input, timing or nominal reference changed')
    spec = deepcopy(CASES[index])
    rows = full_baseline_bytes.decode('ascii').splitlines()
    high, low = REFERENCE_HIGH, REFERENCE_LOW
    if spec['axis'] == 'sense_load':
        scalar(rows, 'RSENSE_P', 'svdd sensen', 'resistor', 'r', Decimal('500'), spec['p_ohm'])
        scalar(rows, 'RSENSE_N', 'svdd sensep', 'resistor', 'r', Decimal('500'), spec['n_ohm'])
    elif spec['axis'] == 'reference_span':
        high, low = change_reference(rows, spec['scale'])
    elif spec['axis'] == 'bit0_drain':
        change_bit0_load(rows, spec['node'])
    portable = ('\n'.join(rows) + '\n').encode('ascii')
    need((portable == full_baseline_bytes) == (index == 0), 'Control or candidate has unexpected equality')
    meta = deepcopy(frozen_meta_dict)
    meta['portable_sha256'] = sha256(portable).hexdigest()
    meta['diagnostic'] = dict(case=spec, base_index=0, base_full_sha256=CONTROL_SHA,
        actual_reference_high_V=float(high), actual_reference_low_V=float(low),
        actual_reference_span_V=float(high-low), reference_common_V=float(REFERENCE_COMMON),
        original_nominal_reference_span_V=wave['nominal_reference_span_V'])
    return portable, meta
