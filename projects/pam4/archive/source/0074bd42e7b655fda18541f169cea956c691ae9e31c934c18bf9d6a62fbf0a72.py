"""Lane-0 differential neutralization. No target, decision or future data in the mask."""
from copy import deepcopy
import math
import re

ZERO_NODES = ["ti_zero", "ti_history_p", "ti_history_n"]
PS = 1e-12


def zero_factor(t, period):
    """Fraction of differential removed at a trace time in seconds."""
    if not math.isfinite(t) or not math.isfinite(period) or period <= 39*PS:
        raise ValueError("Invalid window timebase")
    return 0.0


def patch_zero(raw, wave):
    """Keep both original sources, their common mode and all switch controls."""
    def need(ok, why):
        if not ok:
            raise ValueError(why)

    need(raw.endswith(b"\n") and b"\r" not in raw, "Expected sealed LF input")
    lines = raw.decode("ascii").splitlines()
    need(not any(k.encode() in raw for k in ZERO_NODES+["BTIZero", "M_B1_TRIAL_", "clk3_boost"]),
         "Repeated or unrelated intervention")
    need(wave["vdd_V"] == .9 and len(wave["conversions"])==12 and
         abs(wave["period_s"]-1/1.75e9)<1e-22 and
         abs(wave["main_track_close_s"]-65*PS)<1e-21 and
         abs(wave["low_track_close_s"]-55*PS)<1e-21, "Unexpected acquisition timebase")

    def only(name):
        found = [i for i,x in enumerate(lines) if x.startswith(name+" ")]
        need(len(found)==1, "Missing or duplicate "+name)
        return found[0]

    save = only("save")
    need(lines[save].split()[1:]==wave["saved_signals"] and
         {"inp","inn","ti_xfer_p0","ti_xfer_n0"} <= set(wave["saved_signals"]), "Wrong probe list")
    trial = deepcopy(wave)
    trial["saved_signals"].extend(ZERO_NODES)
    lines[save] += " "+" ".join(ZERO_NODES)
    # Copy only the period, levels and transition shape of the native clock.
    template = lines[only("V_trial1")]
    expected = dict(type="pulse",val0="0",val1="0.9",delay="4.4e-10",rise="1e-12",
                    fall="1e-12",width="5.8e-11",period="5.714285714285714e-10")
    need(template.startswith("V_trial1 (trial1 0) vsource ") and
         dict(re.findall(r"(\w+)=(\S+)", template))==expected, "Unexpected clock form")
    pulse = template.replace("V_trial1 (trial1 0)", "V_ti_zero (ti_zero 0)").replace(
        "delay=4.4e-10", "delay=1e-12").replace("width=5.8e-11","width=3.6e-11")
    need("delay=1e-12 " in pulse and "width=3.6e-11 " in pulse, "Incorrect mask edges")
    native = any(x.startswith("ETIXfer0p ") for x in lines)
    driver = "ETIXfer0" if native else "BTITarget"
    other = "BTITarget" if native else "ETIXfer0"
    need(not any(x.startswith((other+"p ",other+"n ")) for x in lines), "Ambiguous output")
    indices = []
    for side in "pn":
        i = only(driver+side)
        indices.append(i)
        tail = (" ti_scale_adj_"+side+" ti_xfer_"+side+"0 0) vcvs gain=1"
                if native else " 0) bsource v=")
        prefix = driver+side+" (in"+side
        need(lines[i].startswith(prefix+tail), "Changed handoff driver")
        lines[i] = lines[i].replace(prefix, driver+side+" (ti_history_"+side, 1)
    need(indices[0]+1 == indices[1], "Unexpected driver order")
    # At mask=0 both original values pass. At 0.9 V each output equals their mean.
    correction = "0.5*(v(ti_zero)/0.9)*(v(ti_history_p)-v(ti_history_n))"
    at = indices[1]+1
    lines[at:at] = [pulse, "BTIZerop (inp 0) bsource v=v(ti_history_p)-"+correction,
                    "BTIZeron (inn 0) bsource v=v(ti_history_n)+"+correction]
    return ("\n".join(lines)+"\n").encode("ascii"), trial


