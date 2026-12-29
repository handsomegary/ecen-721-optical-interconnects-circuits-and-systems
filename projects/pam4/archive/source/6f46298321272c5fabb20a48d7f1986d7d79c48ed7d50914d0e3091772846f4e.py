"""Exact case21 b1 raw-output-only full-CDF parallel drive experiment."""

import hashlib
import math
import re

PARENT_DECK_SHA256 = '532f9e8f79e9d4c9f668080a76a74b63b9681a01115f16703bc79e12754f70ec'
CELL = 'SAR_CMP_B1_RAW2X'
OUTPUT_CARDS = ('BNbx', 'BPbx', 'BNby', 'BPby')
OUTPUT_PORTS = {
    'BNbx': ('bx', 'x', '0', '0'),
    'BPbx': ('bx', 'x', 'bvdd', 'bvdd'),
    'BNby': ('by', 'y', '0', '0'),
    'BPby': ('by', 'y', 'bvdd', 'bvdd'),
}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def apply_patch(source, original_stop_s, new_stop_s, extra_saved):
    """Return only portable LF bytes and audit counts; no I/O or parent mutation."""
    need(isinstance(source, bytes) and source.endswith(b'\n') and b'\r' not in source, 'Expected original LF source bytes')
    rows = source.decode('ascii').splitlines()
    original_instance = 'XCMP1 (sensep sensen vdd vdd clk1 q1p q1n) SAR_CMP'
    need(rows.count(original_instance) == 1 and sum(row.startswith('XCMP1 ') for row in rows) == 1,
         'Wrong, missing or duplicate original b1 comparator instance')
    need(not any(CELL in row for row in rows), 'Raw-drive cell already exists')
    need(hashlib.sha256(source).hexdigest() == PARENT_DECK_SHA256, 'Wrong actual immutable case21 source bytes')
    need(all(type(value) in (int, float) and math.isfinite(value) and value > 0
             for value in (original_stop_s, new_stop_s)) and new_stop_s < original_stop_s,
         'Expected finite shorter first-ten-frame stop')
    need(isinstance(extra_saved, list) and len(extra_saved) == len(set(extra_saved))
         and all(isinstance(node, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.:]*', node) for node in extra_saved),
         'Invalid or duplicate extra saved signal')
    original_header = 'subckt SAR_CMP (inp inn avdd bvdd clk bx by)'
    need(rows.count(original_header) == 1 and rows.count('ends SAR_CMP') == 1, 'Wrong original comparator boundary')
    start, stop = rows.index(original_header), rows.index('ends SAR_CMP')
    need(start < stop, 'Invalid original comparator cell order')
    original_body = rows[start + 1:stop]
    output_rows = {}
    for name in OUTPUT_CARDS:
        matches = [row for row in original_body if row.startswith(name + ' ')]
        need(len(matches) == 1, 'Missing or duplicate original output CDF card: ' + name)
        row = matches[0]; match = re.match(r'^\S+\s+\(([^)]+)\)', row)
        need(match is not None and tuple(match[1].split()) == OUTPUT_PORTS[name], 'Wrong output card terminals')
        output_rows[name] = row
        need(not any(row.startswith(name + '_RAW2 ') for row in original_body), 'Replica label already exists')
    duplicate_rows = [name + '_RAW2' + output_rows[name][len(name):] for name in OUTPUT_CARDS]
    cloned = [original_header.replace('SAR_CMP ', CELL + ' ', 1), *original_body,
              *duplicate_rows, 'ends ' + CELL]
    replacements = {original_instance: original_instance[:-len('SAR_CMP')] + CELL}
    saves = [row for row in rows if row.startswith('save ')]
    need(len(saves) == 1, 'Expected one original save row')
    original_saved = saves[0].split()[1:]
    added = [node for node in extra_saved if node not in original_saved]
    if added:
        replacements[saves[0]] = saves[0] + ''.join(' ' + node for node in added)
    transients = [row for row in rows if row.startswith('tranResponse tran ')]
    need(len(transients) == 1, 'Expected one original transient analysis')
    stops = re.findall(r'\bstop=([^\s]+)', transients[0])
    need(len(stops) == 1 and float(stops[0]) == original_stop_s, 'Wrong original transient stop')
    replacements[transients[0]] = re.sub(r'\bstop=\S+', 'stop=' + format(new_stop_s, '.16g'), transients[0], count=1)
    output = []
    for index, row in enumerate(rows):
        output.append(replacements.get(row, row))
        if index == stop:
            output.extend(('', *cloned, ''))
    return ('\n'.join(output) + '\n').encode('ascii'), dict(comparator_instances_replaced=1,
        added_subcircuit_definitions=1, original_cell_body_rows_preserved=len(original_body),
        complete_output_cdf_replicas_added=4, replicas_per_output_device=1,
        replica_labels=[name + '_RAW2' for name in OUTPUT_CARDS],
        original_global_comparator_cell_unchanged=True, original_output_caps_unchanged=True,
        input_pair_and_latch_unchanged=True, other_six_comparators_unchanged=True,
        changed_original_pulse_rows=0, saved_nodes_added=len(added), added_saved_nodes=added,
        save_rows_changed=int(bool(added)), transient_rows_changed=1,
        original_stop_s=original_stop_s, new_stop_s=new_stop_s,
        limitation='Output resistance is reduced while x/y buffer-input gate load also increases; speed improvement is not guaranteed')
