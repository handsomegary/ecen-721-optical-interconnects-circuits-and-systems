"""Exercise intervention topology, timing and measured readback on all native R0 families."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import unittest

import study_case as case
import study_design as design

HERE = Path(__file__).resolve().parent
PS = 1e-12


def waveform(data, source):
    lines = re.findall(rb"^"+source+rb" \([^\n]*\) vsource type=pwl wave=\[([^\]]+)\]$", data, re.M)
    if len(lines) != 1:
        raise AssertionError("Expected one fixture waveform")
    values = [float(x) for x in lines[0].split()]
    return list(zip(values[::2], values[1::2], strict=True))


class HandoffTarget(unittest.TestCase):
    def test_all_inputs_and_measured_edges(self):
        auth = json.loads((HERE/"AUTHORIZATION.json").read_bytes())
        trial_pins, native_pins = set(), set()
        for i in design.case_ids():
            spec = design.case_spec(i)
            j = spec["control_case_index"]
            self.assertEqual(j, i//9*9 + i%3)
            native, metadata, native_pin = design._control(j)
            trial, meta = case.bound_input(i, auth["portable_sha256"][str(i)])
            self.assertEqual(native_pin, auth["controls"][str(i)]["control_sha256"])
            self.assertEqual(meta["wave"]["saved_signals"],metadata["wave"]["saved_signals"]+design.CONTROL_NODES)
            self.assertTrue(spec["diagnostic_only"])
            # Replace only the two selected output-driver cards and recover the exact sealed control.
            restored = re.sub(rb"^VTITarget[^\n]*\n", b"", trial, flags=re.M)
            self.assertEqual(len(re.findall(rb"^VTITarget", trial, re.M)), 2)
            restored = restored.replace((" "+" ".join(design.CONTROL_NODES)+"\n").encode(), b"\n")
            for side, sign in (("p","+"),("n","-")):
                fixture = (f"BTITarget{side} (in{side} 0) bsource v=v(ti_xfer_{side}0)"
                           f"{sign}0.5*v(ti_target_blend)*(v(ti_target_command)-v(ti_xfer_p0,ti_xfer_n0))\n").encode()
                unity = f"ETIXfer0{side} (in{side} 0 ti_xfer_{side}0 0) vcvs gain=1\n".encode()
                self.assertEqual(restored.count(fixture),1)
                restored = restored.replace(fixture, unity)
            self.assertEqual(restored, native)
            mode = spec["study_mode"]
            blend, command = waveform(trial,b"VTITargetBlend"), waveform(trial,b"VTITargetCommand")
            for k, slot in enumerate(meta["diagnostic"]["target_slots"]):
                m, l, a = (slot[key] for key in ("master_s","low_s","main_s"))
                early = mode in ("LOW","BOTH")
                late = mode in ("MAIN","BOTH")
                checks = [(m,0),(m+1.5*PS,0.5*early),(l,early),(l+1.5*PS,0.5*(early+late)),
                          (a,late),(a+1.5*PS,0.5*late),(a+3*PS,0)]
                for t, alpha in checks:
                    self.assertAlmostEqual(case.point_value(blend,t),alpha,places=10)
                    self.assertEqual(case.point_value(command,t),meta["wave"]["conversions"][k]["source_diff_V"])
            trial_pins.add(sha256(trial).hexdigest())
            native_pins.add(native_pin)
        prior = design.prior_input_hashes()
        self.assertEqual((len(trial_pins),len(native_pins),len(prior)), (72,24,2175))
        self.assertTrue(trial_pins.isdisjoint(prior))

    def test_invalid_port_and_wrong_clock(self):
        j = design.case_spec(0)["control_case_index"]
        native, meta, pin = design._control(j)
        slots = design.capture_slots(j,meta,pin)
        for bad in (native.replace(b"ETIXfer0p ",b"other ",1), native+b"\n* ti_target_blend\n",
                    native.replace(b"ETIXfer0n (inn 0 ti_xfer_n0 0)",b"ETIXfer0n (inn 0 ti_xfer_p0 0)",1)):
            with self.assertRaises(ValueError):
                design.add_fixture(bad,"LOW",slots,meta["wave"]["saved_signals"])
        broken = deepcopy(meta)
        broken["diagnostic"]["low_track_close_s"][1] += 2*PS
        with self.assertRaisesRegex(ValueError,"aperture"):
            design.capture_slots(j,broken,pin)

    def test_fractional_apertures_and_signed_live_cm(self):
        for i in (0,3,6):
            _,meta = design.build(i)
            d, wave = meta["diagnostic"],meta["wave"]
            mode = d["study_mode"]
            for k in (0,2,9):
                slot = d["target_slots"][k]
                for edge in ("master","low","main"):
                    at = slot[edge+"_s"]
                    times = [at-0.12*PS,at+0.13*PS]
                    enabled = edge!="master" and mode in (edge.upper(),"BOTH")
                    controls = dict(zip(design.CONTROL_NODES,([float(enabled)]*2,[slot["target_diff_V"]]*2)))
                    # The common mode intentionally evolves between samples.
                    drain = dict(positive_V=[0.720,0.715],negative_V=[0.738,0.731])
                    handoff = deepcopy(drain)
                    for q in range(2):
                        correction = 0.5*enabled*(slot["target_diff_V"]-drain["positive_V"][q]+drain["negative_V"][q])
                        handoff["positive_V"][q] += correction
                        handoff["negative_V"][q] -= correction
                    samples = {key:deepcopy(drain) for key in case.PATH_PAIRS}
                    samples["handoff"] = handoff
                    record = case.sample_record(at,times,samples,wave,d,slot["target_diff_V"],controls,k,edge)
                    nodes = record["nodes"]
                    self.assertAlmostEqual(nodes["handoff"]["cm_V"],nodes["cml_output"]["cm_V"],places=12)
                    if enabled:
                        self.assertAlmostEqual(nodes["handoff"]["target_error_lsb"],0,places=9)
                    wrong = deepcopy(samples)
                    for side in ("positive_V","negative_V"):
                        wrong["handoff"][side][1] += 0.001
                    with self.assertRaisesRegex(ValueError,"common mode"):
                        case.verify_fixture(at,times,wrong,controls,d,k,edge)
                    bad = deepcopy(controls)
                    bad[design.CONTROL_NODES[0]][0] = float(not enabled)
                    with self.assertRaisesRegex(ValueError,"timing"):
                        case.verify_fixture(at,times,samples,bad,d,k,edge)


if __name__ == "__main__":
    unittest.main()
