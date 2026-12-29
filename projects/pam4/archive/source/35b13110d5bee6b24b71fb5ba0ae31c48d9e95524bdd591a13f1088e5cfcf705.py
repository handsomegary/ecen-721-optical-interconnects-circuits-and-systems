"""TT handoff load, degeneration and drive on the loaded 8-by-8 R5 front end."""

from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import math
import os
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
WIN_MANIFEST = '8536536f9d049baaf03e5f119ae344183709f9599f068d7534d344530f8de644'
WIN_INPUT = 'c31b89fd50406dbff7e9b5a97167b3a42d981f87209886cf5d8cbf7a7f68cf6e'
R5_INPUT = 'c9f576a9dbfb1afd6f8fdcb39a52039329231c3696bed01368c335c49b35e6d3'
UI = 1 / 112e9
BANK = 8 * UI
FRAME = 64 * UI
EDGE = 1e-12
APERTURE = 38e-12
STIMULI = ('plateau', 'alternate', 'multilevel')
# Each tuple is (load in ohms per cell, degeneration in ohms per cell, cell count).
# The middle load brackets the measured common-mode target with its two neighbors.
GROUPS = ((1000, 250, 1), (1100, 250, 1), (1200, 250, 1),
          (1100, 125, 1), (1100, 250, 2), (1100, 125, 2))
CASES = tuple((group, stim) for group in GROUPS for stim in STIMULI)


def case_ids():
    return tuple(range(len(CASES)))


def case_spec(index):
    if type(index) is not int or index not in case_ids():
        raise ValueError('Unknown TI112 handoff case')
    (load, deg, cells), stimulus = CASES[index]
    return dict(index=index, stimulus=stimulus, source_ohm=1, hold_fF=5,
                hardware_group=f'L{load}_D{deg}_X{cells}', load_per_cell_ohm=load,
                degeneration_ohm=deg, parallel_cells=cells)


def _load(directory, name):
    spec = spec_from_file_location('_ti112_parent_' + name, directory / (name + '.py'))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def prior():
    directory = Path(os.environ.get('PAM4_SAR7_FINE_PACKAGE',
                     HERE.parent / 'PAM4_SAR7_B0_BALANCED_TT_20261121')).resolve(strict=True)
    manifest = (directory / 'SHA256SUMS.txt').read_bytes()
    if sha256(manifest).hexdigest() != WIN_MANIFEST:
        raise ValueError('Unexpected winning slice package')
    for line in manifest.decode('ascii').splitlines():
        pin, name = line.split('  ', 1)
        if Path(name).name != name or sha256((directory/name).read_bytes()).hexdigest() != pin:
            raise ValueError('Changed winning package member')
    original = sys.modules.get('fine_design')
    try:
        sys.modules['fine_design'] = _load(directory, 'fine_design')
        return _load(directory, 'fine_run')
    finally:
        if original is None:
            sys.modules.pop('fine_design', None)
        else:
            sys.modules['fine_design'] = original


@lru_cache(maxsize=1)
def parents():
    base, meta = prior().fine_design.build(3)
    if sha256(base).hexdigest() != WIN_INPUT:
        raise ValueError('Winning portable input changed')
    directory = Path(os.environ.get('PAM4_C0_R5_ORIGINAL',
                     HERE.parent / 'PAM4_PNSKEW_COMP_20261113' / 'r5_original'))
    r5 = (directory / 'quiet.scs').read_bytes()
    if sha256(r5).hexdigest() != R5_INPUT:
        raise ValueError('R5 original changed')
    return base.decode('ascii'), meta, r5.decode('ascii')


def _element(text, name):
    matches = re.findall(r'^' + re.escape(name) + r' \(([^)]+)\) ([^\r\n]+)$',
                         text.replace('\r\n','\n'), flags=re.M)
    if len(matches) != 1:
        raise ValueError('Missing or ambiguous physical source element: ' + name)
    return matches[0]


def _pwl(name, node, points):
    # Match the line continuation used by the proven R5 source. Keep whole
    # time/value pairs together even for the long neighboring-slot patterns.
    pairs = [f'{t:.16g} {v:.16g}' for t, v in points]
    continuation = ' ' + chr(92) + '\n  '
    samples = continuation.join(' '.join(pairs[i:i+16]) for i in range(0, len(pairs), 16))
    return f'{name} ({node} 0) vsource type=pwl wave=[{samples}]'


def clock_points(open_s, duration, period, stop):
    """Exact periodic linear-edge waveform clipped at simulation time zero."""
    events = []
    for q in range(-2, math.ceil(stop / period) + 2):
        start = q * period + open_s
        end = start + duration
        events.extend(((start-EDGE/2, 0.), (start+EDGE/2, .9), (end-EDGE/2, .9), (end+EDGE/2, 0.)))
    before = [(t,v) for t,v in events if t <= 0]
    after = [(t,v) for t,v in events if t > 0]
    t0, v0 = before[-1]
    t1, v1 = after[0]
    initial = v0 + (v1-v0)*(-t0)/(t1-t0)
    # Keep the first point beyond stop as well; the end may be inside a slew.
    end = next(i for i,(t,v) in enumerate(after) if t >= stop)
    return [(0.,initial), *after[:end+1]]


