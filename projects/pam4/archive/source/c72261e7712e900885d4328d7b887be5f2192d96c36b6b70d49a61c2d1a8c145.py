"""Regression tests for passive load wiring and saved-grid excursion measurement."""
import json
from hashlib import sha256
import re
import unittest

import study_case as case
import study_design as design


class PeakingStudy(unittest.TestCase):
    def test_72_inputs_only_change_native_loads(self):
        pins = json.loads(case.AUTH.read_bytes())["portable_sha256"]
        unique = set()
        for i in range(72):
            spec = design.case_spec(i)
            base, native, _ = design._control(spec["control_case_index"])
            data, meta = case.bound_input(i,pins[str(i)])
            self.assertEqual(meta["wave"],native["wave"])
            self.assertEqual(meta["diagnostic"]["source_targets_V"],native["diagnostic"]["source_targets_V"])
            total = float(format(1100/spec["parallel_cells"], "g"))
            tau = {"CAP":0,"PEAK3":3,"PEAK6":6}[spec["study_mode"]]
            original_loads = {m[1]+m[2]:m[0] for m in design.LOAD.finditer(base)}
            reconstructed = []
            seen = set()
            for line in data.splitlines(keepends=True):
                if line.startswith(b"RTIload"):
                    tag = line.split()[0].removeprefix(b"RTIload")
                    self.assertNotIn(tag, seen)
                    seen.add(tag)
                    native_line = original_loads[tag]
                    drain = design.LOAD.fullmatch(native_line)[3]
                    end = b"ti_pkj"+tag
                    wire = b"ti_pkw"+tag if tau else end
                    self.assertEqual(line.strip(),b"RTIload"+tag+b" ("+end+b" "+drain+b") resistor r="+f"{total-10:.8g}".encode())
                    self.assertIn(b"RTIpkWire"+tag+b" (vdd "+wire+b") resistor r=10\n", data)
                    self.assertIn(b"CTIpk"+tag+b" ("+drain+b" 0) capacitor c=2f\n", data)
                    if tau:
                        self.assertIn(b"LTIpk"+tag+b" ("+wire+b" "+end+b") inductor l="+f"{total*tau:.9g}p\n".encode(), data)
                    reconstructed.append(native_line+b"\n")
                elif not line.startswith((b"RTIpkWire",b"CTIpk",b"LTIpk")):
                    reconstructed.append(line)
            self.assertEqual(seen, set(original_loads))
            self.assertEqual(len(seen),16)
            for prefix,count in ((b"LTIpk",16 if tau else 0),(b"RTIpkWire",16),(b"CTIpk",16)):
                self.assertEqual(len(re.findall(b"^"+prefix,data,re.M)),count)
            self.assertEqual(b"".join(reconstructed),base)
            unique.add(sha256(data).hexdigest())
        self.assertEqual(len(unique),72)
        self.assertTrue(unique.isdisjoint(design.prior_input_hashes()))

    def test_window_interior_and_clock_endpoints(self):
        def path(at, voltage):
            return {"time_s":at,"nodes":{"handoff":{"positive_V":voltage,"negative_V":0.1}}}
        times = [0.,1.,2.,3.,4.]
        values = {"p":[99.,1.,-2.,3.,99.],"n":[0.1]*5}
        window = case.excursion(times,values,("p","n"),path(0.5,1.),path(3.5,4.),0.9,0.5)
        self.assertEqual(window["samples"],5)
        self.assertEqual(window["minimum"]["time_s"],2.)
        self.assertEqual(window["maximum"]["time_s"],3.5)
        self.assertAlmostEqual(window["minimum"]["error_lsb"],-6.)
        self.assertAlmostEqual(window["maximum"]["error_lsb"],6.)
        self.assertIsNone(case.excursion(times,values,("p","n"),path(None,0.),path(3.,0.),0.9,0.5))
