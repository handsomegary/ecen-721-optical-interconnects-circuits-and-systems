"""One Schinkel-style b1 double-tail cell built from complete frozen case21 CDF cards."""

import hashlib
import math
import re

PARENT_DECK_SHA256 = '532f9e8f79e9d4c9f668080a76a74b63b9681a01115f16703bc79e12754f70ec'
CELL = 'SAR_CMP_B1_DBLTAIL'
PERIOD_S = 1 / 1.75e9
EDGE_S = 1e-12
VDD_V = .9
PREAMP_ON_PS, REGEN_ON_PS, OFF_PS = 459.5, 465.5, 568.
NEW_SAVED = frozenset(('clk1_pre', 'clk1_regenb', 'XCMP1.di_p', 'XCMP1.di_n',
                      'XCMP1.lat_p', 'XCMP1.lat_n'))


def need(condition, message):
    if not condition:
        raise ValueError(message)


def _number(value):
    return format(value, '.16g')


def pulse(name, midpoint_on, midpoint_off, inverted=False):
    val0, val1 = (VDD_V, 0) if inverted else (0, VDD_V)
    delay = midpoint_on * 1e-12 - EDGE_S / 2
    width = (midpoint_off - midpoint_on) * 1e-12 - EDGE_S
    return (f'V_{name} ({name} 0) vsource type=pulse val0={_number(val0)} val1={_number(val1)}'
            f' delay={_number(delay)} rise={_number(EDGE_S)} fall={_number(EDGE_S)}'
            f' width={_number(width)} period={_number(PERIOD_S)}')


def _original_cell(rows):
    header = 'subckt SAR_CMP (inp inn avdd bvdd clk bx by)'
    need(rows.count(header) == 1 and rows.count('ends SAR_CMP') == 1, 'Wrong original comparator cell boundary')
    first, last = rows.index(header), rows.index('ends SAR_CMP')
    need(first < last, 'Unordered original comparator boundary')
    body = rows[first + 1:last]
    cards = {}
    for row in body:
        if row:
            name = row.split()[0]
            need(name not in cards, 'Duplicate original comparator card')
            cards[name] = row
    for name in ('M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'M7', 'SP', 'SQ',
                 'BNbx', 'BPbx', 'BNby', 'BPby', 'CBX', 'CBY'):
        need(name in cards, 'Missing complete source CDF/output card: ' + name)
    return cards, last


def _copy(cards, original, name, ports):
    row = cards[original]
    match = re.match(r'^\S+\s+\(([^)]+)\)', row)
    need(match is not None and len(match[1].split()) == 4 and len(ports) == 4, 'Wrong source MOS terminal count')
    return name + ' (' + ' '.join(ports) + ')' + row[match.end():]


def double_tail_cell(cards):
    output = [f'subckt {CELL} (inp inn avdd bvdd clk_pre clk_regenb bx by)']
    roles = (
        ('M1', 'MIP', ('di_p', 'inp', 'pre_tail', '0')),
        ('M2', 'MIN', ('di_n', 'inn', 'pre_tail', '0')),
        ('M7', 'MTPRE', ('pre_tail', 'clk_pre', '0', '0')),
        ('SP', 'MPRE_P', ('di_p', 'clk_pre', 'avdd', 'avdd')),
        ('SQ', 'MPRE_N', ('di_n', 'clk_pre', 'avdd', 'avdd')),
        ('M3', 'MCROSS_NP', ('lat_p', 'lat_n', '0', '0')),
        ('M4', 'MCROSS_NN', ('lat_n', 'lat_p', '0', '0')),
        ('M5', 'MCROSS_PP', ('lat_p', 'lat_n', 'lat_supply', 'avdd')),
        ('M6', 'MCROSS_PN', ('lat_n', 'lat_p', 'lat_supply', 'avdd')),
        ('M3', 'MCLAMP_P', ('lat_p', 'di_p', '0', '0')),
        ('M4', 'MCLAMP_N', ('lat_n', 'di_n', '0', '0')),
    )
    output.extend(_copy(cards, original, name, ports) for original, name, ports in roles)
    for index in range(4):
        output.append(_copy(cards, 'M5', f'MLTAIL_{index}', ('lat_supply', 'clk_regenb', 'avdd', 'avdd')))
    # The paper's latch nodes reset low. One existing matched inverter stage maps them
    # to the historical saved x/y reset-high interface; the full old raw buffer stays.
    output.extend(('XFIRST_P (lat_p x bvdd) SAR_INV', 'XFIRST_N (lat_n y bvdd) SAR_INV'))
    output.extend(cards[name] for name in ('BNbx', 'BPbx', 'BNby', 'BPby', 'CBX', 'CBY'))
    output.append('ends ' + CELL)
    need(len(output) == 25, 'Unexpected local double-tail cell inventory')
    return output


