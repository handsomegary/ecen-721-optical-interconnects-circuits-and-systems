"""Three full-load, four-cell CML controls matched to the measured two-cell group."""

from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path


HERE = Path(__file__).resolve().parent
LOAD_NAME = 'PAM4_TI112_CML_LOAD_DIAGNOSTIC_TT_20261126'
LOAD_DESIGN_SHA = '5672f4b5dd033a83f6367ea7fb570bac07459839d257c07602844a77aea0a7c5'
STIMULI = ('plateau', 'alternate', 'multilevel')
CASE_IDS = (0, 1, 2)
CONTROL_IDS = (12, 13, 14)
CONTROL_PINS = (
    'fc6349406f62d120dbbc95cf496e50df456b582ae226e2c531e444cafb9f4793',
    '2ab6b9a866b6cb8a7811935d311619c40fbdac1476be46b0feadf58dedb2731d',
    '2f08c6a0404704968752340f2991e881021d17095aac8edd0eb56fa7d4bcfa1a',
)


@lru_cache(maxsize=1)
def parent_design():
    """Reuse the hash-checked full-load design accessed by the paired-load diagnostic."""
    directory = Path(os.environ.get('PAM4_LOAD_PACKAGE', HERE.parent / LOAD_NAME)).resolve(strict=True)
    path = directory / 'load_design.py'
    if sha256(path.read_bytes()).hexdigest() != LOAD_DESIGN_SHA:
        raise ValueError('Changed CML diagnostic design adapter')
    spec = spec_from_file_location('_drive_load_adapter', path)
    adapter = module_from_spec(spec)
    spec.loader.exec_module(adapter)
    return adapter.parent_design()


def case_ids():
    return CASE_IDS


def case_spec(index):
    if type(index) is not int or index not in CASE_IDS:
        raise ValueError('Unknown full-load drive case')
    control_index = CONTROL_IDS[index]
    control = parent_design().case_spec(control_index)
    expected = dict(index=control_index, stimulus=STIMULI[index], source_ohm=1, hold_fF=5,
                    hardware_group='L1100_D250_X2', load_per_cell_ohm=1100,
                    degeneration_ohm=250, parallel_cells=2)
    if control != expected:
        raise ValueError('Unexpected full-load control settings')
    return dict(control, index=index, parent_case_index=control_index, cml_group_index=4,
                parent_hardware_group=control['hardware_group'], hardware_group='L1100_D250_X4',
                parallel_cells=4, diagnostic_only=False)


def build(index):
    spec = case_spec(index)
    parent = parent_design()
    data, control_meta = parent.build(spec['parent_case_index'])
    pin = sha256(data).hexdigest()
    if pin != CONTROL_PINS[index] or control_meta['portable_sha256'] != pin:
        raise ValueError('Changed two-cell reference input')

    # Replace just the matched frontend block. Both variants use the original
    # generator, which scales the output resistor per bank and instantiates a
    # separate input pair, tails and degeneration for every physical cell.
    slice_text, _, original_frontend = parent.parents()
    wave = control_meta['wave']
    control_spec = control_meta['diagnostic']['case']
    before = parent._front_end(slice_text, original_frontend, wave, control_spec).encode('ascii')
    after = parent._front_end(slice_text, original_frontend, wave, spec).encode('ascii')
    if before == after or data.count(before) != 1:
        raise ValueError('Missing unique full-load control block')
    changed = data.replace(before, after, 1)
    meta = deepcopy(control_meta)
    meta['portable_sha256'] = sha256(changed).hexdigest()
    diagnostic = meta['diagnostic']
    diagnostic.update(case=spec, parent_portable_sha256=pin)
    diagnostic['cml'].update(pairs_per_bank=spec['parallel_cells'],
                             load_per_output_ohm=spec['load_per_cell_ohm']/spec['parallel_cells'])
    return changed, meta
