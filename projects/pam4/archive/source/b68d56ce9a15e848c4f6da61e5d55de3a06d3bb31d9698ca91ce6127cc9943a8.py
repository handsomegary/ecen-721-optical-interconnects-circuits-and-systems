"""Physical load diagnostic using the two hash-checked predecessors and original acquisition scorer."""
from hashlib import sha256
import math
import os
from pathlib import Path
import sys

import load_design

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "SHA256SUMS.txt"
AUTH = HERE / "AUTHORIZATION.json"
SCHEMA = "pam4_ti112_cml_load_diagnostic_tt_20261126"
HOLD_NAME = "PAM4_TI112_HOLD_MEMORY_TT_20261126"
HOLD_MANIFEST = "1708d1bb99d21cf621a1d2903c328ff2256f54708779d53c13a3e9fab3cc5274"

hold_pkg = Path(os.environ.get("PAM4_HOLD_PACKAGE", HERE.parent / HOLD_NAME)).resolve(strict=True)
manifest = (hold_pkg / "SHA256SUMS.txt").read_bytes()
if sha256(manifest).hexdigest() != HOLD_MANIFEST:
    raise ValueError("Changed hold-memory package manifest")
for line in manifest.decode("ascii").splitlines():
    pin, name = line.split("  ", 1)
    if sha256((hold_pkg/name).read_bytes()).hexdigest() != pin:
        raise ValueError("Changed hold-memory package member: " + name)
sys.path.insert(0, str(hold_pkg))
import hold_run as hold
parent = hold.parent
if Path(hold.__file__).resolve().parent != hold_pkg or Path(parent.__file__).resolve().parent != load_design.base_package():
    raise ValueError("Predecessor module path mismatch")

from ti_run import MAX_FILE, MAX_TOTAL, PHASE_SHA, digest, need, observe, probes, read, save, stack

EVIDENCE = parent.EVIDENCE + ('paired_to_loaded.json',)
APERTURES = ("low", "main")
FIELDS = ("target_error_lsb", "cm_error_mV")


def number(row, node, field):
    point = row[node]
    if point is None:
        return None
    value = point[field]
    need(type(value) in (int, float) and math.isfinite(value), "Nonfinite analog observation")
    return value


def paired_measurements(loaded, reduced, control_pin):
    """Preserve the matched history/slot/aperture comparison, including invalid sampled edges."""
    design = reduced["case"]
    need(loaded["case"]["index"] == design["parent_case_index"]
         and loaded["case"]["stimulus"] == design["stimulus"]
         and len(loaded["rows"]) == len(reduced["rows"]) == 12, "Control case or history mismatch")
    rows = []
    for a, b in zip(loaded["rows"], reduced["rows"], strict=True):
        need((a["conversion"],a["target_code"],a["target_diff_V"]) ==
             (b["conversion"],b["target_code"],b["target_diff_V"]), "Unpaired conversion or target")
        for aperture in APERTURES:
            item = dict(conversion=a["conversion"], target_code=a["target_code"], aperture=aperture)
            for field in FIELDS:
                x, y = [number(r,"handoff_at_"+aperture, field) for r in (a,b)]
                xh, yh = [number(r,"primary_hold_at_"+aperture, field) for r in (a,b)]
                loaded_gap = None if x is None or xh is None else x-xh
                reduced_gap = None if y is None or yh is None else y-yh
                item[field] = dict(loaded=x, reduced=y, loaded_hold=xh, reduced_hold=yh,
                    loaded_handoff_minus_hold=loaded_gap, reduced_handoff_minus_hold=reduced_gap,
                    absolute_gap_improvement=None if loaded_gap is None or reduced_gap is None else abs(loaded_gap)-abs(reduced_gap),
                    absolute_error_improvement=None if x is None or y is None else abs(x)-abs(y))
            rows.append(item)
    peaks = {}
    for field in FIELDS:
        valid = [r for r in rows if r[field]["absolute_error_improvement"] is not None]
        def at_peak(key, selector, absolute=False):
            if not valid:
                return None
            winner = selector(valid, key=lambda r: abs(r[field][key]) if absolute else r[field][key])
            return dict(value=winner[field][key], conversion=winner["conversion"], aperture=winner["aperture"])
        peaks[field] = dict(valid_pairs=len(valid), loaded_peak_at_paired_edges=at_peak("loaded",max,True),
            reduced_peak_at_paired_edges=at_peak("reduced",max,True),
            largest_improvement=at_peak("absolute_error_improvement",max),
            smallest_improvement=at_peak("absolute_error_improvement",min))
    return dict(diagnostic_only=True, control_case=loaded["case"], control_measurements_sha256=control_pin,
                reduced_case=design, comparisons=rows, peaks=peaks)


