"""Independent release replay checks on exact-grid and fractional-grid conversions."""
from bisect import bisect_left
from copy import deepcopy
import unittest

import release_witness as release

PS = 1.e-12


def fixture():
    period = 1./1.75e9
    step = .25*PS
    master = 38*PS
    slots = [dict(index=i,expected_code=64-i,source_diff_V=(.5-i)*(.1/128)) for i in (0,1)]
    wave = dict(strobe_s=step, period_s=period, lsb_V=.1/128, vdd_V=.9,
                stop_s=2*period, saved_signals=list(release.REQUIRED_NODES), conversions=slots)
    settings = dict(active_bank=0,active_branch=0,master_clock_node=release.PHI,
                    master_clock_nodes=[release.PHI],freeze_slots=[])
    for key,pair in release.PAIRS.items():
        settings[("primary_hold" if key=="hold" else key)+"_pair"] = list(pair)
    rows = []
    values = {n:[] for n in release.REQUIRED_NODES}
    times = values["time"] = [k*step for k in range(2600)]
    def line(t, role, slot):
        tau = (t-slot["index"]*period)/PS-38.
        slope = dict(source=0.,bus=.01,hold=.5,cml_input=.5,cml_output=-2.)[role]
        diff = slot["source_diff_V"] + slope*tau*wave["lsb_V"]
        return .72+diff/2, .72-diff/2
    for t in times:
        slot = slots[int(t >= period)]
        tau = (t-slot["index"]*period)/PS
        for role,(p,n) in release.PAIRS.items():
            x,y = line(t,role,slot)
            values[p].append(x)
            values[n].append(y)
        values[release.PHI].append(.9*min(1.,max(0.,38.5-tau)))
    def point(t,slot):
        nodes = {}
        for role in release.PAIRS:
            x,y = line(t,role,slot)
            nodes[role] = dict(diff_V=x-y,cm_V=(x+y)/2)
        return dict(time_s=t,nodes=nodes)
    for i,slot in enumerate(slots):
        base = i*period
        spec = dict(conversion=i,target_code=slot["expected_code"],target_diff_V=slot["source_diff_V"])
        settings["freeze_slots"].append(dict(spec,master_s=base+master))
        start = point(base+master,slot)
        assist = {}
        for ps in (37.5,38,38.5,39,39.5,40):
            t = base+ps*PS
            j = bisect_left(times,t)
            k = j if times[j]==t else j-1
            assist["zero_"+str(ps)] = dict(point(t,slot),trace_bracket_s=[times[k],times[j]],
               bracket_voltage={n:[values[n][k],values[n][j]] for n in release.PAIRS["cml_output"]})
        row = dict(spec, assist_witness=assist, sample_path=dict(master=start),
                   track_witness=dict(after_standard=point(base+41*PS,slot)),
                   bus_at_master=start["nodes"]["bus"], primary_hold_at_master=start["nodes"]["hold"],
                   source_at_master=start["nodes"]["source"], untouched_score=False)
        rows.append(row)
    return rows, values, wave, settings


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.rows,self.values,self.wave,self.settings = fixture()
        release.attach(self.rows,self.values,self.wave,self.settings)

    def test_measured_delta_and_interpolated_corner(self):
        release.verify(self.rows,self.wave,self.settings)
        for row in self.rows:
            release.verify([row],self.wave,self.settings)
            w=row["release_witness"]
            self.assertFalse(row["untouched_score"])
            self.assertEqual(len(w["points"]),9)
            self.assertAlmostEqual(w["points"]["38"]["phi_V"],.45,places=8)
            self.assertTrue(w["points"]["38.75"]["clock_low_both_endpoints"])
            self.assertAlmostEqual(w["deltas_lsb"]["38_to_41"]["hold"],1.5,places=8)
            self.assertAlmostEqual(w["deltas_lsb"]["38_to_41"]["cml_output"],-6.,places=8)
            self.assertAlmostEqual(w["deltas_lsb"]["38.75_to_41"]["hold"],1.125,places=8)
        # A bracket straddling 38.5 contains a nonzero sample on its left.
        corner=self.rows[1]["release_witness"]["points"]["38.5"]
        self.assertGreater(corner["phi_V"],0.)
        self.assertFalse(corner["clock_low_both_endpoints"])

    def test_reject_mutated_measurements_and_native_readbacks(self):
        def edits(row):
            w=row["release_witness"]
            p=w["points"]["38.75"]
            return [(p["bracket_voltage"][release.PHI],0,.3),
                    (p["bracket_voltage"]["ti_h1p0"],1,.01),
                    (p["nodes"]["hold"],"diff_V",.01),
                    (p,"phi_V",.01),(p,"time_s",0.),(p,"trace_bracket_s",[0.,1.]),
                    (w["deltas_lsb"]["38_to_41"],"hold",0.),
                    (row["track_witness"]["after_standard"]["nodes"]["hold"],"cm_V",.2),
                    (row["assist_witness"]["zero_39"]["bracket_voltage"]["ti_xfer_p0"],1,.1),
                    (row["bus_at_master"],"diff_V",-.2)]
        for i in range(len(edits(self.rows[1]))):
            row=deepcopy(self.rows[1])
            target,key,value=edits(row)[i]
            target[key]=value
            with self.assertRaises(ValueError):
                release.verify([row],self.wave,self.settings)
        with self.assertRaises(ValueError):
            release.verify([{}],self.wave,self.settings)

    def test_reject_overwrite_and_reversed_polarity(self):
        with self.assertRaises(ValueError):
            release.attach(self.rows,self.values,self.wave,self.settings)
        bad=dict(self.settings,bus_pair=["ti_busn","ti_busp"])
        with self.assertRaises(ValueError):
            release.verify(self.rows,self.wave,bad)
