"""Matched removal of seven secondary sampler loads from one selected CML bank."""

from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path


HERE = Path(__file__).resolve().parent
BASE_NAME = 'PAM4_TI112_FRONTEND_FIX_TT_20261126'
BASE_MANIFEST = '84bdc36fb9b832e811a445b660b0f701c0b8592babcc37b20678b5480b5d1792'
CML_GROUP_IDS = tuple(range(6))
STIMULI = ('plateau', 'alternate', 'multilevel')
CASE_IDS = tuple(range(len(STIMULI)))


@lru_cache(maxsize=1)
def base_package():
    directory = Path(os.environ.get('PAM4_TI112_PACKAGE', HERE.parent / BASE_NAME)).resolve(strict=True)
    manifest = (directory / 'SHA256SUMS.txt').read_bytes()
    if sha256(manifest).hexdigest() != BASE_MANIFEST:
        raise ValueError('Unexpected original CML manifest')
    for line in manifest.decode('ascii').splitlines():
        pin, name = line.split('  ', 1)
        if Path(name).name != name or sha256((directory / name).read_bytes()).hexdigest() != pin:
            raise ValueError('Changed original CML package member: ' + name)
    return directory


@lru_cache(maxsize=1)
def parent_design():
    spec = spec_from_file_location('_load_diag_original_design', base_package() / 'ti_design.py')
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def case_ids():
    return CASE_IDS


def case_spec(cml_group_index, case_index):
    if type(cml_group_index) is not int or cml_group_index not in CML_GROUP_IDS:
        raise ValueError('Unknown CML hardware group')
    if type(case_index) is not int or case_index not in CASE_IDS:
        raise ValueError('Unknown diagnostic history')
    parent_index = len(STIMULI) * cml_group_index + case_index
    original = parent_design().case_spec(parent_index)
    if (original['stimulus'], original['source_ohm'], original['hold_fF']) != (STIMULI[case_index], 1, 5):
        raise ValueError('Unexpected original sampler or input history')
    group = original['hardware_group']
    return dict(original, index=case_index, parent_case_index=parent_index, cml_group_index=cml_group_index,
                parent_hardware_group=group, hardware_group=group+'_BANK0_NO_PROXY',
                selected_bank_proxy_branches=0, other_bank_proxy_branches=56, diagnostic_only=True)


def _remove_bank0_proxies(data):
    # These are the exact frozen parent connections. Reject missing, rewired or
    # duplicated branches rather than silently changing an unintended load.
    for lane in range(8, 64, 8):
        for side in ('p', 'n'):
            prefix = f'\nXTIproxy{lane}{side} '.encode('ascii')
            card = (f'(in{side} ti_tm_{lane} ti_tmb_{lane} ti_tl_{lane} ti_tlb_{lane} '
                    'vdd rcm) TIProxy\n').encode('ascii')
            if data.count(prefix) != 1 or prefix + card not in data:
                raise ValueError('Unexpected selected-bank secondary sampler topology')
            data = data.replace(prefix + card, b'\n', 1)
    return data


def build(cml_group_index, case_index):
    spec = case_spec(cml_group_index, case_index)
    idx = spec['parent_case_index']
    original, parent = parent_design().build(idx)
    original_pin = sha256(original).hexdigest()
    auth = json.loads((base_package() / 'AUTHORIZATION.json').read_bytes())
    if auth['portable_sha256'][str(idx)] != original_pin or original_pin != parent['portable_sha256']:
        raise ValueError('Unrecognized original CML input')
    reduced = _remove_bank0_proxies(original)
    meta = deepcopy(parent)
    meta['portable_sha256'] = sha256(reduced).hexdigest()
    meta['diagnostic']['case'] = spec
    meta['diagnostic']['parent_portable_sha256'] = original_pin
    return reduced, meta
