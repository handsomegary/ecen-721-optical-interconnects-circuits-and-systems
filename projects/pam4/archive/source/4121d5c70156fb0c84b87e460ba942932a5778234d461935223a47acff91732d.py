"""Prove the three interventions preserve all native circuitry outside the selected input pair."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import unittest

import study_case as case
import study_design as design

HERE = Path(__file__).resolve().parent


def pwl_points(data, source):
    line = re.findall(rb"^" + source + rb" \([^)]*\) vsource type=pwl wave=\[([^\]]+)\]$", data, re.M)
    if len(line) != 1:
        raise AssertionError("Missing unique fixture waveform")
    values = [float(v) for v in line[0].split()]
    return list(zip(values[::2],values[1::2],strict=True))


class AcquisitionFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.auth = json.loads((HERE/"AUTHORIZATION.json").read_bytes())

    def test_inputs_are_sealed_and_restore_exact_native_topology(self):
        trial_pins, control_pins = set(),set()
        for i in design.case_ids():
            spec = design.case_spec(i)
            native, orig, control_pin = design._control(spec["control_case_index"])
            trial, meta = case.bound_input(i,self.auth["portable_sha256"][str(i)])
            settings, wave = meta["diagnostic"],meta["wave"]
            self.assertTrue(spec["diagnostic_only"])
            self.assertEqual(settings["cml_input_pair"],design.GATE_PAIR)
            self.assertEqual(wave["saved_signals"],orig["wave"]["saved_signals"]+design.GATE_PAIR+design.CONTROL_NODES)
            self.assertEqual(settings["freeze_slots"],design.evidence()[str(spec["control_case_index"])]["slots"])
            # Undo precisely the added sources, new probes and CML gates in the selected bank.
            stripped = re.sub(rb"^[BV]TIfreeze[^\n]*\n",b"",trial,flags=re.M)
            self.assertEqual(len(re.findall(rb"^[BV]TIfreeze",trial,re.M)),4)
            stripped = stripped.replace((" "+" ".join(design.GATE_PAIR+design.CONTROL_NODES)+"\n").encode(),b"\n")
            for side in "pn":
                current = f" ti_freeze_g{side} ".encode()
                self.assertEqual(stripped.count(current),spec["parallel_cells"])
                stripped = stripped.replace(current,f" ti_h1{side}0 ".encode())
                gain = "0.5" if side=="p" else "-0.5"
                expected = "0" if spec["study_mode"]=="FOLLOW" else (
                    gain+"*v(ti_freeze_blend)*(v(ti_freeze_command)-v(ti_h1p0,ti_h1n0))")
                self.assertIn(f"BTIfreeze{side} (ti_freeze_g{side} ti_h1{side}0) bsource v={expected}\n".encode(),trial)
            self.assertEqual(stripped,native)
            blend, command = pwl_points(trial,b"VTIfreezeBlend"), pwl_points(trial,b"VTIfreezeCommand")
            for k,slot in enumerate(settings["freeze_slots"]):
                t = slot["master_s"]
                self.assertEqual(slot["conversion"],k)
                self.assertEqual(slot["target_diff_V"],wave["conversions"][k]["source_diff_V"])
                for where,value in ((t,0), (t+0.5e-12,0.5), (t+1e-12,1), (slot["low_s"],1),
                                    (slot["main_s"],1), (t+33e-12,0), (t+45e-12,0)):
                    self.assertAlmostEqual(case.point_value(blend,where),value,places=10)
                for where in (t,slot["low_s"],slot["main_s"],t+33e-12):
                    expected = slot["target_diff_V"] if spec["study_mode"]=="TARGET" else slot["capture_diff_V"]
                    self.assertEqual(case.point_value(command,where),expected)
            trial_pins.add(sha256(trial).hexdigest())
            control_pins.add(control_pin)
        previous = design.prior_input_hashes()
        self.assertEqual((len(trial_pins), len(control_pins), len(previous)),(72,24,2103))
        self.assertTrue(trial_pins.isdisjoint(previous))

    def test_reject_invalid_native_geometry_and_edge_evidence(self):
        spec = design.case_spec(0)
        base, meta, pin = design._control(spec["control_case_index"])
        slots = design.capture_slots(spec["control_case_index"],meta,pin)
        saved = meta["wave"]["saved_signals"]
        for bad in (base.replace(b"MTIin0p_0",b"removed",1),
                    base.replace(b" ti_h1p0 ti_emitp0_0 ",b" ti_h1n0 ti_emitp0_0 ",1),
                    base+b"\n* ti_freeze_gp\n"):
            with self.assertRaises(ValueError):
                design.add_fixture(bad,spec,slots,saved)
        altered = deepcopy(meta)
        altered["diagnostic"]["aperture_s"][5] += 10e-12
        with self.assertRaisesRegex(ValueError,"aperture"):
            design.capture_slots(spec["control_case_index"],altered,pin)
        with self.assertRaisesRegex(ValueError,"Unbound"):
            design.capture_slots(spec["control_case_index"],meta,"0"*64)

    def test_readback_uses_brackets_and_signed_gate_correction(self):
        for index in (0,3,6):
            _,meta = design.build(index)
            settings = meta["diagnostic"]
            mode = settings["study_mode"]
            for k in (0,2,9):
                slot = settings["freeze_slots"][k]
                for edge,name in (("master","master_s"),("low","low_s"),("main","main_s")):
                    at = slot[name]
                    # Include a fractional conversion period, and grid brackets straddling the master.
                    times = [at-0.12e-12, at+0.13e-12]
                    blend, command = design.command_points(settings["freeze_slots"],mode)
                    controls = {key:[case.point_value(points,t) for t in times]
                                for key, points in zip(design.CONTROL_NODES,(blend,command))}
                    hold = dict(positive_V=[0.766,0.765],negative_V=[0.749,0.7485])
                    gate = deepcopy(hold)
                    for j in range(2):
                        a,cmd = [controls[key][j] for key in design.CONTROL_NODES]
                        dx = (0 if mode=="FOLLOW" else a*(cmd-hold["positive_V"][j]+hold["negative_V"][j])/2)
                        gate["positive_V"][j] += dx
                        gate["negative_V"][j] -= dx
                    volts={"cml_input":gate,"hold":hold}
                    case.verify_fixture(at,times,volts,controls,settings,k,edge)
                    bad = deepcopy(volts)
                    bad["cml_input"]["negative_V"][0] -= 0.0001
                    with self.assertRaisesRegex(ValueError,"signed"):
                        case.verify_fixture(at,times,bad,controls,settings,k,edge)
                    bad = deepcopy(controls)
                    bad[design.CONTROL_NODES[0]][0] += 0.1
                    with self.assertRaisesRegex(ValueError,"timing"):
                        case.verify_fixture(at,times,volts,bad,settings,k,edge)


if __name__ == "__main__":
    unittest.main()
