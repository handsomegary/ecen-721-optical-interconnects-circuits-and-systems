"""Regression tests for native-input preservation and the measured gate-train validator."""
from bisect import bisect_left
from copy import deepcopy
import json
from hashlib import sha256
from pathlib import Path
import re
import unittest

import study_case as case
import study_design as design


def at(points, time):
    right=bisect_left([t for t,_ in points],time)
    if right==0: return points[0][1]
    if right>=len(points): return points[-1][1]
    (a,x),(b,y)=points[right-1:right+1]
    return x+(y-x)*(time-a)/(b-a)


class EqualizerStudy(unittest.TestCase):
    def test_matched_inputs_roundtrip(self):
        pins=json.loads(case.AUTH.read_bytes())["portable_sha256"]
        unique=set()
        for i in range(72):
            spec=design.case_spec(i)
            base, native, _=design._control(spec["control_case_index"])
            data, meta=case.bound_input(i,pins[str(i)])
            self.assertEqual(sha256(data).hexdigest(),pins[str(i)])
            self.assertEqual(meta["diagnostic"]["source_targets_V"],native["diagnostic"]["source_targets_V"])
            lines=data.splitlines(keepends=True)
            first=next(k for k,line in enumerate(lines) if line.startswith(b"Vti_eq0 "))
            last=next(k for k,line in enumerate(lines[first:],first) if line.startswith(b"RTIload0p "))
            cards=lines[first:last]
            for bank in range(8):
                for j in ("a","b"):
                    self.assertEqual(sum(s.startswith(f"XTIDrainEq{bank}{j} ".encode()) for s in cards),1)
            restored=b"".join(lines[:first]+lines[last:])
            saves=("save "+" ".join(meta["wave"]["saved_signals"])+"\n").encode()
            old=("save "+" ".join(native["wave"]["saved_signals"])+"\n").encode()
            self.assertEqual(restored.replace(saves,old),base)
            unique.add(pins[str(i)])
        self.assertEqual(len(unique),72)
        self.assertTrue(unique.isdisjoint(design.prior_input_hashes()))

    def test_gate_train_and_margins(self):
        wave=dict(stop_s=300e-12)
        period=1/14e9;slot=period/8
        t=[i*0.25e-12 for i in range(1201)]
        for mode in design.MODES:
            settings=dict(study_mode=mode,bank_period_s=period,slot_s=slot,aperture_s=[38e-12])
            samples={}
            for i in range(8):
                master=38e-12+i*slot
                p=design.clock_points(mode,master,period,wave["stop_s"])
                vals=[at(p,x) for x in t]; g,b=design.gate_names(i);samples[g]=vals;samples[b]=[0.9-v for v in vals]
                self.assertAlmostEqual(at(p,master),0.,places=9)
                self.assertAlmostEqual(at(p,master+27e-12),0.,places=9)
            train=case.gate_train(t,samples,wave,settings);self.assertEqual(len(train),8)
            if mode!="OFF":
                start,end=design.WINDOWS[mode]
                self.assertAlmostEqual(train[0]["rising_s"][0]*1e12,38+start,places=8)
                self.assertAlmostEqual(train[0]["falling_s"][0]*1e12,38+end,places=8)
            samples[design.gate_names(7)[1]][60]+=0.01
            with self.assertRaises(ValueError):case.gate_train(t,samples,wave,settings)

    def test_native_fixture_dependency_rejected_if_changed(self):
        spec=design.case_spec(2); base,native,_=design._control(spec["control_case_index"])
        with self.assertRaises(ValueError):
            design.fixture(base.replace(b"subckt SAR_TG ",b"subckt OtherTG "),native,"LATE")
