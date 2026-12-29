"""Reproduce the account-one handoff evidence from the completed native reports."""
from hashlib import sha256
import json
import math
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCES = {
    "transfer": ("PAM4_GAIN_TRANSFER_PAIR", "TRANSFER", "paired_comparison.json",
                 "2239dfe6994427518e508bccf86761bfbd20cde1ef753b17fa0e36fd3ffd5783"),
    "aperture": ("PAM4_GAIN_APERTURE_REPORT", "APERTURE", "study_report.json",
                 "a5ad5908e93a711e14d5d0dbd0805723c75091cefd3c4019f6d193bcc54cf686"),
}


def read_source(kind):
    env, subject, filename, pin = SOURCES[kind]
    path = Path(os.environ.get(env, HERE.parent / f"PAM4_TI112_{subject}_ACCT1_TT_20261201_RESULTS" / filename))
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError(f"Incorrect native {kind} evidence")
    return json.loads(raw)


def span(slots, edge, which):
    rows = [slots[i] for i in (1, 2)]
    if [(row["conversion"], row["target_code"]) for row in rows] != [(1, 0), (2, 127)]:
        raise ValueError("Unexpected plateau endpoints")
    nodes = [row["edges"][edge]["nodes"] for row in rows]
    output = "cml_output" if which == "trial" else "handoff"
    held = nodes[1]["hold"][which]["diff_V"] - nodes[0]["hold"][which]["diff_V"]
    driven = nodes[1][output][which]["diff_V"] - nodes[0][output][which]["diff_V"]
    if not (math.isfinite(held) and held > 0 and math.isfinite(driven)):
        raise ValueError("Invalid measured endpoint span")
    return round(driven / held, 9)


def qualify(transfer, aperture):
    if (transfer["array_id"] != "805026" or transfer["trial_to_control_slots"] != 864
            or aperture["accepted_arrays"] != {"A":"805027"} or aperture["diagnostic_only"] is not False
            or aperture["control_array"] != "794080" or aperture["completed_cases"] != 72
            or len(aperture["hardware_groups"]) != 24
            or aperture["stage_frontend_pass"] is not False or aperture["passing_hardware_groups"]):
        raise ValueError("Native controls or physical aperture verdict do not qualify")
    rows = []
    for case in transfer["cases"]:
        if case["mode"] != "R0" or case["history"] != "plateau":
            continue
        for edge in ("low", "main"):
            rows.append(dict(family=case["hardware_group"].removesuffix("_R0"), edge=edge,
                             isolated_span=span(case["slots"], edge, "trial"),
                             loaded_span=span(case["slots"], edge, "control")))
    if len({(r["family"], r["edge"]) for r in rows}) != 16 or len(rows) != 16:
        raise ValueError("Incomplete endpoint inventory")
    # Both under- and over-unity spans occur with the original physical load.
    if (min(r["isolated_span"] for r in rows) <= 1 or
            not min(r["loaded_span"] for r in rows) < 1 < max(r["loaded_span"] for r in rows)):
        raise ValueError("The measured transfer signature differs from the planned comparison")
    return dict(qualified=True, control_array="794080", transfer_array="805026", aperture_array="805027",
                source_sha256={k: v[3] for k, v in SOURCES.items()}, aperture_passing_groups=0,
                families=8, endpoint_conversions=[1, 2], endpoint_codes=[0, 127], endpoint_spans=rows)


def verify_qualification(deep=True):
    blob = (HERE / "QUALIFICATION.json").read_bytes()
    auth = json.loads((HERE / "AUTHORIZATION.json").read_bytes())
    if sha256(blob).hexdigest() != auth["qualification_sha256"]:
        raise ValueError("Changed gain experiment qualification receipt")
    evidence = json.loads(blob)
    if evidence["qualified"] is not True or evidence["source_sha256"] != {k:v[3] for k,v in SOURCES.items()}:
        raise ValueError("Unqualified gain experiment or wrong sources")
    if deep and evidence != qualify(read_source("transfer"), read_source("aperture")):
        raise ValueError("Frozen qualification differs from native evidence")
    return evidence
