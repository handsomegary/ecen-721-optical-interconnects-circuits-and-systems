"""Generate a standalone r5-derived, clocked 7-bit SAR slice diagnostic."""

from functools import lru_cache
import hashlib
import math
import os
from pathlib import Path
import re


VDD = .9
PERIOD = 1 / 1.75e9
PS = 1e-12
EDGE = 1 * PS
STROBE = .25 * PS
MODEL_TOKEN = '__pdk_root__'
R5_SHA256 = 'c9f576a9dbfb1afd6f8fdcb39a52039329231c3696bed01368c335c49b35e6d3'
R5_DEFAULT = Path(__file__).resolve().parent.parent / 'PAM4_PNSKEW_COMP_20261113' / 'r5_original'
UNIT = 1.4605585e-15
UNIT_SHUNT = .1879047e-15
BRIDGE = 2.0605472e-15
BRIDGE_SHUNT = .2120421e-15
WEIGHTS = (1, 2, 4, 1, 2, 4, 8)
BITS = tuple(range(6, -1, -1))
RESET_CLOCKS = {'M7', 'SP', 'SQ', 'SX', 'SY', 'MEQPQ', 'MEQXY'}


def number(value):
    return format(value, '.16g')


def timing(offset_ps):
    return offset_ps * PS


def mos(template, name, nodes):
    return f'{name} ({" ".join(nodes)}) {template}'


@lru_cache(maxsize=4)
def read_cdf(source):
    """Reuse exact r5 geometry and terminal parasitics for existing LVT devices."""
    payload = source.read_bytes()
    if hashlib.sha256(payload).hexdigest() != R5_SHA256:
        raise ValueError('Frozen r5 quiet.scs SHA256 mismatch')
    deck = payload.decode('ascii')
    body = re.search(r'^subckt COMPLOAD \(inp inn avdd bvdd\)\r?\n(.*?)^ends COMPLOAD\b',
                     deck, re.M | re.S)
    if body is None:
        raise ValueError('Frozen r5 COMPLOAD subcircuit missing')
    original = body[1].splitlines()
    comparator = []
    clocks = set()
    for line in original:
        match = re.fullmatch(r'(\w+) \(([^)]*)\) (.+)', line)
        if match is None:
            raise ValueError('Unexpected COMPLOAD device syntax')
        name, pins, template = match.groups()
        nodes = pins.split()
        if name in RESET_CLOCKS:
            if nodes[1] != '0':
                raise ValueError('A frozen comparator clock is no longer tied low')
            clocks.add(name)
            nodes[1] = 'clk'
        comparator.append(mos(template, name, nodes))
    if clocks != RESET_CLOCKS:
        raise ValueError('Frozen comparator clock device missing')
    cards = []
    for name, model in (('B0_SN0p', 'nmos_lvt'), ('B0_SP0p', 'pmos_lvt'),
                        ('BNbx', 'nmos_lvt'), ('BPbx', 'pmos_lvt')):
        match = re.search(r'^' + name + r' \([^)]*\) (' + model + r' [^\r\n]+)$', deck, re.M)
        if match is None:
            raise ValueError('Frozen r5 CDF device missing: ' + name)
        cards.append(match[1])
    return comparator, cards


def subcircuits(comparator, cards):
    ntg, ptg, n, p = cards
    # The four-terminal CDF transistor cards are unchanged. Two identical 1 um
    # pairs give the main switch 2 um per polarity while keeping finger parasitics.
    return [
        'subckt SAR_CMP (inp inn avdd bvdd clk bx by)', *comparator, 'ends SAR_CMP',
        'subckt SAR_TG (a b en enb vdd)',
        mos(ntg, 'MTN', ('a', 'en', 'b', '0')),
        mos(ptg, 'MTP', ('a', 'enb', 'b', 'vdd')), 'ends SAR_TG',
        'subckt SAR_INV (a y vdd)',
        mos(n, 'MN', ('y', 'a', '0', '0')),
        mos(p, 'MP', ('y', 'a', 'vdd', 'vdd')), 'ends SAR_INV',
        'subckt SAR_NAND (a b y vdd)',
        mos(n, 'MN1', ('y', 'a', 'nx', '0')),
        mos(n, 'MN2', ('nx', 'b', '0', '0')),
        mos(p, 'MP1', ('y', 'a', 'vdd', 'vdd')),
        mos(p, 'MP2', ('y', 'b', 'vdd', 'vdd')), 'ends SAR_NAND',
        'subckt SAR_NOR (a b y vdd)',
        mos(n, 'MN1', ('y', 'a', '0', '0')),
        mos(n, 'MN2', ('y', 'b', '0', '0')),
        mos(p, 'MP1', ('y', 'a', 'px', 'vdd')),
        mos(p, 'MP2', ('px', 'b', 'vdd', 'vdd')), 'ends SAR_NOR',
    ]