def patch_precharge(raw, wave):
    """ZERO-only diagnostic. Keep all nets. Use matched local reset geometry."""
    def need(ok, why):
        if not ok:
            raise ValueError(why)

    base = "SAR_CMP"
    target = base + "_B5_PRECHARGE"
    special = {0: base + "_B0_DRAIN_TRIM", 1: base + "_B1_TAILASSIST"}
    need(raw.endswith(b"\n") and b"\r" not in raw and target.encode() not in raw,
         "Expected untouched ZERO source")
    need(all(n.encode() in raw for n in ZERO_NODES), "Missing ZERO mask")
    lines = raw.decode("ascii").splitlines()
    def unique(block, prefix):
        rows = [i for i, t in enumerate(block) if (t == prefix if prefix.startswith("ends ") else t.startswith(prefix))]
        need(len(rows) == 1, "Expected one " + prefix)
        return rows[0]

    # The equalizer provides a one-finger PMOS geometry at the intended
    # width. Never transplant its terminals, polarity, or instance name.
    def resize(block):
        result = list(block)
        donor = block[unique(block, "MEQXY ")].split()
        keys = {"w", "ad", "as", "pd", "ps", "nrd", "nrs"}
        for dev in ("SX", "SY"):
            index = unique(block, dev + " ")
            src = block[index].split()
            need(len(src) == len(donor) == 44 and src[5] == donor[5],
                 "Unmatched local precharge geometry")
            need("w=500n" in src and "w=240.0n" in donor and
                 all(k in src and k in donor for k in ("l=30n", "nf=1", "multi=1")),
                 "Unexpected local precharge dimensions")
            changed = set()
            for j in range(6, len(src)):
                if src[j] != donor[j]:
                    key = src[j].partition("=")[0]
                    need(key in keys and key not in changed and donor[j].startswith(key+"="),
                         "Unexpected geometry delta")
                    changed.add(key)
                    src[j] = donor[j]
            need(changed == keys, "Incomplete geometry substitution")
            result[index] = " ".join(src)
        return result

    for b in range(7):
        idx = unique(lines, "XCMP%d " % b)
        need(lines[idx].split()[-1] == special.get(b, base), "Comparator mapping changed")
        if b == 5:
            lines[idx] = lines[idx][:-len(base)] + target
    for cell in [special[0], special[1], base]:
        start = unique(lines, "subckt " + cell + " ")
        stop = unique(lines, "ends " + cell) + 1
        need(lines[stop-1] == "ends " + cell and start < stop, "Invalid cell boundary")
        updated = resize(lines[start:stop])
        if cell == base:
            updated[0] = updated[0].replace("subckt " + base + " ", "subckt " + target + " ", 1)
            updated[-1] = "ends " + target
            lines[stop:stop] = updated
        else:
            lines[start:stop] = updated
    return ("\n".join(lines) + "\n").encode("ascii"), deepcopy(wave)


# Fixed passive sensitivity experiment, independent of conversion or account.
# All three pairs sum to 10 aF. b5/b1 acquire this load for the first time.
TRIM_AF = {5: (6, 4), 1: (4, 6), 0: (9, 1)}