def _clocks(lines, node, bar, opened, duration, period, stop):
    points = clock_points(opened, duration, period, stop)
    lines.append(_pwl('V'+node, node, points))
    lines.append(_pwl('V'+bar, bar, [(t, .9-v) for t,v in points]))


def _slot_code(slot, mode, expected):
    q, lane = divmod(slot, 64)
    if lane == 0:
        return expected[min(max(q, 0), len(expected)-1)]
    if mode == 'alternate':
        return 127 if (slot + q) % 2 else 0
    # Fixed sequence of 7-bit codes. xorshift mixes adjacent slots and frames.
    x = (slot + 12345) & 0xffffffff
    x = (x ^ (x << 13)) & 0xffffffff
    x ^= x >> 17
    x = (x ^ (x << 5)) & 0xffffffff
    return x & 127


def stimulus_points(wave, mode):
    """Continuous transitions centered between 112-GS/s apertures; selected slots retain original codes."""
    expected = [row['expected_code'] for row in wave['conversions']]
    dt = 2e-12
    def target(n):
        return (_slot_code(n, mode, expected) - 63.5)*wave['lsb_V']
    first_slot = math.floor(-APERTURE/UI + .5)
    previous = target(first_slot)
    points = [(0., previous)]
    for slot in range(first_slot + 1, math.ceil((wave['stop_s']-APERTURE)/UI)+2):
        transition = APERTURE + (slot-.5)*UI
        next_value = target(slot)
        if previous != next_value:
            points.extend(((transition-dt/2,previous),(transition+dt/2,next_value)))
        previous = next_value
    if any(t2 <= t1 for (t1,_),(t2,_) in zip(points,points[1:])):
        raise ValueError('Invalid dynamic slot history')
    return points


def _proxy(base):
    # Copy the actual bridge, bottom capacitance and top parasitics per side.
    # Proxy bottoms are held at constant reference CM; inactive converter kickback is not emulated.
    lines = ['subckt TIProxy (out tm tmb tl tlb supply refcm)',
             'XTIM1 (m out tm tmb supply) SAR_TG', 'XTIM2 (m out tm tmb supply) SAR_TG',
             'XTIL (l out tl tlb supply) SAR_TG']
    for prefix in ('bridge','bridge_main','bridge_low',*('unit'+b for b in '6543210d'),
                   *('top'+b for b in '6543210d')):
        ports, value = _element(base, 'C'+prefix+'p')
        names = ports.split()
        first = {'mp':'m','lp':'l'}[names[0]]
        second = {'lp':'l','0':'0'}.get(names[1], 'refcm')
        if second=='refcm' and re.fullmatch(r'b[0-6d]p',names[1]) is None:
            raise ValueError('Unrecognized CDAC capacitor connection')
        lines.append(f'C{prefix} ({first} {second}) {value}')
    lines.append('ends TIProxy')
    return lines


def _front_end(base, r5, wave, case):
    # Clone the exact R5 MOS geometric cards, including their diffusion parasitics.
    templates = {kind:_element(r5, name)[1] for kind,name in
                 [('switch_n','XSN0p'),('switch_p','XSP0p'),('cml_in','B0_Fp'),('cml_tail','B0_Tp')]}
    frozen = {'XCH0p':'capacitor c=5e-15','RB0_Lp':'resistor r=500',
              'B0_RDEG':'resistor r=250','VNBIAS':'vsource dc=0.5'}
    if any(_element(r5,name)[1] != value for name,value in frozen.items()):
        raise ValueError('Wrong R5 CML or master configuration')
    lines = _proxy(base) + ['VTIbias (ti_nb 0) vsource dc=0.5']
    lines.extend(f'RTIin{s} (src{s} ti_bus{s}) resistor r={case["source_ohm"]}' for s in 'pn')
    cells = case['parallel_cells']
    load = case['load_per_cell_ohm'] / cells
    deg = case['degeneration_ohm']
    cap = case['hold_fF']
    stop = wave['stop_s']
    # Source track opens 2.42857 ps before this SAR frame. Extract midpoint
    # duration from the original sources instead of rounding the shift in ps.
    def track_open(name):
        _, val = _element(base, name)
        parm = {k:float(v) for k,v in re.findall(r'(delay|width|rise|fall|period)=([\d.e+-]+)', val)}
        return parm['delay']+parm['rise']+parm['width']+parm['fall']/2-parm['period']
    opened, opened_low = track_open('V_track'), track_open('V_lowtrack')
    for g in range(8):
        ck, bar = f'ti_phi1_{g}', f'ti_phi1b_{g}'
        _clocks(lines,ck,bar,APERTURE-BANK/2+g*UI,BANK/2,BANK,stop)
        for s, other in [('p','n'),('n','p')]:
            master, bus = f'ti_h1{s}{g}', f'ti_bus{s}'
            # Positive input to a common-source gate lowers that drain; cross
            # the pair physically to restore the SAR's original polarity.
            out = 'in'+other if g==0 else f'ti_buf{other}{g}'
            lines.extend([f'MTI1N{g}{s} ({master} {ck} {bus} 0) '+templates['switch_n'],
                          f'MTI1P{g}{s} ({master} {bar} {bus} vdd) '+templates['switch_p'],
                          f'CTI1{g}{s} ({master} 0) capacitor c={cap}e-15',
                          f'RTI1{g}{s} ({master} {bus}) resistor r=1T',
                          f'RTIload{g}{s} (vdd {out}) resistor r={load:g}'])
            # Replicate the complete analog branch including load on the held
            # input. Each cell retains its own sources, tails and degeneration.
            for cell in range(cells):
                em = f'ti_emit{s}{g}_{cell}'
                lines.extend([f'MTIin{g}{s}_{cell} ({out} {master} {em} 0) '+templates['cml_in'],
                              f'MTItail{g}{s}_{cell} ({em} ti_nb 0 0) '+templates['cml_tail']])
        for cell in range(cells):
            lines.append(f'RTIdeg{g}_{cell} (ti_emitp{g}_{cell} ti_emitn{g}_{cell}) resistor r={deg}')
        for branch in range(8):
            lane = 8*branch+g
            if lane == 0:
                continue
            ck2, kb2, cl, kl = (f'ti_{name}_{lane}' for name in ('tm','tmb','tl','tlb'))
            _clocks(lines, ck2,kb2,opened+lane*UI,wave['main_track_close_s']-opened,FRAME,stop)
            _clocks(lines, cl,kl,opened_low+lane*UI,wave['low_track_close_s']-opened_low,FRAME,stop)
            for s in 'pn':
                out = 'in'+s if g==0 else f'ti_buf{s}{g}'
                lines.append(f'XTIproxy{lane}{s} ({out} {ck2} {kb2} {cl} {kl} vdd rcm) TIProxy')
    return '\n'.join(lines)


