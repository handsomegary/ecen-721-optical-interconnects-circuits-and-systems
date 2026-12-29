"""Check both arms of every TG, every bank clock and the measured control for every case."""
from bisect import bisect_right
from hashlib import sha256
from itertools import product
import re
import unittest

import study_design as d


DEVICES=re.compile(rb"^(MTIiso([abc])([NP])([0-7])([pn])(?:_([1-6]))?) \(([^)]+)\) ([^\r\n]+)$",re.M)
RAILS=re.compile(rb"^V(ti_(?:phi1|isock)b?_[0-7]) \([^)]*\) vsource type=pwl wave=\[([^]]+)\]",re.M)


def rail_tables(circuit):
    def parse(points):
        values=[float(x) for x in points.replace(b'\\',b'').split()]
        return values[::2],values[1::2]
    return {name.decode():parse(p) for name,p in RAILS.findall(circuit)}


def sample(rail,t):
    times,values=rail
    i=bisect_right(times,t)-1
    if i<0 or i>=len(times)-1:
        return values[0] if i<0 else values[-1]
    return values[i]+(values[i+1]-values[i])*(t-times[i])/(times[i+1]-times[i])


class IsolationTests(unittest.TestCase):
    def test_all_physical_circuits_on_original_controls(self):
        pins=set()
        groups={}
        for i in d.case_ids():
            data,meta=d.build(i)
            diag,wave=meta["diagnostic"],meta["wave"]
            spec=diag["case"]
            base,ref,base_hash=d._control(spec["control_case_index"])
            self.assertEqual(base_hash,diag["control_sha256"])
            self.assertEqual(meta["portable_sha256"],sha256(data).hexdigest())
            pins.add(meta["portable_sha256"])
            mode=spec["study_mode"]
            groups.setdefault(spec["control_hardware_group"],set()).add((spec["stimulus"],mode))
            self.assertEqual(d.PROBES,diag["primary_mid_pair"]+diag["clamp_clock_pair"]+[diag["clamp_ref_node"]])
            self.assertEqual(wave["saved_signals"],ref["wave"]["saved_signals"]+d.PROBES)
            self.assertEqual({k:v for k,v in wave.items() if k!="saved_signals"},
                             {k:v for k,v in ref["wave"].items() if k!="saved_signals"})
            self.assertFalse(spec["diagnostic_only"])
            self.assertFalse(d.PRIMARY.search(data))
            originals={m.group(1,2,3):m[6] for m in d.PRIMARY.finditer(base)}
            units=set()
            for name,leg,kind,bank,side,idx,ports,body in DEVICES.findall(data):
                self.assertEqual(body,originals[kind,bank,side])
                self.assertNotIn(name,units)
                units.add(name)
                mid=b"ti_isomid"+side+bank
                hold,bus=b"ti_h1"+side+bank,b"ti_bus"+side
                nm=kind==b"N"
                bulk=b"0" if nm else b"vdd"
                gate=(b"ti_phi1_" if nm else b"ti_phi1b_")+bank
                if leg==b"c":
                    self.assertNotEqual(mode,"SERIES")
                    self.assertEqual(idx,b"")
                    cg=(b"ti_isock_" if nm else b"ti_isockb_")+bank if mode=="CLAMP_ON" else bulk
                    self.assertEqual(ports.split(),[mid,cg,b"ti_isoref",bulk])
                else:
                    self.assertEqual(ports.split(),[mid,gate,bus,bulk] if leg==b"a" else [hold,gate,mid,bulk])
            self.assertEqual(len(units),384+32*(mode!="SERIES"))
            self.assertEqual(data.count(b"RTIisoTop (vdd ti_isoref) resistor r=189\n"),1)
            self.assertEqual(data.count(b"RTIisoBottom (ti_isoref 0) resistor r=1000\n"),1)
            self.assertEqual(len(re.findall(rb"^XTIproxy\d+[pn] ",data,re.M)),126)
            self.assertEqual(re.findall(rb"^XTIproxy.+$",data,re.M),re.findall(rb"^XTIproxy.+$",base,re.M))
            if mode=="CLAMP_ON":
                off,_=d.build(i-3)
                def tie(m):
                    line=m[0]
                    if m[2]==b"c":
                        gate=m[7].split()[1]
                        line=line.replace(b" "+gate+b" ",b" "+m[7].split()[3]+b" ")
                    return line
                self.assertEqual(DEVICES.sub(tie,data),off)
        self.assertEqual(len(pins),72)
        self.assertFalse(pins & d.prior_input_hashes())
        self.assertEqual(len(groups),8)
        for vals in groups.values():
            self.assertEqual(vals,set(product(d.STIMULI,d.MODES)))

    def test_nonoverlap_on_actual_compiled_clocks(self):
        data,meta=d.build(6)
        base,_,_=d._control(meta["diagnostic"]["case"]["control_case_index"])
        orig=rail_tables(base)
        wave=rail_tables(data)
        self.assertEqual(len(orig),16)
        self.assertEqual(len(wave),32)
        for name,points in orig.items():
            self.assertEqual(wave[name],points)
        period=8/112e9
        last=meta["wave"]["stop_s"]
        for bank in range(8):
            primary=wave[f"ti_phi1_{bank}"]
            clamp=wave[f"ti_isock_{bank}"]
            inverse=wave[f"ti_isockb_{bank}"]
            # All piecewise linear endpoints and intervening interval midpoints.
            knots=sorted(set(t for t in primary[0]+clamp[0]+[last] if 0<=t<=last))
            for t in knots+[(a+b)/2 for a,b in zip(knots,knots[1:])]:
                self.assertLess(min(sample(primary,t),sample(clamp,t)),1e-7)
                self.assertAlmostEqual(sample(clamp,t)+sample(inverse,t),0.9,places=7)
            for k in range(-1,int(last/period)+1):
                close=38e-12+bank/112e9+k*period
                for shift,val in ((0,0.),(2e-12,0.),(3e-12,.45),(4e-12,.9),
                                  (period/2-4e-12,.9),(period/2-3e-12,.45),(period/2-2e-12,0.)):
                    if 0<=close+shift<=last:
                        self.assertAlmostEqual(sample(clamp,close+shift),val,places=6)

    def test_reject_truncated_native_devices(self):
        base,_,_=d._control(d.case_spec(0)["control_case_index"])
        with self.assertRaises(ValueError):
            d.primary_devices(d.PRIMARY.sub(b"",base,count=1),"CLAMP_ON")
        with self.assertRaises(ValueError):
            d.case_spec(True)