def patch_trim(raw, wave):
    """Transform the sealed PRECHARGE input. Do not alter switching or scoring."""
    def need(ok, why):
        if not ok:
            raise ValueError(why)

    need(raw.endswith(b"\n") and b"\r" not in raw, "Expected sealed LF input")
    need(all(k.encode() in raw for k in ZERO_NODES), "Missing ZERO mask")
    lines = raw.decode("ascii").splitlines()
    cells = {5: "SAR_CMP_B5_PRECHARGE", 1: "SAR_CMP_B1_TAILASSIST",
             0: "SAR_CMP_B0_DRAIN_TRIM"}
    def unique(prefix):
        indices = [i for i, t in enumerate(lines) if t.startswith(prefix)]
        need(len(indices) == 1, "Expected one " + prefix)
        return indices[0]

    need(TRIM_AF == {5: (6,4), 1: (4,6), 0: (9,1)}, "Changed fixed trim")
    donor = []
    for node, value in (("P", 8), ("Q", 2)):
        t = lines[unique("CDIAG_FINE_" + node + " ")]
        need(t.split()[1:4] == ["("+node.lower(), "0)", "capacitor"]
             and t.endswith(" c=%de-18" % value), "Unexpected native b0 trim")
        donor.append(t.rsplit(" c=", 1)[0])

    for b, cell in cells.items():
        mapped = [t.split()[0] for t in lines if t.startswith("XCMP") and t.endswith(" "+cell)]
        need(mapped == ["XCMP%d" % b], "Changed comparator instance mapping")
        begin = unique("subckt " + cell + " ")
        end = unique("ends " + cell)
        body = lines[begin+1:end]
        for name in ("SX ", "SY "):
            matched = [t for t in body if t.startswith(name)]
            need(len(matched) == 1 and "w=240.0n" in matched[0].split(), "Expected PRECHARGE geometry")
        trim = [prefix + " c=%de-18" % v for prefix, v in zip(donor, TRIM_AF[b])]
        if b == 0:
            need(body[-2:] == [donor[0]+" c=8e-18", donor[1]+" c=2e-18"], "Missing b0 pair")
            lines[end-2:end] = trim
        else:
            need(not any(t.startswith("CDIAG_FINE_") for t in body), "Unexpected existing pair")
            lines[end:end] = trim
    return ("\n".join(lines) + "\n").encode("ascii"), deepcopy(wave)


def patch_unmask(raw, wave):
    """Hold the existing differential mask low. No topology or probe changes."""
    from hashlib import sha256
    def need(ok, why):
        if not ok:
            raise ValueError(why)

    need(raw.endswith(b"\n") and b"\r" not in raw, "Expected sealed LF input")
    need(wave["vdd_V"] == .9 and len(wave["conversions"]) == 12
         and abs(wave["period_s"] - 1/1.75e9) < 1e-22
         and all(wave["saved_signals"].count(k) == 1 for k in ZERO_NODES),
         "Invalid direct TRIM monitor list or timing")
    lines = raw.splitlines()
    def unique(prefix):
        ids = [idx for idx, line in enumerate(lines) if line.startswith(prefix+b" ")]
        need(len(ids) == 1, "Expected unique mask component")
        return ids[0]

    pins = [
        (b"V_ti_zero", "7e07c85f8ff60222cf6f584c405b3ccbea5fab959326ffb89738bebb5758ac69"),
        (b"BTIZerop", "1aac7e1d9cccec1ad67c8689f7723222e35db9f0a661a50da78e2cedb833f568"),
        (b"BTIZeron", "483d1554b55f1f0844e869ed50d3f389df2ffadbfb947a2bccea19489425a046")]
    i = unique(pins[0][0])
    for j, (key, pin) in enumerate(pins):
        need(unique(key) == i+j and sha256(lines[i+j]).hexdigest() == pin,
             "Unexpected TRIM mask or history path")
    for b, cell in ((5, b"SAR_CMP_B5_PRECHARGE"), (1, b"SAR_CMP_B1_TAILASSIST"),
                    (0, b"SAR_CMP_B0_DRAIN_TRIM")):
        ends = [j for j, t in enumerate(lines) if t == b"ends "+cell]
        need(len(ends) == 1 and lines[unique(b"XCMP%d" % b)].endswith(b" "+cell),
             "Unexpected comparator mapping")
        for n, (label, af) in enumerate(zip((b"P",b"Q"), TRIM_AF[b])):
            t = lines[ends[0]-2+n]
            need(t.startswith(b"CDIAG_FINE_"+label+b" ") and t.endswith(b" c=%de-18" % af),
                 "Missing fixed TRIM pair")
    lines[i] = lines[i].split(b" vsource ",1)[0] + b" vsource type=dc dc=0"
    return b"\n".join(lines) + b"\n", deepcopy(wave)


