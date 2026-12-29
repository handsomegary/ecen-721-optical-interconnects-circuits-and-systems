"""One physical, lighter-input three-inverter b1 raw-output isolation point."""

import hashlib
import math
import re

PARENT_DECK_SHA256 = '532f9e8f79e9d4c9f668080a76a74b63b9681a01115f16703bc79e12754f70ec'
CELL = 'SAR_CMP_B1_RAW_ISOLATION'
EXTRA_SIGNALS = frozenset(('XCMP1.raw_i1p', 'XCMP1.raw_i1n', 'XCMP1.raw_i2p', 'XCMP1.raw_i2n'))
OUTPUT_PORTS = {
    'BNbx': ('bx', 'x', '0', '0'), 'BPbx': ('bx', 'x', 'bvdd', 'bvdd'),
    'BNby': ('by', 'y', '0', '0'), 'BPby': ('by', 'y', 'bvdd', 'bvdd'),
}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def _card(cards, original, name, ports):
    row = cards[original]; match = re.match(r'^\S+\s+\(([^)]+)\)', row)
    need(match is not None and len(match[1].split()) == 4 and len(ports) == 4, 'Wrong original MOS terminal count')
    return name + ' (' + ' '.join(ports) + ')' + row[match.end():]


def apply_patch(source, old_stop_s, new_stop_s, extra_saved):
    need(isinstance(source, bytes) and source.endswith(b'\n') and b'\r' not in source, 'Expected frozen LF source bytes')
    rows = source.decode('ascii').splitlines()
    original_instance = 'XCMP1 (sensep sensen vdd vdd clk1 q1p q1n) SAR_CMP'
    need(rows.count(original_instance) == 1 and sum(row.startswith('XCMP1 ') for row in rows) == 1,
         'Wrong, missing or duplicate original b1 comparator instance')
    need(not any(CELL in row or re.search(r'\braw_i[12][pn]\b', row) for row in rows), 'Isolation cell/nodes already exist')
    need(hashlib.sha256(source).hexdigest() == PARENT_DECK_SHA256, 'Wrong actual immutable case21 source bytes')
    need(all(type(value) in (int, float) and math.isfinite(value) and value > 0 for value in (old_stop_s, new_stop_s))
         and new_stop_s < old_stop_s, 'Expected finite shorter ten-frame stop')
    need(isinstance(extra_saved, list) and len(extra_saved) == len(set(extra_saved))
         and all(isinstance(node, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.:]*', node) for node in extra_saved),
         'Invalid or duplicate extra saved signal')
    header = 'subckt SAR_CMP (inp inn avdd bvdd clk bx by)'
    need(rows.count(header) == 1 and rows.count('ends SAR_CMP') == 1, 'Wrong original comparator boundary')
    first, last = rows.index(header), rows.index('ends SAR_CMP')
    need(first < last, 'Unordered original comparator boundary')
    body = rows[first + 1:last]; cards = {}
    for row in body:
        if row:
            name = row.split()[0]; need(name not in cards, 'Duplicate original comparator card'); cards[name] = row
    for name, expected in OUTPUT_PORTS.items():
        need(name in cards, 'Missing original output card')
        match = re.match(r'^\S+\s+\(([^)]+)\)', cards[name])
        need(match is not None and tuple(match[1].split()) == expected, 'Wrong original output ports')
    need('MEQXY' in cards, 'Missing complete minimal PMOS CDF source')
    need(re.search(r'\bw=240\.0n(?=\s|$)', cards['MEQXY']) is not None
         and re.search(r'\bl=30n(?=\s|$)', cards['MEQXY']) is not None, 'Wrong existing minimal PMOS geometry')
    final_rows = {}
    for side, names in (('p', ('BNbx', 'BPbx')), ('n', ('BNby', 'BPby'))):
        for name in names:
            ports = list(OUTPUT_PORTS[name]); ports[1] = 'raw_i2' + side
            final_rows[name] = _card(cards, name, name, ports)
    cloned = [header.replace('SAR_CMP ', CELL + ' ', 1)]
    cloned.extend(final_rows.get(row.split()[0], row) if row else row for row in body)
    for side, nsource in (('p', 'BNbx'), ('n', 'BNby')):
        core_node = 'x' if side == 'p' else 'y'
        cloned.append(_card(cards, nsource, 'MFIRST_N' + side, ('raw_i1' + side, core_node, '0', '0')))
        cloned.append(_card(cards, 'MEQXY', 'MFIRST_P' + side, ('raw_i1' + side, core_node, 'bvdd', 'bvdd')))
        cloned.append(f'XMIDDLE_{side} (raw_i1{side} raw_i2{side} bvdd) SAR_INV')
    cloned.append('ends ' + CELL)
    replacements = {original_instance: original_instance[:-len('SAR_CMP')] + CELL}
    saves = [row for row in rows if row.startswith('save ')]
    need(len(saves) == 1, 'Expected one original save row')
    existing = saves[0].split()[1:]; added = [node for node in extra_saved if node not in existing]
    need(EXTRA_SIGNALS <= set(existing + added), 'All four isolation-stage nodes must be saved')
    replacements[saves[0]] = saves[0] + ''.join(' ' + node for node in added)
    transients = [row for row in rows if row.startswith('tranResponse tran ')]
    need(len(transients) == 1, 'Expected one original transient analysis')
    stops = re.findall(r'\bstop=([^\s]+)', transients[0])
    need(len(stops) == 1 and float(stops[0]) == old_stop_s, 'Wrong original stop value')
    replacements[transients[0]] = re.sub(r'\bstop=\S+', 'stop=' + format(new_stop_s, '.16g'), transients[0], count=1)
    output = []
    for index, row in enumerate(rows):
        output.append(replacements.get(row, row))
        if index == last:
            output.extend(('', *cloned, ''))
    return ('\n'.join(output) + '\n').encode('ascii'), dict(variant='raw_isolation', comparator_instances_replaced=1,
        added_subcircuit_definitions=1, original_cmp_body_rows=len(body),
        original_final_output_mos_gate_ports_rewired=4, original_final_output_cdf_geometry_preserved=True,
        first_stage_mos_added=4, middle_inverter_instances_added=2, inverting_stages_per_arm=3,
        first_stage_n_width_nm=240, first_stage_p_width_nm=240,
        middle_stage_n_width_nm=240, middle_stage_p_width_nm=500,
        final_stage_n_width_nm=240, final_stage_p_width_nm=500,
        input_gate_width_proxy_nm=480, baseline_input_gate_width_proxy_nm=740,
        proxy_is_actual_capacitance=False, original_output_caps_unchanged=True,
        original_input_core_and_other_six_comparators_unchanged=True, changed_original_pulse_rows=0,
        saved_nodes_added=len(added), added_saved_nodes=added, save_rows_changed=1, transient_rows_changed=1,
        original_stop_s=old_stop_s, new_stop_s=new_stop_s,
        reset_and_sign='x/y high -> i1 low -> i2 high -> raw low; x low/y high -> raw p high/n low',
        limitation='A lighter gate-width proxy is traded against two extra inverter delays and a changed first-stage switching ratio; no guaranteed speed improvement')
