"""Lane zero: clocked P, crossed quiet P, local N with both terminals tied to hold."""
from zero_patch import clear_spec, SPAN_SCALE, REF_HI, REF_LO, REF_CM
CONTROL_HI, CONTROL_LO = REF_HI, REF_LO
PRECHARGE_BITS = (5,1,0)
PRECHARGE_WIDTH_NM = 240
CONTROL_PRECHARGE_WIDTH_NM = 240


def precharge_spec():
    return dict(precharge_devices=["SX","SY"], precharge_bits=list(PRECHARGE_BITS), precharge_width_nm=PRECHARGE_WIDTH_NM,
                control_precharge_width_nm=CONTROL_PRECHARGE_WIDTH_NM,
                trim_bits=[5,2,1,0], trim_pq_aF={"b5":[1,9],"b2":[6,4],"b1":[4,6],"b0":[8.3,1.7]},
                control_trim_pq_aF={"b5":[6,4],"b1":[4,6],"b0":[7.5,2.5]},
                zero_window_ps=[], neutral_edges_ps=[], control_neutral_edges_ps=[], mask_dc_V=0.0, **clear_spec(),
                control_reference_span_scale=1.02,control_reference_hi_V=CONTROL_HI,control_reference_lo_V=CONTROL_LO)


from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
TG_NAME = 'PAM4_TI112_CML_TGCROSS_ACCT2_TT_20261216'
TG_MANIFEST = '541849f989f2077ce42239c67639f05ba9b2e692075cc810c96afedd5b72d3e8'
TG_AUTH = 'da19befa7065a501dad72ddbce3b433100dc954cdd2b414766f9dd824c12f06f'
CONTROL_REPORT = '3a0cebd9f310b6aac952ceaa1f89038061d552164317d8d400c568b4ff909f5f'
PAIRED_SHA = '0a2ac5ca90e9e7fb3127663a59ee3d2ff26ca9eb8af9c2f88c6180f2f1a39bec'
EVIDENCE_SHA = '616a3080a0cc5c46659bacf6c5d1c348f63dbf072e2d9be9df3bddbde0604754'
INVENTORY_SHA = 'dfa3f0215bebdfbff5d08a499f52720fa6260f67ed0c2ccb145b6673adb9d1b0'
ABSENT_PINS = {'0': '542b1d3dd337f2831607d7924838739e7fefa2c903c197fbb31ffa134490f8ea', '1': '33acfd0a6c3f93924b1be34708ee0bafddbef48fba4018e154b7e2b1e796d665', '2': '9f138ff88dd238a530485bda8a92d92b4ffd850ccc83b76c32f1566770e721e7', '3': '7170233ef85a665d765731260223f85846ecefaede06a5a386a3dfda98ff40b4', '4': 'a12f9f259e41fd94df96ed9cfa449f5c34e314de457baffa51367d8ad1deccd5', '5': 'a5a7ec7e536ab383dc4c083df455b43d4f4fef5da9842922955e3d83923b5601'}
DRIVEN_PINS = {'0': '97cc2414b685f2f6247da70868e13336fc1be1b50f0a9f8e06b1e4c65073dc87', '1': '3592a506f4463a448a5e7f239fdc3e193433606a2ace7fd5e528ab4bac5376bb', '2': 'e0c320ff7ba0e533b758c51873cc7ea44392031b6dbe8bee64e18eed4573c161', '3': '5531111a020dd1c5f1f7ea56f16c1532a2da9f80f3f78d309cd72ac7e93311d1', '4': '59c2881f9b8b0d96ce3d2c89430c2e6a77060e92d56b8d4ab820b6fdfd98b295', '5': '4d17673ef93f1cefbbae2e9787a949ae07be6e71bed18f98cf507c5d56d40d6d'}
PRIOR_INPUT_COUNT = 3777
STAGE, ACCOUNT = "A", "second"
MODES = ('PADWIRE',)
PARENT_MODE = 'TGCROSS'
REFERENCE_PINS = {'0': 'fd71aea58e389638248eb079e9efd39f419dd5500e37698ea75c38166e220cbc', '1': '692cd3d1675e81de28187c710086abef1013f58dccd5bb22030ee760f5f72ca1', '2': '6cf3ab5015c2a694a08d2514c04ca934e45f0d96668d1c0cf7a9a98ba66a7756', '3': 'b900e0ba0660e7c0ccfddf5c9697983072c1f721d28590f76779142094833ee0', '4': 'b0885b5a1345b4b1a97909773f32af2ffa5de8b7d3eb92de3ea306599db3c602', '5': '9435ae04017d963455c6c5cdd69bd46ef4a6cb7a6869ed7c724b5e4415910600'}
QUIET_PINS = {'0': '224955ad81566f14494b2c9f1f1703740976285760122c091d091ac3e4122b71', '1': 'dc60a6bb7bc7716539c13d4ce52c3520773543cfcbd1a49d8326fa3334aeff0c', '2': '654c2c8e347e86e7c91834b70e084a6744124a726c22b1dabc4124194fac0840', '3': '978b3765bb2902b10aec43eda6ac2f5a4733edd1e4e12bd61d6a080b33970b74', '4': '43468e7814b41972aa4ac0d4ec3a7f83fc1baeacb255c8116689ea6e5c552d7b', '5': '3f1bb1f3f61cf73e38e83360786ec01dfcec5f02b9349a639a1b9f83b00ddf2d'}
HOLD_GATE = 'clock'
import ff_input as fir
FIR_BASE_PINS={'0': 'b80b14a78f58af46acc0ac47d456d2506bbc5b3011096fc8b72dd89304b76e10', '1': '11e185497f59d3a57d79a3cf04e0fd6b277d6e4643f87be299b7e8eca534a023', '2': '4611b234c9046c98e8337147be49922987254c943c326dd2c300503774aef618', '3': '5b447b25b73c7a960bdb8c57d73617798fe1a95f5529ad0978ab3839fdced18a', '4': 'e1a202436cd1c85de229f6f3309facf841ad35055cce779ea1dab98cb585cf40', '5': '3b49a84c9b0dc9709ea79f1a9094929d4421bb1bb57ab634c1de3ed4403e9ecd'}
import bit_patch
import center_patch
import cell_patch
import bridge_patch
import step_patch as step
import loadreturn_patch as fan
CROSS_PINS = {'0': '319777c5ecf6b872fe99c113e4fa3c091b2336d889d3469b3663fc40250e72e2', '1': '227e6d9c1ef09cdfc5a8f8b0c9e88d60fbe0486dc442d00587b0ba112fc53f17', '2': '273d6f64e363e82244c9f0218e5cddeaf86185cad29bcded545942b0aa73660b', '3': 'be5b8d8e12e5475a9f4ff6ba3c89f9af92e7b470a7e9c537750be2e5ddb3e16b', '4': 'bc54ba975452be58749be26ffca192fffc3384b1cebabe29b7a8efbfc0b5e993', '5': '8b0a81be64e19690dd6e27d7f4356838cd833496ee1f5bfe5f87e44bdd01d7d3'}
RETX2_BASE_PINS={'0': 'a3f0af8ddc4920b639eedfc56c0f9ee6aa008dc6d083509d228c2976d2bca71c', '1': '5c4f089fc14bf06157c9ba67f5946ab840e8ff5a492764a3d310b94f2bdea3d9', '2': '098407c10619c389972efed2f8c2b715a8a3fee4f7a228c54f4f8f37757e740d', '3': '819ec16698b217c856437d3f0d40edefe93fff92ecd2ea2b7d63b19994ebdca0', '4': 'be886120aad1881348ab3ebe4b94183c131219c0b3634e12be4f77c63ae593d0', '5': 'de96a587ca681ded1753a15974c8c20187f67268e6cf55d5de7ea5f68b568483'}
COARSE_BASE_PINS={'0': '246d7195e7734047014412ed443543daf3ef5f92ea69eb8c6f4eda3c55b5bf84', '1': '2dbfecbe3577081f2a960949a1f67120025725ac2c3d9520a74c9e5c65456319', '2': '70ba8b3cd64af9b9f1ff0f721e3e605f910c06f33d31f4adc4cbc086dd94d274', '3': '9fd9834bbe37ebddb55414727d3c3a36383b44a2a32ba629762998355f62f927', '4': '6a9da15248c8c3f6a87fd54b11931d0cd4214ec018af697a89b5d5808c13a96b', '5': 'a5f681fcd061afdca427e6829a65742d0d246c4872673c4773e2cbb0ea5f72e4'}
SINGLE_BASE_ARRAY = "856171"
SINGLE_BASE_PINS = {str(i): h for i,h in enumerate(cell_patch.SINGLE_PINS["RETX2"])}
MATCHED_ARRAY = '856804'
MATCHED_PINS = {'0': '16636108172638f3a7af13468ce057f4a42287f2ac94a7f8ee79b89d988ed4b4', '1': '8716b740371f740fe3301d4c986516f3d2262d07e0d2397a37736e9e9fe6b7a6', '2': '10f4ecc1068751ff121f3154d87a3735ac18ddbfd74f28ecd8bf9bc0ae702385', '3': '3e701472a9ad5148ead938b528a2efd447100de00dbfb9fbfc7e2ffe1f3dd4f5', '4': '0906df9fc40555546731ccb67329b73d9602bf7f57e2c784ad9d95fee5e8692d', '5': '2a1ae6bb41e833e8c65bb7b1b5aaf42f9c8912848c58a7cf74f049bff2533922'}
BRIDGE_FF = 4.4
BRIDGE_CONNECTION = "cross"
UNILATERAL = False
U_BANK = None
U_GAIN = None
DRIVE_LIMIT_MV = None
EXTRA_HOLD_FF = 0.
FIR_SCALE = step.K
CENTER_BASE_PINS={'0': 'd1c34cc49ff09017089d7fc6b5e346917f004535eb46e35bccc40292a43272e4', '1': '76a5b6cf14ffff6edf6ee0706de4809acbd4adb77d002f42080cbf61baf7e6cc', '2': 'c0865b0e2916bd0fd2582ee0312a1b5a29375977b55190ebd89a1aaca2793ec4', '3': '0530f0c1cb397baf941c752a0cc7fc6edb60881d99ece82e3c648b5a1430f82f', '4': '79c12cd50ea4e9e043080709998a11ffc44a43c45625f12a0752de4840b1a19f', '5': '17cc74b4d1b1f3d1e4a4211e2483226daeafd9beeea9543dcf370ef50dfc55c2'}
DECISION_BASE_PINS={'0': '8bc0b7b1e5e06d70ed2cc3516babf5e9de3274567b66bf1bf75cbca73ba65856', '1': 'e0ee9513943091e00cdb818ddea8f535f7c6672c947357cf118b58768a50dc5c', '2': '36e2287f7c552b1e874fb9ecbbb8c24009853398fae81566f60b7dd289c41129', '3': 'aea5ebc0ec3218a3822cbab60eeaadd32d5be204ee3c0f7eebfdcc6c1eed30f0', '4': '02b5021b2f862e994b1f969a93d7c5a6d3f67d16157898a50504088bb05e29f8', '5': '8c6b2e44fa9fd2c9bdc9bf27b7de15b7025b9b628fcfc8eff1e5bd53979a4e5c'}
FIR_TAPS=step.taps('TAPSHIFT')
FIR_UI=fir.UI
QIN_PMOS_NM = 500
CONTROL_ARRAY = "852260"
TRACK_OHM = None
SHUNT_OHM = fan.SHUNT
COARSE_GAIN = 0.7893458881845794
GAIN = 1.0
REPLICAS = 1
CONTROL_IDS = tuple(range(6))
CASE_IDS = tuple(range(6))
STIMULI = ("plateau", "alternate", "multilevel")
GATE_PAIR = ["ti_freeze_gp", "ti_freeze_gn"]
CONTROL_NODES = ["ti_freeze_blend", "ti_freeze_command"]