# The original, unmasked handoff remains observable upstream of the switches.
CLEAR_NODES = ["ti_acq_main", "ti_acq_main_b", "ti_acq_assist", "ti_acq_assist_b",
               "ti_acq_low", "ti_acq_low_b", "ti_eq", "ti_eq_b"]


def clear_spec():
    return dict(clear_nodes=list(CLEAR_NODES), clear_edges_ps=[3, 4, 37, 38],
                isolation_edges_ps=[1, 2, 39, 40], clear_close_ps=[65, 59, 55],
                clear_switch_count=2)


def clear_levels(t, wave):
    """Independent analytic clock expectation, in volts, phase relative to lane 0."""
    if not math.isfinite(t):
        raise ValueError("Invalid clock time")
    u = (t % wave["period_s"]) / PS
    supply = wave["vdd_V"]
    eq = max(0., min(1., u-3., 38.-u))
    values = []
    for closing in (65., 59., 55.):
        level = max(0., min(1., 2.-u), min(1., u-39., closing+.5-u), min(1., u-568.5))
        values.extend((level*supply, (1.-level)*supply))
    values.extend((eq*supply, (1.-eq)*supply))
    return tuple(values)


def clear_points(wave):
    """Preserve the startup track state and any native re-opening before stop."""
    v, period, stop = wave["vdd_V"], wave["period_s"], wave["stop_s"]
    if (v != .9 or abs(period-1/1.75e9) > 1e-22 or not 11*period+565*PS < stop < 12*period
            or len(wave["conversions"]) != 12):
        raise ValueError("Unexpected clock window")
    out = {}
    for j, close in enumerate((65., 59., 55., None)):
        if close is None:
            template = [(3.,0), (4.,1), (37.,1), (38.,0)]
        else:
            template = [(1.,1),(2.,0),(39.,0),(40.,1),(close-.5,1),(close+.5,0),
                        (568.5,0),(569.5,1)]
        pts = [(0., float(close is not None)*v)]
        for cycle in range(12):
            for offset, value in template:
                tm = cycle*period + offset*PS
                if tm < stop:
                    pts.append((tm,value*v))
        pts.append((stop, clear_levels(stop, wave)[2*j]))
        if any(a[0] >= b[0] for a,b in zip(pts,pts[1:])):
            raise ValueError("Clock times must increase")
        out[CLEAR_NODES[2*j]] = pts
        out[CLEAR_NODES[2*j+1]] = [(t,v-x) for t,x in pts]
    return out


def patch_clear(raw, wave):
    """Connect two existing transmission gates across lane-0 plate pairs."""
    def need(ok, why):
        if not ok:
            raise ValueError(why)
    need(raw.endswith(b"\n") and b"\r" not in raw, "Expected sealed LF input")
    lines = raw.decode("ascii").splitlines()
    def one(label):
        ids = [i for i,t in enumerate(lines) if t.startswith(label+" ")]
        need(len(ids)==1, "Expected one " + label)
        return ids[0]

    need(not any(n.encode() in raw for n in CLEAR_NODES+["XTIClear"]),
         "Clock name collision or duplicate patch")
    need(lines[one("V_ti_zero")].endswith(" vsource type=dc dc=0"), "Expected UNMASK")
    need(sum(t.startswith("subckt SAR_TG ") for t in lines)==1, "Missing sampler cell")
    save = one("save")
    need(lines[save].split()[1:] == wave["saved_signals"] and
         set(["mp","mn","lp","ln","inp","inn"]+ZERO_NODES).issubset(wave["saved_signals"]),
         "Incomplete native monitor set")
    need(abs(wave["main_track_close_s"]-65*PS)<1e-21 and
         abs(wave["low_track_close_s"]-55*PS)<1e-21, "Changed native deadlines")
    edited = []
    for side in ("p","n"):
        for branch, original, slot in (("A","track",0),("B","track",0),
                                       ("C","ti_assist",2),("D","ti_assist",2),
                                       ("low","lowtrack",4)):
            low = branch == "low"
            key = ("XLowTrack"+side) if low else ("XTrack"+side+branch)
            j = one(key)
            fields = lines[j].split()
            need(fields == [key, "("+("l" if low else "m")+side, "in"+side,
                            original, original+"b", "vdd)", "SAR_TG"],
                 "Unexpected native plate connection")
            fields[3:5] = CLEAR_NODES[slot:slot+2]
            lines[j] = " ".join(fields)
            edited.append(j)
    need(len(set(edited)) == 10 and max(edited)<save, "Incomplete sampler remap")
    clocks = clear_points(wave)
    added = []
    for node in CLEAR_NODES:
        samples = " ".join("%.16g %.12g" % (t,v) for t,v in clocks[node])
        added.append("V%s (%s 0) vsource type=pwl wave=[%s]" % (node,node,samples))
    for tag, pair in (("Main","m"),("Low","l")):
        added.append("XTIClear%s (%sp %sn ti_eq ti_eq_b vdd) SAR_TG" % (tag,pair,pair))
    updated = deepcopy(wave)
    updated["saved_signals"].extend(CLEAR_NODES)
    lines[save] += " " + " ".join(CLEAR_NODES)
    lines[min(edited):min(edited)] = added
    return ("\n".join(lines)+"\n").encode("ascii"), updated


