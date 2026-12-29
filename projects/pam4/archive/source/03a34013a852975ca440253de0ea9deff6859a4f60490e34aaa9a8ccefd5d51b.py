"""Two full-load, matched TT arrays for the primary sampler and CML driver."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from itertools import product
import json
import os
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
STIMULI = ('plateau', 'alternate', 'multilevel')
STAGES = ('A', 'B')
# Tuples are per-cell load and degeneration, parallel CML cells and primary
# transmission gates, and primary hold capacitance in fF. Each triple keeps
# these values fixed across plateau, alternate and multilevel.
GROUPS_A = tuple(product((1100,), (125, 250), (3, 4, 6), (2, 3), (2.5, 5, 7.5)))
GROUPS_B = tuple(product((1060, 1140), (250,), (3, 4, 6), (2, 3), (2.5, 5, 7.5)))
GROUPS = GROUPS_A + GROUPS_B
CASES_PER_STAGE = len(GROUPS_A) * len(STIMULI)
CASE_IDS = tuple(range(len(GROUPS) * len(STIMULI)))

DRIVE_NAME = 'PAM4_TI112_FULL_LOAD_DRIVE_TT_20261126'
DRIVE_DESIGN_SHA = 'a92d9bb09816981e694be93b3e6fcc8cf9bf981860231388948de2290081dc09'
# The first batch's archived pins are embedded because this older frontend
# package is not needed on Olympus to build any of the current decks.
ORIGINAL_PINS = (
    'af590fe640fdc957ac8c940026083a3d6d9f10964b9e7e5948df5d07ef51fc05',
    'c5f01bbba26cc41ae72ad088859a4484416d8b1e418b710d6febe31c9f74c9a1',
    'e2c897285a19711b367fea38071b36478f65f2351084b0ff2efdb91e9fdf4736',
    '6de2191829802f8bd155989cf8642be58785b11a9d0513c6a9def15e62ec2118',
    '329d33d0d54090a2e0645ff0dc304bcb0cfc9ccd0463e704d913fb2c418e2026',
    '517bb9ad62eca8c8df65e467debee05b14b3b8b7b844cff54d2791828c4015e1',
    '07f20ba0aaa46ecfe2841c8e00011344eda5b3c204d5c771035f6d15b76eaf34',
    '95afdfa6f45e39f2f47255ca569deef4b4dafed40dfceab62bf8a8fd88586342',
    'fc26bd3adcd5368251ee029836a0daf78cc82473a5de05941611d1554f804adb',
    '1b8bca64db11d00c4935f4993e098b681ab86895986e3da3a335239877add035',
    '8db4a99101e9c7bcd9befc19062e6cf2f4f317d068cb401f456e924f5d435971',
    '89ae4982c97dbb7e6bd70c7efec8e646ed079146ef844bf645cff52494f667d7',
)
PRIOR_PACKAGES = (
    ('PAM4_TI112_PACKAGE', 'PAM4_TI112_FRONTEND_FIX_TT_20261126',
     '6cff62440fd2e6479e89e4cba81e64de82ebe8a962c8f8b9686d80cb5dab23af'),
    ('PAM4_HOLD_PACKAGE', 'PAM4_TI112_HOLD_MEMORY_TT_20261126',
     '457b2c156498df75af71a66ea269402d3486ce04e353747f5fb012f2a73fb632'),
    ('PAM4_LOAD_PACKAGE', 'PAM4_TI112_CML_LOAD_DIAGNOSTIC_TT_20261126',
     '38b4720275caaf374bb1b611a6b036d27f440e87af862bfa96d5d80cdb9df95c'),
    ('PAM4_DRIVE_PACKAGE', DRIVE_NAME,
     '67612eda4bdec55cc5e3fb6eb3abb4b74c9193acdf6e9e5cb996565bd1fadef8'),
)


@lru_cache(maxsize=1)
def prior_input_hashes():
    hashes = set(ORIGINAL_PINS)
    for variable, name, checksum in PRIOR_PACKAGES:
        directory = Path(os.environ.get(variable, HERE.parent / name))
        data = (directory / 'AUTHORIZATION.json').read_bytes()
        if sha256(data).hexdigest() != checksum:
            raise ValueError('Changed prior input authorization: ' + name)
        for item in json.loads(data)['portable_sha256'].values():
            hashes.update(item.values() if isinstance(item, dict) else (item,))
    if len(hashes) != 87:
        raise ValueError('Incomplete prior input inventory')
    return frozenset(hashes)


@lru_cache(maxsize=1)
def drive_design():
    directory = Path(os.environ.get('PAM4_DRIVE_PACKAGE', HERE.parent / DRIVE_NAME)).resolve(strict=True)
    path = directory / 'drive_design.py'
    if sha256(path.read_bytes()).hexdigest() != DRIVE_DESIGN_SHA:
        raise ValueError('Changed full-load drive design')
    spec = spec_from_file_location('_grid_drive_control', path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def case_ids():
    return CASE_IDS


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError('Unknown full-load TT grid case')
    group, history = divmod(index, len(STIMULI))
    load, deg, cells, tg, cap = GROUPS[group]
    name = f'L{load}_D{deg}_X{cells}_TG{tg}_C{cap:g}'.replace('.', 'p')
    return dict(index=index, stage=STAGES[index // CASES_PER_STAGE], group_index=group,
                parent_case_index=12 + history, x4_control_case_index=history,
                hardware_group=name, stimulus=STIMULI[history], source_ohm=1,
                hold_fF=cap, load_per_cell_ohm=load, degeneration_ohm=deg,
                parallel_cells=cells, primary_tg_parallel=tg, diagnostic_only=False)


@lru_cache(maxsize=3)
def _control(history):
    drive = drive_design()
    parent = drive.parent_design()
    source_id = 12 + history
    portable, meta = parent.build(source_id)
    pin = sha256(portable).hexdigest()
    if pin != drive.CONTROL_PINS[history] or pin != meta['portable_sha256']:
        raise ValueError('Changed matched X2 physical input')
    base, _, r5 = parent.parents()
    original = parent._front_end(base, r5, meta['wave'], meta['diagnostic']['case']).encode('ascii')
    if portable.count(original) != 1:
        raise ValueError('Missing unique full-load frontend')
    prefix, suffix = portable.split(original)
    return prefix, suffix, meta, pin


# Operate only on the original N/P transmission-gate instances. Preserve each
# complete card when adding a parallel path, including its junction geometry.
PRIMARY_GATE = re.compile(rb'^(MTI1([NP])([0-7])([pn])) (\([^\n\r()]+\)) ([^\r\n]+)$', re.M)
PRIMARY_NAMES = {f'MTI1{kind}{bank}{side}'.encode() for kind, bank, side in product('NP', range(8), 'pn')}


def _parallel_gates(block, count):
    seen = set()

    def expand(m):
        name, kind, bank, side, pins, attributes = m.groups()
        clock = b'ti_phi1_' if kind == b'N' else b'ti_phi1b_'
        bulk = b'0' if kind == b'N' else b'vdd'
        expected = b'(' + b' '.join((b'ti_h1' + side + bank, clock + bank, b'ti_bus' + side, bulk)) + b')'
        if name in seen or pins != expected:
            raise ValueError('Unexpected primary transmission-gate connections')
        seen.add(name)
        tail = b' ' + pins + b' ' + attributes
        return b'\n'.join([m[0], *(name + b'_hold' + str(i).encode('ascii') + tail
                                  for i in range(2, count + 1))])

    if count not in (2, 3) or b'_hold2 ' in block or b'_hold3 ' in block:
        raise ValueError('Unexpected primary transmission-gate replication')
    result = PRIMARY_GATE.sub(expand, block)
    if seen != PRIMARY_NAMES:
        raise ValueError('Incomplete primary sampler')
    return result


def build(index):
    settings = case_spec(index)
    history = settings['x4_control_case_index']
    prefix, suffix, control_meta, pin = _control(history)
    parent = drive_design().parent_design()
    base, _, r5 = parent.parents()
    block = parent._front_end(base, r5, control_meta['wave'], settings).encode('ascii')
    data = prefix + _parallel_gates(block, settings['primary_tg_parallel']) + suffix
    checksum = sha256(data).hexdigest()
    if checksum in prior_input_hashes():
        raise ValueError('Duplicate of a prior portable input')
    meta = deepcopy(control_meta)
    meta['portable_sha256'] = checksum
    diagnostic = meta['diagnostic']
    diagnostic.update(case=settings, parent_portable_sha256=pin)
    diagnostic['cml'].update(
        # Keep the value emitted by the frozen frontend generator's :g format.
        load_per_output_ohm=float(format(settings['load_per_cell_ohm'] / settings['parallel_cells'], 'g')),
        source_degeneration_per_pair_ohm=settings['degeneration_ohm'],
        pairs_per_bank=settings['parallel_cells'])
    return data, meta