def pulse(name, midpoint_on, midpoint_off, inverted=False):
    val0, val1 = (VDD, 0) if inverted else (0, VDD)
    delay = timing(midpoint_on) - EDGE / 2
    width = timing(midpoint_off - midpoint_on) - EDGE
    return (f'V_{name} ({name} 0) vsource type=pulse val0={number(val0)} val1={number(val1)}'
            f' delay={number(delay)} rise={number(EDGE)} fall={number(EDGE)}'
            f' width={number(width)} period={number(PERIOD)}')


def input_drive(node, common, sign, differentials, stop):
    points = [(0, common + sign * differentials[0] / 2)]
    for index, differential in enumerate(differentials[1:], 1):
        before = (index - 1) * PERIOD + timing(557)
        points.append((before, points[-1][1]))
        points.append((before + timing(4), common + sign * differential / 2))
    points.append((stop, points[-1][1]))
    values = ' '.join(f'{number(time)} {number(value)}' for time, value in points)
    return f'V_{node} ({node} 0) vsource type=pwl wave=[{values}]'


def capacitance(name, nodes, value):
    return f'{name} ({" ".join(nodes)}) capacitor c={number(value)}'


def conversion_bottom(out, bit, side):
    if bit is None:
        return ['XDconv' + side + f' ({out} r{"hi" if side == "p" else "lo"} conv convb vdd) SAR_TG']
    ref_zero, ref_one = ('rhi', 'rlo') if side == 'p' else ('rlo', 'rhi')
    return [f'XRef{bit}{side}Z ({out} {ref_zero} c{bit}z cb{bit}z vdd) SAR_TG',
            f'XRef{bit}{side}O ({out} {ref_one} c{bit}o cb{bit}o vdd) SAR_TG']


def cdac(side):
    """One 4+3 split arm using measured N6/N8 MOM values as a linear model."""
    main, low = 'm' + side, 'l' + side
    lines = [capacitance('Cbridge' + side, (main, low), BRIDGE)]
    for label, top in (('main', main), ('low', low)):
        lines.append(capacitance('Cbridge_' + label + side, (top, '0'), BRIDGE_SHUNT))
    for bit in (*BITS, None):
        identifier = f'{bit}{side}' if bit is not None else 'd' + side
        bottom = 'b' + identifier
        top = main if bit is not None and bit >= 3 else low
        count = WEIGHTS[bit] if bit is not None else 1
        lines.extend([
            capacitance('Cunit' + identifier, (top, bottom), count * UNIT),
            capacitance('Ctop' + identifier, (top, '0'), count * UNIT_SHUNT),
            capacitance('Cbott' + identifier, (bottom, '0'), count * UNIT_SHUNT),
            f'XReset{identifier} ({bottom} rcm reset resetb vdd) SAR_TG',
            *conversion_bottom(bottom, bit, side),
        ])
    return lines


def nominal_reference(fullscale):
    """Set the untrimmed reference by the main-DAC gain of the 2x2 charge matrix."""
    cm = 15 * (UNIT + UNIT_SHUNT) + BRIDGE + BRIDGE_SHUNT
    cl = 8 * (UNIT + UNIT_SHUNT) + BRIDGE + BRIDGE_SHUNT
    coupling = UNIT * cl / (cm * cl - BRIDGE ** 2)
    # With opposite-polarity references on the two legs, a main-bank unit
    # (eight binary steps) changes the differential output by 2 D coupling.
    return fullscale / (32 * coupling), BRIDGE / cl


def schedule(differentials, codes):
    conversions = []
    for index, (differential, expected) in enumerate(zip(differentials, codes)):
        base = index * PERIOD
        trials = []
        for step, bit in enumerate(BITS):
            offset = 66 * step
            trials.append(dict(bit=bit, launch_s=base + timing(78 + offset),
                               pre_s=base + timing(115.5 + offset), compare_s=base + timing(116 + offset),
                               read_s=base + timing(141 + offset), trial_release_s=base + timing(143 + offset),
                               cmp_pair=[f'q{bit}p', f'q{bit}n']))
        conversions.append(dict(index=index, expected_code=expected, source_diff_V=differential,
                                sample_s=base + timing(67), trials=trials, end_s=base + timing(554),
                                code_pairs=[[f'bit{bit}', f'bit{bit}b'] for bit in BITS]))
    return conversions


