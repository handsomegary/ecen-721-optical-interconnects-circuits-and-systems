"""Synthetic timing fixtures only. These are not accepted simulator results."""
from bisect import bisect_left
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
import sys
import unittest

import release_witness as release


STEP = 2.5e-13
TARGETS = (64, 0, 127, 31, 96, 63, 65, 85, 42, 1, 126, 64)


def fixture(mode="DECODETAP", index=1, offset=6.76536e-18, shifts=None):
    account = "first" if mode in ("DECODETAP", "TGONLY") else "second"
    def spec(k):
        return dict(study_mode=mode, study_account=account, study_stage="A",
                    index=k, group_index=k//3, hold_fF=2.5 if k<3 else 5., stimulus=("plateau","alternate","multilevel")[k%3])
    design = SimpleNamespace(MODES=(mode,), STAGE="A", ACCOUNT=account, case_spec=spec)
    settings = dict(study_mode=mode, study_account=account, case=spec(index),
                    active_bank=0, active_branch=0, master_clock_node=release.PHI,
                    master_clock_nodes=[release.PHI], freeze_slots=[])
    for role,pair in release.PAIRS.items():
        settings[("primary_hold" if role == "hold" else role)+"_pair"] = list(pair)
    wave = dict(vdd_V=.9, lsb_V=.1/128, strobe_s=STEP, period_s=1./1.75e9,
                stop_s=6.85075e-9, saved_signals=list(release.REQUIRED_NODES), conversions=[])
    values = {n:[.7]*27404 for n in release.REQUIRED_NODES}
    times = values["time"] = [j*STEP for j in range(27404)]
    times[4725] += offset
    for j,delta in (shifts or {}).items():
        times[j] += delta
    rows = []
    for i,target in enumerate(TARGETS):
        t0 = i*wave["period_s"]
        diff = (target-63.5)*wave["lsb_V"]
        wave["conversions"].append(dict(index=i,expected_code=target,source_diff_V=diff))
        row = dict(conversion=i,target_code=target,target_diff_V=diff)
        settings["freeze_slots"].append(dict(row,master_s=t0+38*release.PS))
        for j in range(bisect_left(times,t0+36*release.PS),bisect_left(times,t0+42*release.PS)):
            pos = (times[j]-t0)/release.PS
            values[release.PHI][j] = .9*min(1.,max(0.,38.5-pos))
            for p,n in release.PAIRS.values():
                values[p][j],values[n][j] = .7+diff/2,.7-diff/2
        nodes = {role:dict(diff_V=diff,cm_V=.7) for role in release.PAIRS}
        assist = {}
        for t in (37.5,38,38.5,39,39.5,40):
            at = t0+t*release.PS
            right = bisect_left(times,at)
            left = right if times[right]==at else right-1
            assist["zero_"+str(t)] = dict(time_s=at,nodes=nodes,trace_bracket_s=[times[left],times[right]],
                bracket_voltage={n:[values[n][left],values[n][right]] for n in release.PAIRS["cml_output"]})
        row.update(assist_witness=assist,sample_path=dict(master=dict(time_s=t0+38*release.PS,nodes=nodes)),
                   track_witness=dict(after_standard=dict(time_s=t0+41*release.PS,nodes=nodes)),
                   source_at_master=nodes["source"],bus_at_master=nodes["bus"],primary_hold_at_master=nodes["hold"])
        at = t0+41*release.PS
        right = bisect_left(times,at)
        left = right if times[right]==at else right-1
        after = row["track_witness"]["after_standard"]
        after["trace_bracket_s"] = [times[left],times[right]]
        for role in ("hold","cml_input","cml_output"):
            p,n = release.PAIRS[role]
            after["nodes"][role]["bracket_voltage"] = dict(
                positive_V=[values[p][left],values[p][right]],
                negative_V=[values[n][left],values[n][right]])
        rows.append(row)
    return design,rows,values,wave,settings


class ReleaseGuardTests(unittest.TestCase):
    def rejected(self,setup):
        design,rows,values,wave,settings = setup
        with patch.dict(sys.modules,study_design=design), self.assertRaises(ValueError):
            release.attach(rows,values,wave,settings)
        self.assertFalse(any("release_witness" in r for r in rows))

    def test_two_trials_all_indices_and_both_reported_offsets(self):
        for mode in ("DECODETAP","LOCALRESET"):
            for i in range(6):
                setup = fixture(mode,i,(6.225688e-18,6.76536e-18)[i%2])
                design,rows,values,wave,settings = setup
                with patch.dict(sys.modules,study_design=design):
                    release.attach(rows,values,wave,settings)
                    release.verify(rows,wave,settings)
                    release.verify([rows[2]],wave,settings)
                self.assertEqual([r["conversion"] for r in rows if "grid_exception" in r["release_witness"]],[2])
                w = rows[2]["release_witness"]
                exc = w["grid_exception"]
                t = values["time"][4725]
                self.assertEqual(exc["original_sample_s"],t)
                self.assertEqual(exc["offset_s"],t-4725*STEP)
                self.assertEqual(exc["case_index"],i)
                self.assertEqual(exc["study_mode"],mode)
                self.assertEqual(w["points"]["38.25"]["trace_bracket_s"],values["time"][4724:4726])
                self.assertEqual(w["points"]["38.5"]["trace_bracket_s"],values["time"][4725:4727])

    def test_no_exception_for_regular_trace_and_strict_controls(self):
        for mode in ("DECODETAP","LOCALRESET","TGCROSS","TGONLY"):
            _,rows,values,wave,settings = fixture(mode,offset=.25e-18)
            release.attach(rows,values,wave,settings)
            self.assertFalse(any("grid_exception" in r["release_witness"] for r in rows))
            release.verify(rows,wave,settings)
        for mode in ("TGONLY","TGCROSS","PONLY","PCROSS","TGPC","OTHER"):
            self.rejected(fixture(mode))

    def test_outside_guard_and_invalid_trial(self):
        for offset in (-6.81e-18,-9e-18,6.81e-18,9e-18):
            self.rejected(fixture(offset=offset))
        self.rejected(fixture(index=6))
        for k,v in (("index",True),("group_index",1),("study_account","second"),("study_stage","B")):
            setup = fixture()
            setup[-1]["case"][k] = v
            self.rejected(setup)
        setup = fixture()
        setup[0].MODES = ("LOCALRESET",)
        self.rejected(setup)

    def test_real_clock_amplitude_neighbor_and_axis_still_checked(self):
        setup = fixture()
        setup[2][release.PHI][4725] += 2e-6
        self.rejected(setup)
        for j in (4724,4726,152):
            setup = fixture()
            setup[2]["time"][j] += 2e-18
            self.rejected(setup)
        setup = fixture()
        for v in setup[2].values():
            v.pop()
        self.rejected(setup)
        setup = fixture()
        setup[1].pop()
        self.rejected(setup)

    def test_replay_requires_actual_shared_rails_and_original_evidence(self):
        design,rows,values,wave,settings = fixture()
        with patch.dict(sys.modules,study_design=design):
            release.attach(rows,values,wave,settings)
            with self.assertRaises(ValueError):
                release.verify([rows[2],rows[2]],wave,settings)
            for edit in ("offset","record","rails","shared","other"):
                copies = deepcopy(rows)
                w = copies[2]["release_witness"]
                if edit == "offset":
                    w["grid_exception"]["offset_s"] = 6e-18
                elif edit == "record":
                    del w["grid_exception"]
                elif edit == "rails":
                    w["points"]["38.25"]["bracket_voltage"]["srcp"][1] += .001
                elif edit == "shared":
                    w["points"]["38.25"]["trace_bracket_s"][1] -= 1e-19
                else:
                    copies[1]["release_witness"]["points"]["38.25"]["trace_bracket_s"][1] += 2e-18
                with self.assertRaises(ValueError):
                    release.verify(copies,wave,settings)

    @staticmethod
    def zero_fixture(mode="DECODETAP", index=4, delta=-3.582858e-18, plus=0.):
        data = fixture(mode,index,plus)
        times = data[2]["time"]
        times[2445] += delta
        data[1][1]["assist_witness"]["zero_40"]["trace_bracket_s"][0] = times[2445]
        return data

    def test_zero_endpoint_reconstruction(self):
        for mode,delta in (("DECODETAP",-3.582858e-18),("LOCALRESET",-3.584520e-18)):
            design,rows,v,w,s = self.zero_fixture(mode,delta=delta)
            with patch.dict(sys.modules,study_design=design):
                release.attach(rows,v,w,s)
                release.verify(rows,w,s)
                release.verify([rows[1]],w,s)
                point = rows[1]["release_witness"]
                self.assertEqual(point["points"]["40"]["trace_bracket_s"],v["time"][2445:2447])
                rec = point["grid_exception"]
                self.assertEqual(rec["grid_index"],2445)
                self.assertEqual(rec["neighbors_s"],v["time"][2444:2447:2])
                self.assertEqual(rec["offset_s"],v["time"][2445]-2445*STEP)
                rec["offset_s"] = 0.
                with self.assertRaises(ValueError):
                    release.verify(rows,w,s)

    def test_zero_endpoint_scope(self):
        for mode in ("TGONLY","TGCROSS","OTHER"):
            self.rejected(self.zero_fixture(mode))
        for delta in (7e-18,-7e-18):
            self.rejected(self.zero_fixture(delta=delta))
        for j in (2444,2446):
            case = self.zero_fixture()
            case[2]["time"][j] += 1.1e-18
            self.rejected(case)
        self.rejected(self.zero_fixture(plus=6.2e-18))

    def test_zero_endpoint_keeps_clock_and_assist(self):
        case = self.zero_fixture()
        case[2][release.PHI][2445] = 1.e-4
        self.rejected(case)
        case = self.zero_fixture()
        case[1][1]["assist_witness"]["zero_40"]["trace_bracket_s"][0] = 2445*STEP
        self.rejected(case)
        case = self.zero_fixture()
        case[2][release.PAIRS["cml_output"][0]][2445] += .01
        self.rejected(case)

    @staticmethod
    def plateau_fixture(mode="DECODETAP", index=3, delta=4.865e-18, plus=0.):
        data = fixture(mode,index,plus)
        _,rows,v,_,_ = data
        v["time"][20736] += delta
        # Nonconstant bus pair distinguishes actual from rounded interpolation.
        for n in release.PAIRS["bus"]:
            v[n][20735] -= .01
            v[n][20736] += .02
        saved = rows[9]["track_witness"]["after_standard"]
        saved["trace_bracket_s"] = v["time"][20735:20737]
        for role in ("hold","cml_input","cml_output"):
            p,n = release.PAIRS[role]
            saved["nodes"][role]["bracket_voltage"] = dict(
                positive_V=v[p][20735:20737],negative_V=v[n][20735:20737])
        return data

    def test_plateau_endpoint_actual_time_and_voltage(self):
        for mode,delta in (("DECODETAP",4.8645e-18),("LOCALRESET",4.8657e-18)):
            design,rows,v,w,s = self.plateau_fixture(mode,delta=delta)
            v["time"][20737] += .25e-18
            before = deepcopy(rows)
            with patch.dict(sys.modules,study_design=design):
                release.attach(rows,v,w,s)
                release.verify(rows,w,s)
                release.verify([rows[9]],w,s)
            witness = rows[9]["release_witness"]
            point = witness["points"]["41"]
            ex = witness["grid_exception"]
            left,t = v["time"][20735:20737]
            self.assertEqual((ex["case_index"],ex["conversion"],ex["target"],ex["grid_index"],
                              ex["affected_brackets"],ex["endpoint"]),(3,9,1,20736,["41"],"right"))
            self.assertEqual(ex["original_sample_s"],t)
            self.assertEqual(ex["offset_s"],t-20736*STEP)
            self.assertEqual(ex["neighbors_s"],v["time"][20735:20738:2])
            self.assertEqual(point["trace_bracket_s"],[left,t])
            self.assertEqual(point["time_s"],9*w["period_s"]+41*release.PS)
            expected = .69+.03*(point["time_s"]-left)/(t-left)
            self.assertAlmostEqual(point["nodes"]["bus"]["cm_V"],expected,14)
            self.assertGreater(abs(expected-(.69+.03*(point["time_s"]-left)/STEP)),1e-9)
            for row in rows:
                row.pop("release_witness")
            self.assertEqual(rows,before)

    def test_plateau_case_and_neighbors(self):
        for mode in ("RETURN","LIMIT","TGONLY","TGCROSS","OTHER"):
            self.rejected(self.plateau_fixture(mode))
        for delta in (-6.9e-18,6.9e-18):
            self.rejected(self.plateau_fixture(delta=delta))
        for j in (20735,20737):
            data = self.plateau_fixture()
            data[2]["time"][j] += 1.1e-18
            self.rejected(data)
        for field,value in (("group_index",0),("stimulus","alternate"),("hold_fF",2.5)):
            data = self.plateau_fixture()
            data[-1]["case"][field] = value
            self.rejected(data)

    def test_plateau_rejects_second_event_at_attach_and_replay(self):
        self.rejected(self.plateau_fixture(plus=6.2e-18))
        design,rows,v,w,s = self.plateau_fixture()
        _,old,v2,w2,s2 = fixture("DECODETAP",3,6.2e-18)
        with patch.dict(sys.modules,study_design=design):
            release.attach(rows,v,w,s)
            release.attach(old,v2,w2,s2)
            with self.assertRaises(ValueError):
                release.verify([old[2],rows[9]],w,s)

    def test_plateau_independent_track_required(self):
        for key in ("time","hold","cml_input","cml_output"):
            data = self.plateau_fixture()
            saved = data[1][9]["track_witness"]["after_standard"]
            if key == "time":
                saved["trace_bracket_s"][1] = 20736*STEP
            else:
                saved["nodes"][key]["bracket_voltage"]["positive_V"][0] += 1e-10
            self.rejected(data)

    def test_plateau_replay_tampering(self):
        design,rows,v,w,s = self.plateau_fixture("LOCALRESET")
        with patch.dict(sys.modules,study_design=design):
            release.attach(rows,v,w,s)
            for key in ("time","voltage","offset","point","endpoint","removed"):
                copies = deepcopy(rows)
                saved = copies[9]["track_witness"]["after_standard"]
                witness = copies[9]["release_witness"]
                if key == "time":
                    saved["trace_bracket_s"][1] = 20736*STEP
                elif key == "voltage":
                    saved["nodes"]["cml_output"]["bracket_voltage"]["negative_V"][1] += 1.e-10
                elif key == "offset":
                    witness["grid_exception"]["offset_s"] = 4.8641e-18
                elif key == "point":
                    witness["points"]["41"]["trace_bracket_s"][1] = 20736*STEP
                elif key == "endpoint":
                    witness["grid_exception"]["endpoint"] = "left"
                else:
                    del witness["grid_exception"]
                with self.assertRaises(ValueError):
                    release.verify(copies,w,s)

    def test_any_release_endpoint_both_directions(self):
        # Previously unlisted conversion, new case and new grid indices.
        c = 5
        for k,ps in enumerate(release.OFFSETS_PS):
            at = c/1.75e9+ps*release.PS
            for side in (0,1):
                j = int(at/STEP)+side
                for offset in (-6.79e-18,1.01e-18):
                    with self.subTest(ps=ps,side=side,offset=offset):
                        design,rows,v,w,s = fixture(("DECODETAP","LOCALRESET")[side],k%6,0.,{j:offset})
                        with patch.dict(sys.modules,study_design=design):
                            release.attach(rows,v,w,s)
                            release.verify(rows,w,s)
                            release.verify([rows[c]],w,s)
                        witness = rows[c]["release_witness"]
                        ex = witness["grid_exception"]
                        self.assertEqual(ex["grid_index"],j)
                        self.assertEqual(ex["original_sample_s"],v["time"][j])
                        self.assertEqual(ex["neighbors_s"],v["time"][j-1:j+2:2])
                        self.assertEqual(ex["off_grid_samples"],1)
                        self.assertIn(str(ps),ex["affected_brackets"])
                        self.assertEqual(witness["points"][str(ps)]["trace_bracket_s"][side],v["time"][j])
                        self.assertEqual(ex["sample_voltage"],{n:v[n][j] for n in release.REQUIRED_NODES})

    def test_exact_grid_shift_and_json_replay(self):
        import json
        # Sample 153 at 38.25 ps moves to either side of a nominal timestamp.
        for delta in (-4.6e-18,4.6e-18):
            design,rows,v,w,s = fixture(offset=0.,shifts={153:delta})
            with patch.dict(sys.modules,study_design=design):
                release.attach(rows,v,w,s)
                replay = json.loads(json.dumps(rows,sort_keys=True))
                release.verify(replay,w,s)
            ex = rows[0]["release_witness"]["grid_exception"]
            self.assertEqual(ex["grid_index"],153)
            self.assertEqual(ex["affected_brackets"],["38.25"])
            self.assertEqual(ex["endpoint"],"left" if delta<0 else "right")

    def test_two_distinct_samples_in_one_slot(self):
        self.rejected(fixture(shifts={4729:-3e-18}))
        self.rejected(fixture(offset=0.,shifts={153:4.6e-18,164:3e-18}))

    def test_unshared_endpoint_independent_evidence(self):
        design,rows,v,w,s = fixture(offset=0.,shifts={153:4.e-18})
        with patch.dict(sys.modules,study_design=design):
            release.attach(rows,v,w,s)
            for edit in ("rail","neighbor","sample","label","brackets","index"):
                row = deepcopy(rows[0])
                witness = row["release_witness"]
                exc = witness["grid_exception"]
                if edit=="rail":
                    # Equal rail shifts would change common mode but not differential.
                    for node in release.PAIRS["bus"]:
                        exc["sample_voltage"][node] += 1e-6
                elif edit=="neighbor":
                    exc["neighbors_s"][1] += 2e-18
                elif edit=="sample":
                    exc["original_sample_s"] += .1e-18
                elif edit=="label":
                    exc["endpoint"] = "left"
                elif edit=="brackets":
                    exc["affected_brackets"].append("38.5")
                else:
                    exc["grid_index"] = 154
                with self.assertRaises(ValueError):
                    release.verify([row],w,s)
