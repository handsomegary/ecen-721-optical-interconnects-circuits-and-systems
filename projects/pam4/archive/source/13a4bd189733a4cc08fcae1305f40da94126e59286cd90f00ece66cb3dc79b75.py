"""Exact local ref-acceptance patch of the frozen case21 physical bench."""

import hashlib
import math
import re

PARENT_DECK_SHA256 = '532f9e8f79e9d4c9f668080a76a74b63b9681a01115f16703bc79e12754f70ec'
BITS = (2, 1)
CELLS = {
    2: ('SAR_B2_OAI21_X4', 'SAR_B2_NOR3_P6', 'SAR_B2_INV4'),
    1: ('SAR_OAI21_X2', 'SAR_NOR3_P3', 'SAR_NDINV2'),
}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def decoder_replacements():
    """Keep each existing q-controlled physical branch and reuse its complete cells."""
    replacements = {}
    for bit in BITS:
        oai, nor, inv = CELLS[bit]
        # Negative branch used to drive matched dummy loads; it now drives the real TGs.
        # The positive branch takes the reciprocal dummy role. Neither q input gains load.
        for side, old_prefix, new_prefix in (('n', 'd_', ''), ('p', '', 'd_')):
            original = (
                f'XNDO{side}{bit} (trial{bit} qdecode{bit}{side} conv {old_prefix}cb{bit}o vdd) {oai}',
                f'XNDZ{side}{bit} (trial{bit} qdecode{bit}{side} convb {old_prefix}c{bit}z vdd) {nor}',
                f'XNDIO{side}{bit} ({old_prefix}cb{bit}o {old_prefix}c{bit}o vdd) {inv}',
                f'XNDIZ{side}{bit} ({old_prefix}c{bit}z {old_prefix}cb{bit}z vdd) {inv}',
            )
            updated = (
                f'XNDO{side}{bit} (armb{bit} qdecode{bit}{side} conv {new_prefix}cb{bit}z vdd) {oai}',
                f'XNDZ{side}{bit} (armb{bit} qdecode{bit}{side} convb {new_prefix}c{bit}o vdd) {nor}',
                f'XNDIO{side}{bit} ({new_prefix}cb{bit}z {new_prefix}c{bit}z vdd) {inv}',
                f'XNDIZ{side}{bit} ({new_prefix}c{bit}o {new_prefix}cb{bit}o vdd) {inv}',
            )
            replacements.update(zip(original, updated))
    need(len(replacements) == 16, 'Expected sixteen local decoder instance rows')
    return replacements


def apply_patch(source, original_stop_s, new_stop_s, extra_saved):
    """Return LF bytes and audit counts; perform no I/O, rendering or parent mutation."""
    need(isinstance(source, bytes) and b'\r' not in source and source.endswith(b'\n'), 'Expected original LF portable source bytes')
    need(all(type(value) in (int, float) and math.isfinite(value) and value > 0
             for value in (original_stop_s, new_stop_s)) and new_stop_s < original_stop_s,
         'Ten-frame fixture must shorten a finite positive original stop')
    need(isinstance(extra_saved, list) and all(isinstance(node, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.:]*', node)
         for node in extra_saved) and len(extra_saved) == len(set(extra_saved)), 'Invalid or duplicate extra saved nodes')
    rows = source.decode('ascii').splitlines(); replacements = decoder_replacements()
    for original in replacements:
        instance = original.split()[0]
        need(rows.count(original) == 1 and sum(row.startswith(instance + ' ') for row in rows) == 1,
             'Wrong, missing or duplicate original decoder instance: ' + instance)
    for bit in BITS:
        need(not any(re.search(r'\barmb' + str(bit) + r'\b', row) for row in rows), 'Arm node already exists')
        need(not any(row.startswith(f'XREFARMB{bit} ') for row in rows), 'Arm instance already exists')
    need(hashlib.sha256(source).hexdigest() == PARENT_DECK_SHA256, 'Wrong actual immutable case21 source bytes')
    saves = [row for row in rows if row.startswith('save ')]
    need(len(saves) == 1, 'Expected one original save row')
    original_saved = saves[0].split()[1:]
    appended = [node for node in extra_saved if node not in original_saved]
    need({'armb1', 'armb2'} <= set(original_saved + appended), 'Both physical arm nodes must be saved')
    replacements[saves[0]] = saves[0] + ''.join(' ' + node for node in appended)
    transients = [row for row in rows if re.match(r'^tranResponse\s+tran\s', row)]
    need(len(transients) == 1, 'Expected exactly one original transient analysis')
    transient = transients[0]
    stops = re.findall(r'\bstop=([^\s]+)', transient)
    need(len(stops) == 1 and float(stops[0]) == original_stop_s, 'Wrong original transient stop')
    replacements[transient] = re.sub(r'\bstop=[^\s]+', 'stop=' + format(new_stop_s, '.16g'), transient, count=1)
    insertion = next(index for index, row in enumerate(rows) if row in decoder_replacements())
    arm_rows = [f'XREFARMB{bit} (trial{bit} clk{bit} armb{bit} vdd) SAR_NOR' for bit in BITS]
    output = []
    for index, row in enumerate(rows):
        if index == insertion:
            output.extend(arm_rows)
        output.append(replacements.get(row, row))
    bench = ('\n'.join(output) + '\n').encode('ascii')
    counts = dict(decoder_instance_rows_rewired=16, arm_cells_added=2, changed_device_cards=0,
        changed_subcircuit_definitions=0, changed_pulse_rows=0, changed_qbuffer_rows=0,
        changed_reference_tg_rows=0, save_rows_changed=1, saved_nodes_added=len(appended),
        added_saved_nodes=appended, transient_rows_changed=1, original_stop_s=original_stop_s,
        new_stop_s=new_stop_s, comparator_q_fanout_unchanged=True,
        real_negative_and_dummy_positive_roles=True,
        truth='O=conv*arm*!qdecode_n; Z=conv*!(arm*!qdecode_n); arm=trial|clk')
    return bench, counts
