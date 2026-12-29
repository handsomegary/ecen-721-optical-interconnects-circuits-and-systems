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
    if t < 0:
        return 0.0
    x = (t % period) / PS
    return max(0.0, min(1.0, x-1.0, 39.0-x))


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