def build(case, r5_deck=None):
    """Return a portable Spectre deck and deterministic conversion schedule."""
    cm = case['input_cm_V']
    fullscale = case['fullscale_Vppd']
    source_ohm = case['source_resistance_ohm']
    codes = case['pattern_codes']
    if not isinstance(codes, (tuple, list)) or not 1 <= len(codes) <= 32 or any(
            type(code) is not int or not 0 <= code < 128 for code in codes):
        raise ValueError('Provide 1 to 32 integer 7-bit stimulus codes')
    if any(not math.isfinite(value) for value in (cm, fullscale, source_ohm)):
        raise ValueError('Input common mode, full scale and source resistance must be finite')
    if not 0 < fullscale <= .2 or not 0 <= source_ohm <= 5000:
        raise ValueError('Unsupported full scale or per-side source resistance')
    if not fullscale / 4 < cm < VDD - fullscale / 4:
        raise ValueError('Nominal source code centers must fit within supply rails')
    if r5_deck is None:
        r5_deck = Path(os.environ.get('PAM4_C0_R5_ORIGINAL', R5_DEFAULT)) / 'quiet.scs'
    comparator, cards = read_cdf(Path(r5_deck).resolve())
    lsb = fullscale / 128
    differentials = [(code + .5 - 64) * lsb for code in codes]
    desired_stop = (len(codes) - 1) * PERIOD + timing(565)
    stop = math.ceil(desired_stop / STROBE) * STROBE
    ref_span, low_to_main_weight = nominal_reference(fullscale)
    lines = [
        'simulator lang=spectre',
        f'include "{MODEL_TOKEN}/models/spectre/pdk_toplevel.scs" section=tt',
        'simulatorOptions options temp=25 tnom=25 reltol=1e-4 vabstol=1u iabstol=1p',
        '// One TT SAR slice. Ideal clock, source and references. Native LVT switches and logic.',
        '// Seven independent clocked r5 StrongARM latches retain the decisions until readout.',
        '// Measured-value linear MOM equivalent. No calibration, interleaver or reference driver.',
        *subcircuits(comparator, cards),
        f'VDD (vdd 0) vsource dc={number(VDD)}',
        'V_RCM (rcm 0) vsource dc=0.45',
        f'V_RHI (rhi 0) vsource dc={number(.45 + ref_span/2)}',
        f'V_RLO (rlo 0) vsource dc={number(.45 - ref_span/2)}',
        pulse('track', 65, 569, inverted=True), pulse('trackb', 65, 569),
        pulse('lowtrack', 55, 569, inverted=True), pulse('lowtrackb', 55, 569),
        pulse('reset', 69, 566, inverted=True), pulse('resetb', 69, 566),
        pulse('conv', 73, 558), pulse('convb', 73, 558, inverted=True),
    ]
    for side, sign in (('p', 1), ('n', -1)):
        source = 'src' + side
        lines.append(input_drive(source, cm, sign, differentials, stop))
        if source_ohm:
            lines.append(f'R_in{side} ({source} in{side}) resistor r={number(source_ohm)}')
            source = 'in' + side
        lines.extend([f'XTrack{side}A (m{side} {source} track trackb vdd) SAR_TG',
                      f'XTrack{side}B (m{side} {source} track trackb vdd) SAR_TG',
                      f'XLowTrack{side} (l{side} {source} lowtrack lowtrackb vdd) SAR_TG',
                      *cdac(side)])
    saved = ['srcp', 'srcn', 'mp', 'mn', 'lp', 'ln', 'track', 'lowtrack', 'reset', 'conv']
    if source_ohm:
        saved.extend(['inp', 'inn'])
    for step, bit in enumerate(BITS):
        offset = 66 * step
        lines.extend([
            pulse(f'trial{bit}', 78 + offset, 143 + offset),
            pulse(f'clk{bit}', 116 + offset, 560),
            f'XCMP{bit} (mp mn vdd vdd clk{bit} q{bit}p q{bit}n) SAR_CMP',
            f'XBitb{bit} (trial{bit} q{bit}p bit{bit}b vdd) SAR_NOR',
            f'XBit{bit} (bit{bit}b bit{bit} vdd) SAR_INV',
            f'XZb{bit} (conv bit{bit}b cb{bit}z vdd) SAR_NAND',
            f'XZ{bit} (cb{bit}z c{bit}z vdd) SAR_INV',
            f'XOb{bit} (conv bit{bit} cb{bit}o vdd) SAR_NAND',
            f'XO{bit} (cb{bit}o c{bit}o vdd) SAR_INV',
        ])
        saved.extend([f'clk{bit}', f'trial{bit}', f'q{bit}p', f'q{bit}n', f'bit{bit}', f'bit{bit}b'])
    lines.extend([
        'saveOptions options save=selected currents=selected',
        'save ' + ' '.join(saved),
        f'tranResponse tran stop={number(stop)} maxstep=200f errpreset=conservative'
        f' strobeperiod={number(STROBE)} strobeoutput=strobeonly',
    ])
    metadata = dict(vdd_V=VDD, lsb_V=lsb, period_s=PERIOD, strobe_s=STROBE, stop_s=stop,
                    input_pair=['srcp', 'srcn'], dac_pair=['mp', 'mn'], low_pair=['lp', 'ln'],
                    input_cm_V=cm, fullscale_Vppd=fullscale, source_resistance_ohm=source_ohm,
                    nominal_reference_span_V=ref_span, nominal_low_to_main_unit_weight=low_to_main_weight,
                    bottom_reset_common_mode_V=.45, main_track_close_s=timing(65),
                    low_track_close_s=timing(55), source_deck_sha256=R5_SHA256,
                    saved_signals=saved, conversions=schedule(differentials, codes))
    return '\n'.join(lines) + '\n', metadata
