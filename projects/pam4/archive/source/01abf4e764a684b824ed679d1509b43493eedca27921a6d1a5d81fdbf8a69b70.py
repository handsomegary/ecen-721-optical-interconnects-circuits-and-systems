"""Trial-gated reinforcement of the bit-1 reference command, with no new stimulus."""
from copy import deepcopy
import math
import re


def require(ok, message):
    if not ok:
        raise ValueError(message)


def patch_b1(raw, wave):
    require(raw.endswith(b"\n") and b"\r" not in raw, "Expected LF native input")
    lines = raw.decode("ascii").splitlines()
    require(b"M_B1_TRIAL_" not in raw and b"clk3_boost" not in raw, "Wrong or repeated assist")
    require(wave["vdd_V"] == 0.9 and len(wave["conversions"]) == 12, "Wrong trial fixture")
    period = wave["period_s"]
    require(abs(period - 1 / 1.75e9) < 1e-21, "Changed period")

    def only(label):
        rows = [row for row in lines if row.startswith(label+" ")]
        require(len(rows)==1, "Missing or ambiguous " + label)
        return rows[0]

    def ports(label, nodes, cell):
        r = only(label)
        require(r.split("(",1)[-1].split(")",1)[0].split() == nodes.split()
                and r.split()[-1] == cell, "Unexpected path " + label)
        return r

    def pulse(node, initial, final, delay_ps, width_ps):
        row = only("V_" + node)
        require("(" + node + " 0)" in row and "type=pulse" in row, "Wrong pulse source")
        for name, value in dict(val0=initial, val1=final, delay=delay_ps*1e-12,
                                rise=1e-12, fall=1e-12, width=width_ps*1e-12, period=period).items():
            items = re.findall(r"(?:^|\s)" + name + r"=(\S+)",row)
            require(len(items)==1 and math.isclose(float(items[0]),value,rel_tol=1e-12),
                    "Changed pulse: "+node+" "+name)

    # Both assisted nodes must be low throughout the b1 trial, independent of data.
    pulse("conv",0,.9,72.5,484)
    pulse("convb",.9,0,72.5,484)
    pulse("trial1",0,.9,440,58)
    for i, conv in enumerate(wave["conversions"]):
        t = {s["bit"]:s for s in conv["trials"]}
        require(set(t)==set(range(7)), "Bit schedule")
        for bit, attr, ps in ((2,"read_s",440.), (1,"launch_s",440.5), (1,"compare_s",453.5),
                              (1,"read_s",497.5), (1,"trial_release_s",499.5),(0,"compare_s",504.)):
            require(abs(t[bit][attr]-i*period-ps*1e-12)<1e-19, "Changed b2/b1/b0 schedule")
    first = ports("XNDOp1", "trial1 qdecode1p conv cb1o vdd", "SAR_OAI21_X2")
    ports("XNDZp1", "trial1 qdecode1p convb c1z vdd", "SAR_NOR3_P3")
    ports("XNDIOp1", "cb1o c1o vdd", "SAR_NDINV2")
    ports("XNDIZp1", "c1z cb1z vdd", "SAR_NDINV2")
    header, end = "subckt SAR_NDINV2 (a y vdd)", "ends SAR_NDINV2"
    require(lines.count(header)==lines.count(end)==1, "Missing or ambiguous decoder inverter")
    body = lines[lines.index(header)+1:lines.index(end)]
    units = [r.split(")",1)[1] for r in body if re.match(r"MN_R[01]\s+\(y a 0 0\)",r)]
    require(len(units)==2 and units[0]==units[1] and units[0].strip(), "Unexpected inverter unit")
    at = lines.index(first)
    lines[at:at] = ["M_B1_TRIAL_Z (c1z trial1 0 0)"+units[0],
                    "M_B1_TRIAL_OB (cb1o trial1 0 0)"+units[0]]
    return ("\n".join(lines)+"\n").encode("ascii"), deepcopy(wave)