def checked(condition, message):
    if not condition:
        raise ValueError(message)


def sealed(path, pin):
    raw = Path(path).read_bytes()
    checked(sha256(raw).hexdigest() == pin, "Changed source: " + Path(path).name)
    return raw


@lru_cache(maxsize=1)
def load_design(env, name, manifest, authorization):
    folder = Path(os.environ.get(env, HERE.parent/name)).resolve(strict=True)
    for line in sealed(folder/"SHA256SUMS.txt", manifest).decode("ascii").splitlines():
        pin, entry = line.split("  ", 1)
        checked(Path(entry).name == entry, "Unexpected source manifest path")
        sealed(folder/entry, pin)
    source = spec_from_file_location("_original_" + name.lower(), folder/"study_design.py")
    native = module_from_spec(source)
    source.loader.exec_module(native)
    # The two packages deliberately share a local helper name. Bind the sealed
    # predecessor to its own unmodified helper without changing sys.modules.
    patch_spec = spec_from_file_location("_tg_control_helper", folder/"zero_patch.py")
    helper = module_from_spec(patch_spec)
    patch_spec.loader.exec_module(helper)
    native.patch_midpoint = helper.patch_midpoint
    native.clear_spec = helper.clear_spec
    return native, json.loads(sealed(folder/"AUTHORIZATION.json", authorization))["portable_sha256"]


