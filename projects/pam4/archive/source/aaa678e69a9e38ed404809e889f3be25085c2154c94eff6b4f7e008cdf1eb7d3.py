"""Check the intervention waveforms, orthogonality, and measured control bindings."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import unittest

import study_design as design


def waveform(data, name):
    match = re.findall(rb"^" + name.encode() + rb" \([^)]*\) vsource type=pwl wave=\[([^\]]+)\]$", data, re.M)
    if len(match) != 1:
        raise AssertionError("Missing or repeated command source")
    values = [float(v) for v in match[0].split()]
    return list(zip(values[::2], values[1::2], strict=True))


def value_at(points, time):
    for (t0,y0), (t1,y1) in zip(points,points[1:]):
        if t0 <= time <= t1:
            return y0 + (y1-y0)*(time-t0)/(t1-t0)
    raise AssertionError("Unbracketed test observation")


class DiagnosticDesign(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.auth = json.loads((design.HERE / "AUTHORIZATION.json").read_bytes())

    def test_native_receipts_and_unique_experiment_inventory(self):
        path = os.environ.get("PAM4_CONTROL_REPORT",
            design.HERE.parent / (design.FREEZE_NAME + "_RESULTS") / "collect_815288" / "study_report.json")
        source = design.verify_evidence(path)
        prior = design.prior_input_hashes()
        self.assertEqual(len(prior),self.auth["prior_input_count"])
        native_controls, pins = set(), set()
        for i in design.case_ids():
            spec = design.case_spec(i)
            j = 9*(i//9) + 6 + i%3
            self.assertEqual(spec["control_case_index"],j)
            _,_,pin = design._control(j)
            self.assertIn(pin,prior)
            old = source[str(j)]
            ctrl = self.auth["controls"][str(i)]
            self.assertEqual((ctrl["control_case_index"],ctrl["control_sha256"],ctrl["control_phase_sha256"],
                              ctrl["control_measurements_sha256"]),
                             (j,pin,old["phase_sha256"],old["measurements_sha256"]))
            raw,meta = design.build(i)
            new = sha256(raw).hexdigest()
            self.assertEqual(new,self.auth["portable_sha256"][str(i)])
            self.assertEqual(meta["portable_sha256"],new)
            native_controls.add(pin)
            pins.add(new)
        self.assertEqual((len(native_controls),len(pins)), (24,72))
        self.assertFalse(prior & pins)

    def test_acquisition_waveforms_cover_each_native_aperture(self):
        for i in design.case_ids():
            spec = design.case_spec(i)
            raw,meta = design.build(i)
            native,base,_ = design._control(spec["control_case_index"])
            diag = meta["diagnostic"]
            gate = waveform(raw,"VTIfreezeBlend")
            command = waveform(raw,"VTIfreezeCommand")
            self.assertEqual(diag["freeze_slots"],base["diagnostic"]["freeze_slots"])
            self.assertEqual((gate,command),tuple(design.command_points(diag["freeze_slots"],spec["study_mode"])))
            self.assertEqual(re.findall(rb"^BTIfreeze.*$",raw,re.M),re.findall(rb"^BTIfreeze.*$",native,re.M))
            self.assertEqual(len(re.findall(rb"^BTIfreeze",raw,re.M)),2)
            self.assertTrue(all(gate[t][0]<gate[t+1][0] for t in range(len(gate)-1)))
            for slot in diag["freeze_slots"]:
                master = slot["master_s"]
                lead = 16 if spec["study_mode"] in ("EARLY","EARLY_ISO") else 0
                self.assertEqual(value_at(gate,master-8*design.PS),float(lead>0))
                self.assertEqual(value_at(gate,master-(lead+1)*design.PS),0)
                self.assertAlmostEqual(value_at(gate,master-(lead-0.5)*design.PS),0.5,places=8)
                for when in (master-(lead-2)*design.PS,slot["low_s"],slot["main_s"],master+31*design.PS):
                    self.assertEqual(value_at(gate,when),1)
                    self.assertEqual(value_at(command,when),slot["target_diff_V"])
                self.assertAlmostEqual(value_at(gate,master+32.5*design.PS),0.5,places=8)
                self.assertEqual(value_at(gate,master+33*design.PS),0)

    def test_isolation_preserves_every_other_bank_sar_and_feedback_path(self):
        for i in design.case_ids():
            spec = design.case_spec(i)
            native,base,_ = design._control(spec["control_case_index"])
            raw,meta = design.build(i)
            mode = spec["study_mode"]
            for name in ("VTIfreezeBlend","VTIfreezeCommand"):
                raw = re.sub(rb"^"+name.encode()+rb".*$", re.search(rb"^"+name.encode()+rb".*$",native,re.M)[0],
                             raw,flags=re.M)
            wanted = list(base["wave"]["saved_signals"])
            if mode != "EARLY":
                wanted += design.ISO_PAIR
                drivers = re.findall(rb"^ETIXfer.*\n",raw,re.M)
                self.assertEqual(drivers, [b"ETIXfer0p (inp 0 ti_xfer_p0 0) vcvs gain=1\n",
                                           b"ETIXfer0n (inn 0 ti_xfer_n0 0) vcvs gain=1\n"])
                raw = re.sub(rb"^ETIXfer.*\n", b"",raw, flags=re.M)
                raw = raw.replace(b" ti_xfer_p0 ti_xfer_n0\n",b"\n")
                for side in ("p","n"):
                    drain = ("ti_xfer_"+side+"0").encode()
                    self.assertEqual(raw.count(drain),spec["parallel_cells"]+1)
                    raw = raw.replace(drain,("in"+side).encode())
                self.assertEqual(meta["diagnostic"]["cml_output_pair"],design.ISO_PAIR)
            else:
                self.assertEqual(meta["diagnostic"]["cml_output_pair"],["inp","inn"])
            self.assertEqual(meta["wave"]["saved_signals"],wanted)
            self.assertEqual(raw,native)

    def test_isolation_and_advance_commute(self):
        for family in range(8):
            for hist in range(3):
                first = 9*family + hist
                early,meta = design.build(first)
                iso,_ = design.build(first+3)
                joint,_ = design.build(first+6)
                spec = design.case_spec(first+6)
                self.assertEqual(design.isolate_output(early,spec,meta["wave"]["saved_signals"]),joint)
                self.assertEqual(design.advance_target(iso,meta["diagnostic"]["freeze_slots"]),joint)

    def test_reject_changed_sources_overlap_or_wiring(self):
        spec = design.case_spec(0)
        raw,meta,_ = design._control(spec["control_case_index"])
        slots = meta["diagnostic"]["freeze_slots"]
        wrong = [dict(s) for s in slots]
        wrong[1]["master_s"] = slots[0]["master_s"] + 40*design.PS
        with self.assertRaisesRegex(ValueError,"overlap"):
            design.command_points(wrong,"EARLY")
        with self.assertRaisesRegex(ValueError,"drive"):
            design.advance_target(raw.replace(b"VTIfreezeCommand ",b"VchangedCommand ",1),slots)
        with self.assertRaisesRegex(ValueError,"differential input"):
            design.isolate_output(raw.replace(b"MTIin0p_0 ",b"Mchanged ",1),spec,meta["wave"]["saved_signals"])


if __name__ == "__main__":
    unittest.main()
