"""One frozen, bit1-only delayed-tail assist on the immutable case21 bench.

Only complete source cards are reused. No model data, execution, or file I/O
is introduced. The existing tail and every original timing/read deadline stay.
"""

import hashlib
import math
import re


PARENT_DECK_SHA256 = '532f9e8f79e9d4c9f668080a76a74b63b9681a01115f16703bc79e12754f70ec'
CELL = 'SAR_CMP_B1_TAILASSIST'
VARIANT = 'tail_assist'
CASE_ID = 'sar7_29_tt_b1_tail_assist_local'
EXTRA_SIGNALS = frozenset({'clk1_boost', 'XCMP1.tail'})
PERIOD_S = 1 / 1.75e9
BOOST_RISE_MIDPOINT_S = 463.5e-12
BOOST_FALL_MIDPOINT_S = 568e-12
EDGE_S = 1e-12


def need(condition, message):
    if not condition:
        raise ValueError(message)


def _finite_positive(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def pulse():
    """One ideal independent tail-assist gate, not a changed original clock."""
    delay = BOOST_RISE_MIDPOINT_S - EDGE_S / 2
    width = BOOST_FALL_MIDPOINT_S - BOOST_RISE_MIDPOINT_S - EDGE_S
    return ('V_clk1_boost (clk1_boost 0) vsource type=pulse val0=0 val1=0.9 '
            f'delay={delay:.16g} rise={EDGE_S:.16g} fall={EDGE_S:.16g} '
            f'width={width:.16g} period={PERIOD_S:.16g}')


def apply_patch(source, old_stop_s, new_stop_s, extra_saved):
    """Return portable LF bench bytes and a bounded structural audit record."""
    need(isinstance(source, bytes) and b'\r' not in source and source.endswith(b'\n'),
         'Expected immutable parent LF source bytes')
    need(hashlib.sha256(source).hexdigest() == PARENT_DECK_SHA256,
         'Wrong actual immutable case21 source bytes')
    need(_finite_positive(old_stop_s) and _finite_positive(new_stop_s) and new_stop_s < old_stop_s,
         'Expected a strictly shorter finite local transient')
    need(new_stop_s >= 9 * PERIOD_S + 565e-12 and new_stop_s <= 10 * PERIOD_S + .25e-12,
         'Local tail-assist fixture must retain exactly the first ten readouts')
    need(isinstance(extra_saved, list) and len(extra_saved) == len(set(extra_saved))
         and all(isinstance(node, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.:]*', node)
                 for node in extra_saved), 'Invalid or duplicate extra saved nodes')
    rows = source.decode('ascii').splitlines()
    header = 'subckt SAR_CMP (inp inn avdd bvdd clk bx by)'
    need(rows.count(header) == rows.count('ends SAR_CMP') == 1,
         'Wrong original comparator definition boundary')
    first, last = rows.index(header), rows.index('ends SAR_CMP')
    need(first < last, 'Unordered original comparator definition')
    body = rows[first + 1:last]
    tail_rows = [row for row in body if row.startswith('M7 ')]
    need(len(tail_rows) == 1, 'Expected one complete original tail card')
    tail = tail_rows[0]
    match = re.fullmatch(r'M7\s+\(([^)]*)\)(.*)', tail)
    need(match is not None and match.group(1).split() == ['tail', 'clk', '0', '0'],
         'Wrong original tail selector or ports')
    suffix = match.group(2)
    assist = 'M7_ASSIST (tail clk_boost 0 0)' + suffix
    need(not any(CELL in row or 'clk1_boost' in row or 'M7_ASSIST' in row for row in rows),
         'Tail-assist symbols already exist')
    # Clone the entire original cell; its original M7 and all original CDF fields
    # remain byte-identical. The added tail differs only in instance label/gate.
    new_body = []
    for row in body:
        new_body.append(row)
        if row == tail:
            new_body.append(assist)
    need([row for row in new_body if row != assist] == body,
         'Unexpected original comparator-body change')
    new_cell = [f'subckt {CELL} (inp inn avdd bvdd clk clk_boost bx by)', *new_body, f'ends {CELL}']

    instance = 'XCMP1 (sensep sensen vdd vdd clk1 q1p q1n) SAR_CMP'
    need(rows.count(instance) == 1 and sum(row.startswith('XCMP1 ') for row in rows) == 1,
         'Wrong, missing or duplicate original bit1 comparator instance')
    updated_instance = f'XCMP1 (sensep sensen vdd vdd clk1 clk1_boost q1p q1n) {CELL}'
    saves = [row for row in rows if row.startswith('save ')]
    need(len(saves) == 1, 'Expected one original save row')
    old_saved = saves[0].split()[1:]
    appended = [node for node in extra_saved if node not in old_saved]
    need(EXTRA_SIGNALS <= set(old_saved + appended), 'Missing actual tail-assist diagnostic nodes')
    transients = [row for row in rows if re.match(r'^tranResponse\s+tran\s', row)]
    need(len(transients) == 1, 'Expected one original transient analysis')
    stops = re.findall(r'\bstop=([^\s]+)', transients[0])
    need(len(stops) == 1 and float(stops[0]) == old_stop_s, 'Wrong original transient stop')
    replacements = {
        instance: updated_instance,
        saves[0]: saves[0] + ''.join(' ' + node for node in appended),
        transients[0]: re.sub(r'\bstop=[^\s]+', 'stop=' + format(new_stop_s, '.16g'), transients[0], count=1),
    }
    output = []
    for index, row in enumerate(rows):
        output.append(replacements.get(row, row))
        if index == last:
            output.extend(new_cell)
        if row == instance:
            output.append(pulse())
    bench = ('\n'.join(output) + '\n').encode('ascii')
    counts = dict(variant=VARIANT, case_id=CASE_ID,
        parent_comparator_cell_byte_identical=True, added_comparator_definitions=1,
        replaced_bit1_comparator_instances=1, original_mos_cards_changed=0,
        complete_tail_cards_added=1, added_tail_original_gate='clk', added_tail_gate='clk_boost',
        tail_node='XCMP1.tail', original_output_caps_preserved=True,
        original_raw_output_driver_cards_preserved=True, original_tail_preserved=True,
        changed_original_source_or_pulse_rows=0, independent_assist_sources_added=1,
        assist_rise_midpoint_ps=BOOST_RISE_MIDPOINT_S / 1e-12,
        assist_fall_midpoint_ps=BOOST_FALL_MIDPOINT_S / 1e-12,
        source_gate_is_independent_of_original_clock=True,
        save_rows_changed=1, saved_nodes_added=len(appended), added_saved_nodes=appended,
        transient_rows_changed=1, original_stop_s=old_stop_s, new_stop_s=new_stop_s,
        all_other_comparator_instances_unchanged=True, references_and_cdac_unchanged=True)
    return bench, counts
