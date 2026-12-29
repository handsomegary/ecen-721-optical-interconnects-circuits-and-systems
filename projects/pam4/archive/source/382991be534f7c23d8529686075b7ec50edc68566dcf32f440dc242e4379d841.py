"""Two independent physical changes to the primary sampler of a measured CML parent."""

from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
BASE_NAME = 'PAM4_TI112_FRONTEND_FIX_TT_20261126'
BASE_MANIFEST = '84bdc36fb9b832e811a445b660b0f701c0b8592babcc37b20678b5480b5d1792'
STIMULI = ('plateau', 'alternate', 'multilevel')
CASE_IDS = tuple(range(6))
CML_GROUP_IDS = tuple(range(6))


@lru_cache(maxsize=1)
def base_package():
    path = Path(os.environ.get('PAM4_TI112_PACKAGE', HERE.parent / BASE_NAME)).resolve(strict=True)
    manifest = (path / 'SHA256SUMS.txt').read_bytes()
    if sha256(manifest).hexdigest() != BASE_MANIFEST:
        raise ValueError('Unexpected TI112 parent manifest')
    for row in manifest.decode('ascii').splitlines():
        pin, name = row.split('  ', 1)
        if Path(name).name != name or sha256((path / name).read_bytes()).hexdigest() != pin:
            raise ValueError('Unexpected TI112 parent member: ' + name)
    return path


@lru_cache(maxsize=1)
def parent_design():
    spec = spec_from_file_location('_ti112_hold_parent_design', base_package() / 'ti_design.py')
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def case_ids():
    return CASE_IDS


def case_spec(cml_group_index, case_index):
    if type(cml_group_index) is not int or cml_group_index not in CML_GROUP_IDS:
        raise ValueError('Unknown parent CML group')
    if type(case_index) is not int or case_index not in CASE_IDS:
        raise ValueError('Unknown hold-memory case')
    variant, history = divmod(case_index, len(STIMULI))
    source_index = cml_group_index * len(STIMULI) + history
    parent = parent_design().case_spec(source_index)
    if (parent['stimulus'], parent['source_ohm'], parent['hold_fF']) != (STIMULI[history], 1, 5):
        raise ValueError('Unexpected parent history or primary front end')
    count, cap, suffix = ((2, 5, 'TG2_C5'), (1, 2.5, 'TG1_C2p5'))[variant]
    return dict(parent, index=case_index, parent_case_index=source_index,
                cml_group_index=cml_group_index, parent_hardware_group=parent['hardware_group'],
                primary_tg_parallel=count, hold_fF=cap, hardware_group=parent['hardware_group']+'_'+suffix)


def _edit_sampler(data, case):
    # Match only named primary devices. The CML, replica branches, SAR, clocks,
    # voltage sources and sampler bleed resistors remain outside this edit.
    changed = set()
    duplicate_gates = case['primary_tg_parallel'] == 2
    if duplicate_gates:
        pattern = rb'^(MTI1([NP])([0-7])([pn])) (\([^\r\n()]+\)) ([^\r\n]+)$'
    else:
        pattern = rb'^(CTI1([0-7])([pn])) (\([^\r\n()]+\)) ([^\r\n]+)$'

    def replace(match):
        name = match[1]
        if name in changed:
            raise ValueError('Duplicate primary sampler element')
        changed.add(name)
        if duplicate_gates:
            kind, bank, side, pins = match.group(2, 3, 4, 5)
            clk = b'ti_phi1_' if kind == b'N' else b'ti_phi1b_'
            bulk = b'0' if kind == b'N' else b'vdd'
            expected = b'(' + b' '.join([b'ti_h1'+side+bank, clk+bank, b'ti_bus'+side, bulk]) + b')'
            if pins != expected:
                raise ValueError('Primary TG connectivity differs')
            # Reuse the complete original device card, including its intrinsic
            # and junction capacitances. Only the new instance name differs.
            return match[0] + b'\n' + name + b'_hold2' + match[0][len(name):]
        bank, side, pins, original_value = match.group(2, 3, 4, 5)
        if pins != b'(ti_h1'+side+bank+b' 0)' or original_value != b'capacitor c=5e-15':
            raise ValueError('Primary hold capacitor differs')
        return name + b' ' + pins + b' capacitor c=2.5e-15'

    if b'_hold2 ' in data:
        raise ValueError('Unexpected existing primary TG replica')
    result = re.sub(pattern, replace, data, flags=re.M)
    if len(changed) != (32 if duplicate_gates else 16):
        raise ValueError('Incomplete primary sampler edit')
    return result


def build(cml_group_index, case_index):
    case = case_spec(cml_group_index, case_index)
    source_index = case['parent_case_index']
    original, parent = parent_design().build(source_index)
    parent_pin = sha256(original).hexdigest()
    pins = json.loads((base_package() / 'AUTHORIZATION.json').read_bytes())['portable_sha256']
    if pins[str(source_index)] != parent_pin or parent['portable_sha256'] != parent_pin:
        raise ValueError('Unrecognized parent physical input')
    data = _edit_sampler(original, case)
    meta = deepcopy(parent)
    meta['portable_sha256'] = sha256(data).hexdigest()
    meta['diagnostic']['case'] = case
    meta['diagnostic']['parent_portable_sha256'] = parent_pin
    return data, meta
