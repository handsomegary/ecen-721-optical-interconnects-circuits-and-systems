"""Matched second-account TT controls for the primary sampler NMOS/PMOS balance."""
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
GRID1_NAME = 'PAM4_TI112_LONG_TT_20261127'
GRID1_MANIFEST = '0ceee3a635324f0ef2efac96b8a351a858ee5ef76a81239fedf094094a697701'
CASES_PER_STAGE = 108
CASE_IDS = tuple(range(2 * CASES_PER_STAGE))
STIMULI = ('plateau', 'alternate', 'multilevel')
STAGES = ('A', 'B')


@lru_cache(maxsize=1)
def _grid1_inputs():
    """Verify the portable first-account package locally; no first-account run is required."""
    directory = Path(os.environ.get('PAM4_GRID1_PACKAGE', HERE.parent / GRID1_NAME)).resolve(strict=True)
    manifest = (directory / 'SHA256SUMS.txt').read_bytes()
    if sha256(manifest).hexdigest() != GRID1_MANIFEST:
        raise ValueError('Unexpected balanced-grid manifest')
    for row in manifest.decode('ascii').splitlines():
        pin, name = row.split('  ', 1)
        if name != Path(name).name or sha256((directory / name).read_bytes()).hexdigest() != pin:
            raise ValueError('Changed balanced-grid package member')
    pins = json.loads((directory / 'AUTHORIZATION.json').read_bytes())['portable_sha256']
    if set(pins) != {str(i) for i in CASE_IDS} or len(set(pins.values())) != len(CASE_IDS):
        raise ValueError('Incomplete balanced-grid portable inventory')
    return directory, pins


@lru_cache(maxsize=1)
def grid1_design():
    directory, _ = _grid1_inputs()
    spec = spec_from_file_location('_sampler_balance_control_design', directory / 'grid_design.py')
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def prior_input_hashes():
    _, pins = _grid1_inputs()
    old = grid1_design().prior_input_hashes()
    if len(old) != 87 or old.intersection(pins.values()):
        raise ValueError('Historical and balanced input inventories differ')
    return old.union(pins.values())


def case_ids():
    return CASE_IDS


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError('Unknown sampler-balance case')
    stage, control_index = divmod(index, CASES_PER_STAGE)
    base = grid1_design().case_spec(control_index).copy()
    parallel = base.pop('primary_tg_parallel')
    if (base['stage'] != 'A' or base['load_per_cell_ohm'] != 1100 or parallel not in (2, 3)
            or base['stimulus'] != STIMULI[index % 3]):
        raise ValueError('Unexpected balanced control')
    nmos, pmos = (parallel, parallel - 1) if stage == 0 else (parallel - 1, parallel)
    label = (f"L1100_D{base['degeneration_ohm']}_X{base['parallel_cells']}"
             f"_N{nmos}P{pmos}_C{base['hold_fF']:g}").replace('.', 'p')
    return dict(base, index=index, stage=STAGES[stage], group_index=index // 3,
                hardware_group=label, balanced_hardware_group=base['hardware_group'],
                balanced_control_index=control_index, mirror_case_index=(index + CASES_PER_STAGE) % len(CASE_IDS),
                primary_nmos_parallel=nmos, primary_pmos_parallel=pmos, balanced_tg_parallel=parallel)


def _remove_one_replica(data, kind, parallel):
    """Drop exactly one replica on both sides of every bank, keeping its balanced partner."""
    expected_names = {f'MTI1{kind}{bank}{side}'.encode('ascii') for bank in range(8) for side in 'pn'}
    pattern = re.compile(rb'^(MTI1' + kind.encode('ascii') + rb'[0-7][pn])_hold' +
                         str(parallel).encode('ascii') + rb' ([^\n\r]+)\n', re.M)
    originals = dict(re.findall(rb'^(MTI1' + kind.encode('ascii') + rb'[0-7][pn]) ([^\n\r]+)$', data, re.M))
    seen = set()
    def remove(match):
        name, connections = match.groups()
        if name in seen or originals.get(name) != connections:
            raise ValueError('Sampler replica differs from its original device')
        seen.add(name)
        return b''
    result = pattern.sub(remove, data)
    if seen != expected_names or set(originals) != expected_names:
        raise ValueError('Incomplete primary sampler')
    return result


def build(index):
    settings = case_spec(index)
    control_index = settings['balanced_control_index']
    balanced, meta = grid1_design().build(control_index)
    control_pin = sha256(balanced).hexdigest()
    if control_pin != _grid1_inputs()[1][str(control_index)] or control_pin != meta['portable_sha256']:
        raise ValueError('Balanced physical input differs from its sealed authorization')
    kind = 'P' if settings['stage'] == 'A' else 'N'
    data = _remove_one_replica(balanced, kind, settings['balanced_tg_parallel'])
    pin = sha256(data).hexdigest()
    if pin in prior_input_hashes():
        raise ValueError('Duplicate historical portable input')
    # grid1_design.build returns fresh independent metadata for every call.
    meta['portable_sha256'] = pin
    meta['diagnostic'].update(case=settings, balanced_control_sha256=control_pin)
    return data, meta

