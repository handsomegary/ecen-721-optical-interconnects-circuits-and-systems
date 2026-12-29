"""Synthetic regressions using the original study fixtures. Run from the original package."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import audit_pair as audit
JOB,CFG=audit.original(Path.cwd())
from test_release_guard import fixture, release


def inspect(shifts=None, offset=5.5e-18, edit=None):
    design,rows,v,w,s=fixture(mode=CFG["mode"],index=2,offset=offset,shifts=shifts)
    if edit:
        edit(rows,v,w,s)
    before=deepcopy(rows)
    with patch.dict(sys.modules, study_design=design):
        result=audit.inventory(release,rows,v,w,s,CFG["mode"])
    if before!=rows:
        raise AssertionError("Changed original observations")
    return result


class AuditTests(unittest.TestCase):
    def test_all_summaries_and_separate_status(self):
        from test_bridge_direct import fixture as synthetic, q
        records=synthetic(CFG["mode"])["cases"]
        for i,m in enumerate(records):
            m["bank4_rise"]=[None]*96
            m["case"]=m["design"]
            for j,row in enumerate(m["rows"]):
                w=row["release_witness"]
                w["points"]["37.5"]=w["points"]["38"]
                if i==2 and j in (0,2):
                    w["grid_exception"]=dict(conversion=j,target=row["target_code"],grid_index=153 if j==0 else 4725,
                                           offset_s=4e-18,neighbors_s=[],affected_brackets=[])
            score=dict(codes=m["codes"],raw_decisions=m["raw_decisions"],counts=m["slice_counts"],gate=m["slice_gate"])
            out=audit.summarize(q,m,score,i)
            self.assertEqual(out["original_case_pass"],None if i==2 else True)
            self.assertEqual(out["provisional_only"],i==2)
            self.assertEqual(len(out["slots"]),12)
            self.assertEqual(out["slots"][2]["first_unresolved"],None)
            self.assertEqual(out["slots"][2]["values"]["handoff55_lsb"],0)

    def test_shared_counted_once(self):
        a,copies=inspect({153:-3e-18})
        self.assertEqual([e["grid_index"] for e in a["release_events"]],[153,4725])
        self.assertEqual(a["unique_release_indices"],2)
        self.assertEqual(len(a["release_events"][1]["endpoints"]),2)
        self.assertEqual(a["original_rejection"],audit.FAIL)
        self.assertEqual(len(copies),12)

    def test_dont_assume_exactly_two(self):
        a,_=inspect({153:3e-18,7010:4e-18})
        self.assertEqual(a["unique_release_indices"],3)
        self.assertEqual([e["conversion"] for e in a["release_events"]],[0,2,3])

    def test_outside_window_is_separate(self):
        a,_=inspect({153:4e-18,10101:-7e-18})
        self.assertEqual(a["unique_release_indices"],2)
        self.assertEqual(a["axis_indices_ge_1as"],3)

    def test_normal_trace_not_eligible(self):
        for offset in (0,4e-18):
            with self.assertRaisesRegex(ValueError,"did not reproduce"):
                inspect(offset=offset)

    def test_reject_bad_neighbor(self):
        with self.assertRaisesRegex(ValueError,"invalid saved neighbors"):
            inspect({150:-4e-18,149:-3e-18})

    def test_reject_large_offset(self):
        with self.assertRaisesRegex(ValueError,"invalid saved bracket"):
            inspect({153:4e-18},offset=6.9e-18)

    def test_reject_two_in_one_slot(self):
        with self.assertRaisesRegex(ValueError,"invalid saved bracket"):
            inspect({4729:-3e-18})

    def test_reject_rail_corruption(self):
        def edit(rows,v,w,s):
            v[release.PAIRS["hold"][0]][4725]+=1e-4
        with self.assertRaisesRegex(ValueError,"gate no longer follows"):
            inspect({153:4e-18},edit=edit)

    def test_reject_bad_identity(self):
        def edit(rows,v,w,s):
            s["case"]["index"]=1
        with self.assertRaisesRegex(ValueError,"Wrong trial"):
            inspect({153:4e-18},edit=edit)

    def test_reject_independent_drain_disagreement(self):
        def edit(rows,v,w,s):
            rows[2]["assist_witness"]["zero_38.5"]["bracket_voltage"]["ti_xfer_p0"][0]+=1.e-4
        with self.assertRaisesRegex(ValueError,"drain differs"):
            inspect({153:4e-18},edit=edit)

    def test_reject_bad_axis(self):
        def edit(rows,v,w,s):
            v["time"][9000]+=5.e-15
        with self.assertRaisesRegex(ValueError,"unexpected saved axis"):
            inspect({153:4e-18},edit=edit)


if __name__=="__main__":
    unittest.main(verbosity=2)
