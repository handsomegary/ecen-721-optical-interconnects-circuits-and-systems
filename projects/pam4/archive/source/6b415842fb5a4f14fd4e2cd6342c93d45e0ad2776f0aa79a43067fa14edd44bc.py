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