def _parent():
    return load_design("PAM4_TG_PACKAGE", TG_NAME, TG_MANIFEST, TG_AUTH)


@lru_cache(maxsize=1)
def prior_input_hashes():
    inventory = json.loads(sealed(HERE/"prior_pins.json", INVENTORY_SHA))
    prior = {pin for entry in inventory.values() for pin in entry["portable_sha256"]}
    native, pins = _parent()
    checked(inventory[TG_NAME]["authorization_sha256"] == TG_AUTH
            and set(inventory[TG_NAME]["portable_sha256"]) == set(pins.values()), "Incomplete CML control pins")
    checked(_parent()[0].prior_input_hashes() <= prior and len(prior) == PRIOR_INPUT_COUNT,
            "Incorrect prior input inventory")
    checked(set(MATCHED_PINS.values()) == set(inventory['PAM4_TI112_CML_NEUTX2_ACCT2_TT_20261217']["portable_sha256"]),"Prior 1.2 fF pins")
    checked(set(CROSS_PINS.values())==set(inventory['PAM4_TI112_CML_CROSS44_ACCT2_TT_20261217']["portable_sha256"]),"Wrong physical predecessor")
    checked(set(fan.PINS.values())==set(inventory['PAM4_TI112_CML_TAPSHIFT_ACCT2_TT_20261217']["portable_sha256"]),"Wrong 857240 pins")
    checked(set(fan.LOCAL.values())==set(inventory['PAM4_TI112_CML_LOCALRESET_ACCT2_TT_20261217']["portable_sha256"]),"Wrong 857603 pins")
    checked(set(fan.BITFORK.values())==set(inventory['PAM4_TI112_CML_BITFORK_ACCT2_TT_20261218']["portable_sha256"]),"Wrong 858007 pins")
    return frozenset(prior)