def apply_patch(source, original_stop_s, new_stop_s, extra_saved):
    need(isinstance(source, bytes) and source.endswith(b'\n') and b'\r' not in source, 'Expected frozen LF source')
    rows = source.decode('ascii').splitlines()
    original = 'XCMP1 (sensep sensen vdd vdd clk1 q1p q1n) SAR_CMP'
    need(rows.count(original) == 1 and sum(row.startswith('XCMP1 ') for row in rows) == 1,
         'Wrong, missing or duplicate original b1 comparator instance')
    need(not any(CELL in row or re.search(r'\bclk1_(?:pre|regenb)\b', row) for row in rows), 'Local double-tail fixture already exists')
    need(hashlib.sha256(source).hexdigest() == PARENT_DECK_SHA256, 'Wrong actual immutable case21 source bytes')
    need(all(type(value) in (int, float) and math.isfinite(value) and value > 0 for value in (original_stop_s, new_stop_s))
         and new_stop_s < original_stop_s, 'Expected finite shorter ten-frame stop')
    need(isinstance(extra_saved, list) and len(extra_saved) == len(set(extra_saved))
         and all(isinstance(node, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.:]*', node) for node in extra_saved),
         'Invalid/duplicate additional saved signal')
    cards, after = _original_cell(rows)
    new_cell = double_tail_cell(cards)
    replacements = {original: 'XCMP1 (sensep sensen vdd vdd clk1_pre clk1_regenb q1p q1n) ' + CELL}
    saves = [row for row in rows if row.startswith('save ')]
    need(len(saves) == 1, 'Expected one original save row')
    existing = saves[0].split()[1:]
    added = [node for node in extra_saved if node not in existing]
    need(NEW_SAVED <= set(existing + added), 'Missing local double-tail clocks/internal saved nodes')
    replacements[saves[0]] = saves[0] + ''.join(' ' + node for node in added)
    transients = [row for row in rows if row.startswith('tranResponse tran ')]
    need(len(transients) == 1, 'Expected one transient analysis')
    stops = re.findall(r'\bstop=([^\s]+)', transients[0])
    need(len(stops) == 1 and float(stops[0]) == original_stop_s, 'Wrong original stop value')
    replacements[transients[0]] = re.sub(r'\bstop=\S+', 'stop=' + _number(new_stop_s), transients[0], count=1)
    clocks = (pulse('clk1_pre', PREAMP_ON_PS, OFF_PS), pulse('clk1_regenb', REGEN_ON_PS, OFF_PS, inverted=True))
    output = []
    for index, row in enumerate(rows):
        output.append(replacements.get(row, row))
        if index == after:
            output.extend(('', *new_cell, ''))
        if row == original:
            output.extend(clocks)
    return ('\n'.join(output) + '\n').encode('ascii'), dict(comparator_instances_replaced=1,
        added_subcircuit_definitions=1, complete_cdf_mos_cards_in_new_cell=19,
        original_output_mos_cards_preserved=4, original_output_caps_preserved=2,
        added_first_inverter_instances=2, parallel_pmos_latch_tail_copies=4,
        di_equalizers_added=0, independent_phase_sources_added=2, changed_original_pulse_rows=0,
        saved_nodes_added=len(added), added_saved_nodes=added, save_rows_changed=1, transient_rows_changed=1,
        preamp_midpoint_ps=PREAMP_ON_PS, regeneration_midpoint_ps=REGEN_ON_PS,
        common_phase_off_midpoint_ps=OFF_PS, phase_edge_ps=EDGE_S / 1e-12,
        original_stop_s=original_stop_s, new_stop_s=new_stop_s,
        original_comparator_marker_unchanged=True, other_six_comparators_unchanged=True,
        original_reference_and_decoder_unchanged=True,
        input_to_raw_sign='inp>inn -> di_p<di_n -> lat_p>lat_n -> x<y -> bx>by')