# Fixed analog diagnostic. Keep the original scoring, external stimulus and LSB.
from decimal import Decimal

SPAN_SCALE = 1.02
REF_CM = 0.45
_RAILS = (("rhi", "V_RHI", "XDconvp", "Z", "O", "0.4818708150445895"),
          ("rlo", "V_RLO", "XDconvn", "O", "Z", "0.4181291849554105"))
_GROUND44 = Decimal("0.45")
_TRIM = tuple(_GROUND44 + (Decimal(item[-1]) - _GROUND44) * Decimal("1.02") for item in _RAILS)
REF_HI, REF_LO = map(float, _TRIM)


def patch_restore(raw, wave):
    """Replace only the two original DC reference levels in CLEAR."""
    def need(ok, why):
        if not ok:
            raise ValueError(why)

    need(raw.endswith(b"\n") and b"\r" not in raw and b"ti_emph" not in raw,
         "Expected unmodified LF CLEAR control without emphasis")
    need(wave["vdd_V"] == .9 and len(wave["conversions"]) == 12 and
         abs(wave["period_s"]-1/1.75e9) < 1e-22 and
         wave["saved_signals"][-11:] == ZERO_NODES+CLEAR_NODES and
         {"rhi","rlo"} <= set(wave["saved_signals"]) and
         wave["nominal_reference_span_V"] == 0.06374163008917902,
         "Wrong nominal scoring, reference probes or acquisition timebase")
    need(sum(_TRIM) == 2*_GROUND44 and SPAN_SCALE == 1.02 and REF_CM == .45,
         "Incorrect reference scaling or common mode")
    lines = raw.decode("ascii").splitlines()
    def exact(label):
        rows = [line for line in lines if line.startswith(label+" ")]
        need(len(rows) == 1, "Inconsistent CLEAR instance count")
        return rows[0]
    need(exact("V_ti_zero").endswith(" vsource type=dc dc=0"), "Expected unmasked handoff")
    need(exact("save").split()[1:]==wave["saved_signals"], "Incorrect monitor order")
    for tag, bank in (("Main","m"), ("Low","l")):
        key="XTIClear"+tag
        need(exact(key)==key+" ("+bank+"p "+bank+"n ti_eq ti_eq_b vdd) SAR_TG",
             "Unexpected clearing switch")
    for node, data in clear_points(wave).items():
        samples = " ".join("%.16g %.12g" % (t,v) for t,v in data)
        need(exact("V"+node)=="V%s (%s 0) vsource type=pwl wave=[%s]" % (node,node,samples),
             "Changed clearing clock")
    for side in ("p","n"):
        for path, control in (("A","main"),("B","main"),("C","assist"),("D","assist"),("low","low")):
            key="XLowTrack"+side if path=="low" else "XTrack"+side+path
            en="ti_acq_"+control
            plate=("l" if path=="low" else "m")+side
            need(exact(key).split()==[key,"("+plate,"in"+side,en,en+"_b","vdd)","SAR_TG"],
                 "Unexpected acquisition gating")
    for (rail, name, dummy, pos, neg, dc), value in zip(_RAILS, _TRIM):
        actual = [line.split()[0] for line in lines
                  if re.match(rf"^\S+\s+\([^)]*\b{rail}\b[^)]*\)", line)]
        expected = {name, dummy}
        expected.update(f"XRef{b}p{pos}" for b in range(7))
        expected.update(f"XRef{b}n{neg}" for b in range(7))
        need(len(actual)==16 and set(actual)==expected, "Unexpected reference fanout")
        indices = [i for i,line in enumerate(lines) if line.startswith(name+" ")]
        need(len(indices)==1, "Missing or duplicate reference source")
        i = indices[0]
        need(lines[i].split() == [name, "("+rail, "0)", "vsource", "dc="+dc],
             "Unexpected nominal reference")
        lines[i] = lines[i].replace("dc="+dc, "dc="+str(value))
    return ("\n".join(lines)+"\n").encode("ascii"), deepcopy(wave)