def build(index):
    case = case_spec(index)
    stimulus = case['stimulus']
    base, parent, r5 = parents()
    meta = deepcopy(parent)
    wave = meta['wave']
    if (len(wave['conversions']) != 12 or not math.isclose(wave['period_s'],FRAME,rel_tol=1e-14)
            or len(set(wave['saved_signals'])) != len(wave['saved_signals'])):
        raise ValueError('Unexpected winning acquisition protocol')
    block = _front_end(base, r5, wave, case)
    data = base
    for side in 'pn':
        anchor = f'R_in{side} (src{side} in{side}) resistor r=1\n'
        if data.count(anchor) != 1:
            raise ValueError('Missing unique winning source boundary')
        data = data.replace(anchor, (block+'\n') if side=='p' else '')
    if stimulus != 'plateau':
        points = stimulus_points(wave, stimulus)
        for side, polarity in [('p',1),('n',-1)]:
            src = 'src'+side
            signal = [(t,wave['input_cm_V']+polarity*v/2) for t,v in points]
            source_text = _pwl('V_'+src,src,signal)
            data, count = re.subn(r'^V_'+src+r' \([^\n]+$',lambda _:source_text,data,flags=re.M)
            if count != 1:
                raise ValueError('Missing unique differential source')
    extra = ['ti_busp','ti_busn','ti_h1p0','ti_h1n0',*(f'ti_phi1_{g}' for g in range(8))]
    data,n = re.subn(r'^(save .+)$', lambda m:m[0]+' '+' '.join(extra),data,flags=re.M)
    if n!=1 or set(extra) & set(wave['saved_signals']):
        raise ValueError('Unexpected probe list')
    wave['saved_signals'] += extra
    wave['source_resistance_ohm'] = case['source_ohm']
    portable = data.encode('ascii')
    meta['portable_sha256'] = sha256(portable).hexdigest()
    meta['diagnostic'] = dict(case=case,
        cml=dict(supply_V=wave['vdd_V'], tail_gate_bias_V=0.5, target_common_mode_V=wave['input_cm_V'],
                 load_per_output_ohm=case['load_per_cell_ohm']/case['parallel_cells'],
                 source_degeneration_per_pair_ohm=case['degeneration_ohm'],
                 pairs_per_bank=case['parallel_cells']),
        aperture_s=[APERTURE+i*FRAME for i in range(12)],
        track_close_s=[wave['main_track_close_s']+i*FRAME for i in range(12)],
        low_track_close_s=[wave['low_track_close_s']+i*FRAME for i in range(12)],
        source_targets_V=[c['source_diff_V'] for c in wave['conversions']],
        master_clock_node='ti_phi1_0', master_clock_nodes=[f'ti_phi1_{g}' for g in range(8)],
        track_clock_node='track', low_track_clock_node='lowtrack',
        source_pair=['srcp','srcn'],bus_pair=['ti_busp','ti_busn'],primary_hold_pair=['ti_h1p0','ti_h1n0'],
        handoff_pair=['inp','inn'],slot_s=UI,bank_period_s=BANK, active_bank=0, active_branch=0,
        winner_portable_sha256=WIN_INPUT, r5_original_sha256=R5_INPUT)
    return portable,meta