@lru_cache(maxsize=1)
def evidence():
    doc = json.loads(sealed(HERE/"control_evidence.json", EVIDENCE_SHA))
    checked(doc["control_array"] == "852260" and doc["control_report_sha256"] == CONTROL_REPORT
            and doc["paired_comparison_sha256"] == PAIRED_SHA and set(doc["controls"]) == set(map(str, CONTROL_IDS)),
            "Incorrect CML TG evidence")
    return doc["controls"]


def verify_evidence(report_path, paired_path=None):
    p = Path(report_path)
    report = json.loads(sealed(p, CONTROL_REPORT))
    paired = json.loads(sealed(paired_path or os.environ.get("PAM4_TG_COMPARISON",p.with_name("paired_comparison.json")), PAIRED_SHA))
    native, pins = _parent()
    checked(report["status"] == "complete" and report["planned_cases"] == report["completed_cases"] == 6
            and report["accepted_arrays"] == {"A":"852260"} and report["manifest_sha256"] == TG_MANIFEST
            and report["authorization_sha256"] == TG_AUTH and paired["trial_array"] == "852260"
            and paired["trial_sha256"] == CONTROL_REPORT and paired["control_array"] == "851242"
            and paired["matched_conversions"] == 72 and paired["fully_comparable_apertures"] == 144,
            "Incomplete measured TG predecessor")
    for index in CONTROL_IDS:
        c, entry = report["cases"][index], evidence()[str(index)]
        spec = native.case_spec(index)
        checked(c["case_index"] == index and c["design"] == spec and c["state"] == "measured"
                and c["portable_sha256"] == pins[str(index)]
                and all(entry[k] == c[k] for k in ("portable_sha256","measurements_sha256","phase_sha256","retirement_sha256"))
                and entry["slots"] == native.evidence()[str(spec["control_case_index"])]["slots"]
                and all(entry[k] == spec[k] for k in ("rc_control_case_index","scale_control_case_index")),
                "Mismatched native control evidence")
        checked(c["stage_case_pass"] is False and spec["study_mode"] == PARENT_MODE and spec["group_index"] == index//3
                and spec["degeneration_ohm"] == 125 and len(c["rows"]) == 12
                and report["diagnostic_groups_meeting_original_gates"]==[] and not report["passing_hardware_groups"],
                "Expected measured TGCROSS controls")
        for slot, row, master in zip(entry["slots"], c["rows"], entry["master_diff_V"], strict=True):
            checked(row["primary_hold_at_master"]["diff_V"] == master and -0.1 < master < 0.1,
                    "Wrong TG master differential")
            checked(row["conversion"] == slot["conversion"] and row["target_code"] == slot["target_code"]
                    and row["target_diff_V"] == slot["target_diff_V"] and type(row["handoff_diff_pass"]) is bool,
                    "Changed paired CML stimulus")
    return evidence()