def execute(root, index, group, job, array, approval):
    _, _, _, source, _, _ = stack()
    portable, meta = load_design.build(group,index)
    pin = sha256(portable).hexdigest()
    need(pin == approval['portable_sha256'][str(group)][str(index)], 'Integrated physical input changed')
    original = source.base.run.__globals__['original']
    kit = original.model_preflight.verify_private_kit(Path(os.environ['PAM4_PDK_ROOT']), 'tt')
    simulator, env = source.common.environment()
    token = source.base.review.gm_center64.BASE.MODEL_TOKEN.encode('ascii')
    private = kit['model_root'].encode('utf-8')
    actual = portable.replace(token, private)
    need(portable.count(token) == 1 and actual.replace(private, token) == portable, 'Invalid TT staging')
    directory = root/f'case-{index}'
    directory.mkdir()
    with (directory/'bench.scs').open('xb') as stream:
        stream.write(actual)
    case = dict(schema=SCHEMA, case_index=index, array_task_id=index, cml_group_index=group,
                selection_sha256=digest(root/'selection.json'), slurm_job_id=job, array_id=array,
                approval_sha256=digest(root/'approval.json'), winner_sha256=PHASE_SHA,
                portable_sha256=pin, bench_sha256=digest(directory/'bench.scs'), settings=meta['diagnostic'],
                wave=meta['wave'])
    save(directory/'case.json', case)
    source.common.run_classic(directory, case['bench_sha256'],
        dict(format=SCHEMA, case_id=f'ti112_load_{index}', case_sha256=digest(directory/'case.json'),
             design_source_sha256=digest(MANIFEST)), read(AUTH)['solver_timeout_seconds'], simulator, env,
        max_solver_file_bytes=MAX_FILE)


def evidence(root, index, group, approval):
    directory = root/f'case-{index}'
    case = read(directory/'case.json')
    status = read(directory/'run_status.json')
    packet = read(root/'submission.json')
    need(directory == directory.resolve(strict=True) and case['schema'] == status['format'] == SCHEMA
         and packet['dependency'] == 'afterok:789270' and case['cml_group_index'] == group
         and case['selection_sha256'] == digest(root/'selection.json')
         and case['settings']['case'] == load_design.case_spec(group,index)
         and packet['state'] == 'accepted' and packet['job_id'] == case['array_id']
         and case['approval_sha256'] == packet['approval_sha256'] == digest(root/'approval.json')
         and case['case_index'] == index and case['array_task_id'] == index
         and case['slurm_job_id'] == status['slurm_job_id'] and case['winner_sha256'] == PHASE_SHA
         and case['portable_sha256'] == approval['portable_sha256'][str(group)][str(index)]
         and status['case_sha256'] == digest(directory/'case.json') and status['design_source_sha256'] == digest(MANIFEST)
         and status['status'] == 'spectre_completed' and status['exit_code'] == 0
         and status['input_deck_sha256_before'] == status['input_deck_sha256_after'] == case['bench_sha256']
         == digest(directory/'bench.scs') and status['spectre_log_sha256'] == digest(directory/'spectre.log'),
         'Invalid integrated run provenance')
    return directory, case, status


