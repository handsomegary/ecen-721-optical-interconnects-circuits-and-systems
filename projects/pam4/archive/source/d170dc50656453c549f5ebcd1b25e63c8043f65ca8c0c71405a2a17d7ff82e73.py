"""Exercise intervention topology, timing and measured readback on all measured BOTH families."""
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


class SecondaryAcquisition(unittest.TestCase):
    def test_recover_all_control_inputs_and_check_actual_waveforms(self):
        auth = json.loads((HERE/"AUTHORIZATION.json").read_bytes())
        all_pins, controls = set(), set()
        clones = ("XTIM3","XTIM4","XTIL_2","XTrackpC","XTrackpD","XLowTrackp_2",
                  "XTracknC","XTracknD","XLowTrackn_2")
        for i in design.case_ids():
            spec = design.case_spec(i)
            j, mode = spec["control_case_index"],spec["study_mode"]
            self.assertEqual(j,i//9*9+6+i%3)
            native, original, native_pin = design._control(j)
            trial, meta = case.bound_input(i,auth["portable_sha256"][str(i)])
            self.assertEqual(meta["wave"],original["wave"])
            strong = mode in ("STRONG","EARLY_STRONG")
            early = mode in ("EARLY","EARLY_STRONG")
            self.assertEqual((spec["secondary_main_parallel"],spec["secondary_low_parallel"]),
                             (4,2) if strong else (2,1))
            restored = trial
            for instance in clones:
                pattern = rb"^"+instance.encode()+rb" [^\n]+\n"
                restored, count = re.subn(pattern,b"",restored,flags=re.M)
                self.assertEqual(count,int(strong))
            blend, command = [waveform(trial,n) for n in (b"VTITargetBlend",b"VTITargetCommand")]
            for name in (b"VTITargetBlend",b"VTITargetCommand"):
                card = rb"^"+name+rb" [^\n]+\n"
                expected = re.findall(card,native,re.M)
                self.assertEqual(len(expected),1)
                restored,n=re.subn(card,expected[0],restored,flags=re.M)
                self.assertEqual(n,1)
            self.assertEqual(restored,native)
            for k,slot in enumerate(meta["diagnostic"]["target_slots"]):
                m,l,a=[slot[e+"_s"] for e in ("master","low","main")]
                onset=m-38*PS if early else m
                for at,expected in ((onset+0.5*PS,0),(onset+1.5*PS,0.5),(onset+2.1*PS,1),
                                    (m, int(early)),(l,1),(a,1),(a+1.5*PS,0.5),(a+3*PS,0)):
                    self.assertAlmostEqual(case.point_value(blend,at),expected,places=9)
                for edge in (m,l,a):
                    for offset in (-0.24*PS,0,0.24*PS):
                        self.assertAlmostEqual(case.point_value(command,edge+offset),slot["target_diff_V"],places=9)
            all_pins.add(sha256(trial).hexdigest())
            controls.add(native_pin)
        prior=design.prior_input_hashes()
        self.assertEqual((len(all_pins),len(controls),len(prior)),(72,24,2247))
        self.assertTrue(all_pins.isdisjoint(prior))

    def test_resize_rejects_collisions_and_broken_switch_inventory(self):
        j=design.case_spec(3)["control_case_index"]
        native,meta,pin=design._control(j)
        for corrupted in (native+b"\nXTIM4 invalid\n",native.replace(b"XTIL ",b"XAbsent ",1)):
            with self.assertRaises(ValueError):
                design.resize_secondary(corrupted)
        broken=deepcopy(meta)
        broken["diagnostic"]["low_track_close_s"][1]+=2*PS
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
                    enabled = edge != "master" or mode in design.EARLY_MODES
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