def case_ids():
    return CASE_IDS


def case_spec(index):
    checked(type(index) is int and index in CASE_IDS, "Unknown local case")
    old = _parent()[0].case_spec(index)
    kept = 0
    checked(old["study_mode"] == PARENT_MODE and old["study_account"] == ACCOUNT
            and old["input_unilateral"] is True and old["unilateral_gain"]==1. and old["unilateral_bank"]==0
            and old["control_case_index"] == index and old["group_index"] == index//3
            and old["intervention_bank"] == 0 and old["active_bank_clocked_tg_units"] == 1
            and old["active_bank_replica_units"] == REPLICAS and old["active_bank_parked_tg_units"] == kept
            and old["parallel_cells"] == 4 and old["hold_fF"] == (2.5 if index<3 else 5.)
            and old["stimulus"] == STIMULI[index%3] and old["track_assist_ohm"] is None
            and old["mask_dc_V"] == 0. and old["zero_window_ps"] == []
            and old["reference_span_scale"] == 1.02 and old["reference_common_V"] == .45
            and old["zero_lane"] == 0 and old["assist_advance_ps"] == 6 and old["output_isolated"] is True
            and all(old[k] == v for k,v in clear_spec().items()),"Unexpected switch control")
    checked(old["trim_pq_aF"]==precharge_spec()["control_trim_pq_aF"] and
            old["delayed_bank"]==4 and old["open_delay_ps"]==1.5,"Wrong parent trim or clock")
    checked(old["differential_scale"]==COARSE_GAIN and old["buffer_differential_gain"]==COARSE_GAIN
            and old["shunt_ohm"] is None and old["qin_pmos_nm"]==500,
            "Wrong reference load, gain or input")
    return dict(old,**fan.spec(MODES[0]),reference_sha256=REFERENCE_PINS[str(index)],reference_array=CONTROL_ARRAY,
                active_bank_clocked_tg_units=0,active_bank_clocked_pmos_units=2,active_bank_parked_nmos_units=0,active_bank_pmos_replica_units=2,
                hold_dummy_nmos_units=2,hold_dummy_nmos_width_nm=1500,hold_dummy_nmos_gate=HOLD_GATE,
                fir_taps=list(FIR_TAPS),fir_ui_s=FIR_UI,fir_base_array="855931",decision_base_array="855954",center_base_array="856046",coarse_base_array="856102",single_base_array=SINGLE_BASE_ARRAY,retx2_base_array="856592",bridge_fF=BRIDGE_FF,bridge_connection=BRIDGE_CONNECTION,drive_limit_mV=DRIVE_LIMIT_MV,trim_bits=precharge_spec()["trim_bits"],
                track_assist_ohm=TRACK_OHM,buffer_differential_gain=GAIN,differential_scale=GAIN,extra_hold_fF=EXTRA_HOLD_FF,fir_scale=FIR_SCALE,shunt_ohm=SHUNT_OHM,
                control_trim_pq_aF=old["trim_pq_aF"],
                active_bank_parked_tg_units=0,active_bank_replica_units=0,qin_pmos_nm=QIN_PMOS_NM,
                trim_pq_aF=precharge_spec()["trim_pq_aF"],study_mode=MODES[0],control_case_index=index,control_local_index=index,
                control_global_index=index,control_hardware_group=old["hardware_group"],
                hardware_group=PARENT_MODE+"_"+str(index//3)+"_"+MODES[0],delayed_bank=4,open_delay_ps=1.5,input_unilateral=UNILATERAL,
                unilateral_bank=U_BANK,unilateral_gain=U_GAIN,control_array=CONTROL_ARRAY)


def command_points(slots, mode):
    checked(mode in MODES, "Wrong intervention")
    pts=_parent()[0].command_points(slots,PARENT_MODE)
    checked(all(v==0 for seq in pts for t,v in seq), "Command must be zero")
    return pts


def common_input(data,spec):
    i=spec["index"]
    checked(spec==case_spec(i) and spec["reference_array"]==CONTROL_ARRAY and
            sha256(data).hexdigest()==REFERENCE_PINS[str(i)]==spec["reference_sha256"]
            ==evidence()[str(i)]["portable_sha256"],"Wrong measured TG parent")
    return data


def intervene(data,spec):
    lines=common_input(data,spec).splitlines(keepends=True)
    checked((MODES,REPLICAS,ACCOUNT,PARENT_MODE) in (
        (("PADISO",),0,"first","TGONLY"),(("PADWIRE",),1,"second","TGCROSS")),
        "Wrong primary sampler mapping")
    checked(HOLD_GATE=="clock","Wrong local gate")
    def unique(name):
        rows=[l for l in lines if l.startswith(name+b" ")]
        checked(len(rows)==1,"Wrong primary switch multiplicity")
        return rows[0]
    direct, crossed = {}, set()
    for side,opp in ((b"p",b"n"),(b"n",b"p")):
        for pol,clk,rail in ((b"N",b"ti_phi1_0",b"0"),(b"P",b"ti_phi1b_0",b"vdd")):
            checked(b"("+clk+b" 0)" in unique(b"V"+clk),"Missing master drive")
            for cross in range(1+REPLICAS):
                key=b"MTIreplica"+pol+b"0"+side+b"_1" if cross else b"MTI1"+pol+b"0"+side
                row=unique(key)
                conns,unit=row.split(b") ",1)
                terms=(b"ti_h1"+side+b"0",rail if cross else clk,b"ti_bus"+(opp if cross else side),rail)
                checked(conns==key+b" ("+b" ".join(terms) and
                        {b"w=3u",b"l=30n",b"nf=1"}<=set(unit.split()),"Unexpected TG unit")
                if pol==b"N":
                    if cross:
                        crossed.add(row)
                    else:
                        checked(row.count(clk)==1,"Invalid primary N drive")
                        direct[row]=row.replace(clk,rail,1)
    checked(len(direct)==2 and len(crossed)==2*REPLICAS, "Incorrect device multiplicity")

    # Rebuild the matched crossed-P reference, regardless of native lineage.
    if REPLICAS==0:
        for side in (b"p", b"n"):
            donor=unique(b"MTIreplicaP1"+side+b"_1")
            local=donor.replace(b"P1"+side,b"P0"+side,1).replace(b"ti_h1"+side+b"1",b"ti_h1"+side+b"0",1)
            lines.insert(lines.index(unique(b"MTI1P0"+side))+1,local)
    lines=[l for l in lines if l not in crossed]
    index=str(spec["index"])
    driven=b"".join(lines)
    absent=b"".join(l for l in lines if l not in direct)
    quiet=b"".join(direct.get(l,l) for l in lines)
    checked(sha256(driven).hexdigest()==DRIVEN_PINS[index] and
            sha256(quiet).hexdigest()==QUIET_PINS[index] and
            sha256(absent).hexdigest()==ABSENT_PINS[index],"Wrong matched physical reference")
    # Per-terminal 75 nm extension. Sheet squares use the inverse-width
    # interpolation of the one-finger 1 and 2 um units, with a 3 um check.
    replacements={}
    for side in (b"p", b"n"):
        row=unique(b"MTI1N0"+side)
        _,tail=row.split(b") ",1)
        hold=b"ti_h1"+side+b"0"
        clock=b"ti_phi1_0" if HOLD_GATE=="clock" else b"0"
        values={b"w":(b"3u",b"1.5u"),b"ad":(b"2.25e-13",b"1.125e-13"),
                b"pd":(b"6.15u",b"3.15u"),b"nrd":(b"0.096480",b"0.192993")}
        for src,dst in ((b"ad",b"as"),(b"pd",b"ps"),(b"nrd",b"nrs")):
            values[dst]=values[src]
        for w,expected in ((1,.289519),(2,.144730),(3,.096480)):
            tags={b"w=%du"%w,b"nf=1",b"l=30n",b"sd=100n",b"multi=1"}
            candidates=[l.split(b") ",1)[1].split() for l in lines
                        if b") " in l and tags<=set(l.split()) and l.split(b") ",1)[1].split()[:1]==tail.split()[:1]]
            checked(candidates and all(all(abs(float(next(t for t in c if t.startswith(prefix)).split(b"=")[1])-expected)<1e-9
                        for prefix in (b"nrd=",b"nrs=")) for c in candidates),"Inconsistent unit geometry")
        checked(round((.289519+2*.144730)/3,6)==float(values[b"nrd"][1])
                and abs((4*.144730-.289519)/3-.096480)<.00002,"Inconsistent interpolation")
        for key,(original,replacement) in values.items():
            before=key+b"="+original
            checked(tail.split().count(before)==1,"Unexpected single finger geometry")
            tail=tail.replace(before,key+b"="+replacement,1)
        replacements[row]=b"MTIhdN0"+side+b" ("+b" ".join((hold,clock,hold,b"0"))+b") "+tail
    raw=b"".join(replacements.get(l,l) for l in lines)
    checked(raw.count(b"\nBTItrackG")==14 and b"\nBTItrackG0" not in raw
            and b"\nMTI1N0" not in raw and b"\nMTIreplicaN0" not in raw
            and raw.count(b"\nMTIhdN0")==2 and raw.count(b"\nMTI1P0")==2
            and raw.count(b"\nMTIreplicaP0")==2 and raw.count(b"\nMTIreplica")==86,
            "Unexpected local hold population")
    checked(sha256(raw).hexdigest()==FIR_BASE_PINS[index],"Wrong HDCLK physical baseline")
    base=fir.apply_fir(raw,fir.TAPS['FIR4'])
    checked(sha256(base).hexdigest()==DECISION_BASE_PINS[index],"Wrong FIR4 baseline")
    original=bit_patch.apply(base,"BIT20")
    checked(bit_patch.restore(original,"BIT20")==base,"Unexpected decision path change")
    checked(sha256(original).hexdigest()==CENTER_BASE_PINS[index],"Wrong BIT20 baseline")
    coarse=center_patch.apply(original,"COARSE")
    checked(center_patch.restore(coarse,"COARSE")==original,"Unexpected trim change")
    checked(sha256(coarse).hexdigest()==COARSE_BASE_PINS[index],"Wrong COARSE baseline")
    ret=cell_patch.apply(coarse,"RETX2")
    checked(sha256(cell_patch.single(ret,"RETX2")).hexdigest()==SINGLE_BASE_PINS[index],"Wrong single cell baseline")
    checked(cell_patch.restore(ret,"RETX2")==coarse,"Unexpected cell change")
    checked(sha256(ret).hexdigest()==RETX2_BASE_PINS[index],"Wrong double cell baseline")
    trial=bridge_patch.apply(ret,'CROSS44')
    old_trial=b"".join(row.replace(b"4.4e-15",b"1.2e-15") if row.startswith(b"CTIbridge0") else row for row in trial.splitlines(True))
    checked(sha256(old_trial).hexdigest()==MATCHED_PINS[index],"Prior 1.2 fF input mismatch")
    checked(bridge_patch.restore(trial,'CROSS44')==ret,"Unexpected coupling change")
    physical=bridge_patch.apply(ret,"CROSS44")
    checked(sha256(physical).hexdigest()==CROSS_PINS[index],"Wrong 4.4 fF cross precursor")
    checked(bridge_patch.restore(physical,"CROSS44")==ret,"Incorrect feedback")
    ref=step.apply(physical,'TAPSHIFT')
    checked(sha256(ref).hexdigest()==fan.PINS[index],'Unsealed 857240')
    return fan.apply(ref,MODES[0])


@lru_cache(maxsize=6)
def _control(index):
    checked(type(index) is int and index in CONTROL_IDS, "Invalid measured 852260 index")
    native, pins = _parent()
    raw, meta = native.build(index)
    pin = sha256(raw).hexdigest()
    checked(pin == pins[str(index)] == meta["portable_sha256"] == evidence()[str(index)]["portable_sha256"]
            and meta["diagnostic"]["case"] == native.case_spec(index)
            and meta["diagnostic"]["freeze_slots"] == evidence()[str(index)]["slots"], "Wrong direct CML control")
    return raw, meta, pin


def build(index):
    spec = case_spec(index)
    raw, baseline, control_pin = _control(spec["control_case_index"])
    trial, wave = intervene(raw, spec), dict(baseline["wave"])
    pin = sha256(trial).hexdigest()
    checked(pin not in prior_input_hashes(), "Duplicate historical input")
    diagnostic = dict(baseline["diagnostic"], case=spec, study_account=ACCOUNT, study_mode=spec["study_mode"], control_sha256=control_pin)
    return trial, dict(baseline, wave=wave, diagnostic=diagnostic, portable_sha256=pin)
