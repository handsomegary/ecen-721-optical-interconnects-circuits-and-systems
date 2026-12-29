"""Check matched inputs and actual terminal connections for all dummy configurations."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import unittest

import study_design as design
import study_case as case

HERE = Path(__file__).resolve().parent

class DummyTopology(unittest.TestCase):
    def test_all_strong_controls_and_electrical_changes(self):
        pins = json.loads((HERE/"AUTHORIZATION.json").read_bytes())["portable_sha256"]
        controls, seen = set(), set()
        for i in design.case_ids():
            spec = design.case_spec(i)
            j, mode = spec["control_case_index"], spec["study_mode"]
            self.assertEqual(j, i//9*9+3+i%3)
            baseline, native, ctrl_pin = design._control(j)
            trial, meta = case.bound_input(i,pins[str(i)])
            lines = trial.splitlines(keepends=True)
            additions = [z for z in lines if z.startswith(b"XSecDummy_")]
            self.assertEqual(len(additions),9)
            self.assertEqual(b"".join(z for z in lines if z not in additions),baseline)
            # Inspect the generated cards, independent of the generator's anchor inventory.
            actual = {}
            for z in additions:
                m = re.fullmatch(rb"XSecDummy_\w+ \((\w+) (\w+) (\w+) (\w+) (\w+)\) SAR_TG\n",z)
                self.assertIsNotNone(m)
                plate, duplicate, n, p, v = (t.decode() for t in m.groups())
                self.assertEqual(plate,duplicate)
                actual.setdefault(plate,[]).append((n,p,v))
            self.assertEqual({p:len(units) for p,units in actual.items()},
                             {"l":1,"m":2,"lp":1,"ln":1,"mp":2,"mn":2})
            for plate, units in actual.items():
                clk = ("tl" if plate=="l" else "tm") if len(plate)==1 else ("lowtrack" if plate[0]=="l" else "track")
                supply="supply" if len(plate)==1 else "vdd"
                expected = {"ANTI":(clk+"b",clk), "SYNC":(clk,clk+"b"), "PARK":("0",supply)}[mode]
                self.assertTrue(all(u == (*expected,supply) for u in units))
            self.assertEqual(meta["wave"],native["wave"])
            self.assertEqual(meta["diagnostic"]["target_slots"],native["diagnostic"]["target_slots"])
            controls.add(ctrl_pin)
            seen.add(sha256(trial).hexdigest())
        self.assertEqual((len(controls),len(seen),len(design.prior_input_hashes())),(24,72,2391))
        self.assertTrue(seen.isdisjoint(design.prior_input_hashes()))

    def test_missing_anchor_duplicate_and_unknown_mode(self):
        data,_,_=design._control(3)
        for bad in (data.replace(b"XTIM4 ",b"XMissing ",1),data+b"XSecDummy_XTIM4_1 INVALID\n"):
            with self.assertRaises(ValueError):
                design.add_dummies(bad,"ANTI")
        with self.assertRaises(ValueError):
            design.add_dummies(data,"unbound")

    def test_fractional_apertures_and_signed_live_cm(self):
        for i in (0,3,6):
            _,meta = design.build(i)
            d, wave = meta["diagnostic"],meta["wave"]
            mode = d["study_mode"]
            for k in (0,2,9):
                slot = d["target_slots"][k]
                for edge in ("master","low","main"):
                    at = slot[edge+"_s"]
                    times = [at-0.12*1e-12,at+0.13*1e-12]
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