# Fixed sensitivity point. Nothing in this transformation depends on the target code.
MIDPOINT_AF = (8.5, 1.5)


def patch_midpoint(raw, wave):
    """Change only the split of the two b0 drain loads on a sealed RESTORE input."""
    def need(ok, message):
        if not ok:
            raise ValueError(message)
    need(raw.endswith(b"\n") and b"\r" not in raw, "Expected sealed RESTORE input")
    lines = raw.decode("ascii").splitlines()

    def unique(prefix):
        found = [i for i,t in enumerate(lines) if t.startswith(prefix)]
        need(len(found)==1, "Missing or duplicated " + prefix)
        return found[0]

    # Independently confirm the original reference generator, CLEAR clocks,
    # plate connections and unmodified sampling grid before touching b0.
    undo = lines.copy()
    for (_, name, _, _, _, dc), value in zip(_RAILS, _TRIM, strict=True):
        i = unique(name+" ")
        need(undo[i].endswith("dc="+str(value)), "Unexpected RESTORE reference")
        undo[i] = undo[i].replace("dc="+str(value), "dc="+dc)
    restored, checked_wave = patch_restore(("\n".join(undo)+"\n").encode("ascii"), wave)
    need(raw==restored and checked_wave==wave, "RESTORE reference mismatch")
    need(MIDPOINT_AF==(8.5,1.5) and sum(MIDPOINT_AF)==10, "Unexpected b0 load")
    need(sum(t.startswith("CDIAG_FINE_") for t in lines)==6, "Unexpected trim element count")
    changes = []
    for bit, cell, values in ((5,"SAR_CMP_B5_PRECHARGE",(6,4)),
                              (1,"SAR_CMP_B1_TAILASSIST",(4,6)),
                              (0,"SAR_CMP_B0_DRAIN_TRIM",(9,1))):
        mapped = [t.split()[0] for t in lines if t.startswith("XCMP") and t.endswith(" "+cell)]
        need(mapped==["XCMP%d"%bit], "Unexpected comparator mapping")
        start = unique("subckt "+cell+" ")
        end = unique("ends "+cell)
        body = lines[start+1:end]
        for reset in ("SX ", "SY "):
            devices = [t for t in body if t.startswith(reset)]
            need(len(devices)==1 and "w=240.0n" in devices[0].split(), "Unexpected precharge geometry")
        for k, side in enumerate(("P","Q")):
            i = end-2+k
            fields = lines[i].split()
            need(i > start and fields==["CDIAG_FINE_"+side,"("+side.lower(),"0)","capacitor",
                                        "c=%de-18"%values[k]], "Changed RESTORE trim")
            if bit==0:
                lines[i] = lines[i].rsplit(" c=",1)[0] + " c=%.1fe-18"%MIDPOINT_AF[k]
                changes.append(i)
    need(len(set(changes))==2, "Expected only one b0 pair")
    return ("\n".join(lines)+"\n").encode("ascii"), checked_wave