def analyze(root, index, group, approval):
    directory, case, status = evidence(root,index,group,approval)
    _, old, _, source, _, _ = stack()
    original=source.base.run.__globals__['original']
    original.verify_effective_scale((directory/'spectre.log').read_bytes())
    inventory=status['raw_inventory']
    need(sum(r['bytes'] for r in inventory)<=MAX_TOTAL,'RAW inventory exceeds approved case limit')
    trace=[r for r in inventory if r['path'] in ('raw/tranResponse.tran', source.base.review.RAW_NAME)]
    wave, diagnostic = case['wave'],case['settings']
    selected=old.scoring.required_nodes()|probes(diagnostic)
    need(len(trace)==1 and selected <= {'time',*wave['saved_signals']},'Missing admitted voltage probes')
    parsed=source.base.review.safe_raw(directory,status,trace[0]['path'].removeprefix('raw/'),
            parser=lambda p: source.base.review.parse_selected(p,required=selected,max_bytes=MAX_FILE),max_bytes=MAX_FILE)
    need(parsed.sha256==trace[0]['sha256'] and parsed.sweep_names==['time']
         and all(parsed.unit(k)==('s' if k=='time' else 'V') for k in selected), 'Unexpected transient or units')
    score=old.scoring.score_full(parsed.values,wave,source.score)
    score['evaluation_authority']=SCHEMA
    observed=observe(parsed.values,wave,diagnostic,source.score,old.full_pass(score))
    observed["diagnostic_checks_pass"] = observed.pop("stage_case_pass")
    observed.update(diagnostic_only=True, stage_frontend_pass=None, full_112gs_adc_pass=None)
    selected = read(root/'selection.json')
    control_index = group * 3 + index
    control = Path(approval['cml_root']) / f'case-{control_index}' / 'measurements.json'
    control_pin = selected['cml_receipt_pins'][control_index]['measurements']
    need(digest(control) == control_pin, 'Loaded control measurements changed')
    pair = paired_measurements(read(control), observed, control_pin)
    save(directory/'paired_to_loaded.json', pair)
    save(directory/'measurements.json',observed)
    receipt=dict(schema=SCHEMA,case_index=index,portable_sha256=case['portable_sha256'],approval_sha256=case['approval_sha256'],
                 selection_sha256=case['selection_sha256'], cml_group_index=group,
                 winner_sha256=PHASE_SHA,job_id=case['slurm_job_id'],array_id=case['array_id'],
                 transient_sha256=parsed.sha256,scoring=score,diagnostic_checks_pass=observed['diagnostic_checks_pass'],
                 diagnostic_only=True,stage_frontend_pass=None,paired_sha256=digest(directory/'paired_to_loaded.json'),
                 full_112gs_adc_pass=None,measurements_sha256=digest(directory/'measurements.json'))
    save(directory/'phase_receipt.json',receipt)


def checked_output(directory, case, status):
    receipt=read(directory/'phase_receipt.json')
    metrics=read(directory/'measurements.json')
    need(receipt['schema']==SCHEMA and receipt['case_index']==case['case_index']
         and receipt['portable_sha256']==case['portable_sha256'] and receipt['approval_sha256']==case['approval_sha256']
         and receipt['selection_sha256']==case['selection_sha256'] and receipt['cml_group_index']==case['cml_group_index']
         and receipt['job_id']==case['slurm_job_id'] and receipt['array_id']==case['array_id']
         and receipt['winner_sha256']==PHASE_SHA and receipt['transient_sha256'] in {r['sha256'] for r in status['raw_inventory']}
         and receipt['measurements_sha256']==digest(directory/'measurements.json')
         and metrics['diagnostic_checks_pass']==receipt['diagnostic_checks_pass']==all(metrics['checks'].values())
         and metrics['diagnostic_only'] is receipt['diagnostic_only'] is True
         and metrics['stage_frontend_pass'] is receipt['stage_frontend_pass'] is None
         and receipt['paired_sha256']==digest(directory/'paired_to_loaded.json')
         and metrics['full_112gs_adc_pass'] is receipt['full_112gs_adc_pass'] is None, 'Integrated measurement receipt differs')
    return receipt,metrics


def retire(directory, case, status):
    checked_output(directory,case,status)
    _, _, campaign, source, _, _ = stack()
    original=status['raw_inventory']
    proof_path=directory/'retirement_receipt.json'
    record=dict(inventory=original, output_sha256={n:digest(directory/n) for n in EVIDENCE})
    if not proof_path.exists():
        need(campaign.owned_raw(source.common,directory)==original,'Original RAW missing before retirement')
    save(proof_path,record)
    # A verified immutable retirement receipt permits resuming a partial cleanup.
    remaining=campaign.owned_raw(source.common,directory)
    need(all(r in original for r in remaining),'Changed RAW inventory during retirement')
    campaign.retire_raw(source.common,directory,remaining,proof_path)
    save(directory/'raw_cleanup_complete.json',dict(retirement_sha256=digest(proof_path),
         bytes_retired=sum(r['bytes'] for r in original)))


def checked(root,index,group,approval):
    directory,case,status=evidence(root,index,group,approval)
    receipt,metrics=checked_output(directory,case,status)
    retired,clean=read(directory/'retirement_receipt.json'),read(directory/'raw_cleanup_complete.json')
    need(retired==dict(inventory=status['raw_inventory'],output_sha256={n:digest(directory/n) for n in EVIDENCE})
         and clean==dict(retirement_sha256=digest(directory/'retirement_receipt.json'),
                         bytes_retired=sum(r['bytes'] for r in retired['inventory']))
         and not (directory/'raw').exists(),'Incomplete retirement or changed output')
    return receipt,metrics
