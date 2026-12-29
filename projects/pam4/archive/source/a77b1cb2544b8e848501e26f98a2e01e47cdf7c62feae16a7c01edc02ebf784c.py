"""One b3-only delayed assist on the locally verified native comparator."""
import re
from copy import deepcopy


def patch_b3(raw, wave):
    """Keep the full native b3 comparator and duplicate only its tail in a local clone."""
    def require(condition, reason):
        if not condition:
            raise ValueError(reason)

    require(raw.endswith(b"\n") and b"\r" not in raw, "Expected LF input")
    lines = raw.decode("ascii").splitlines()
    cell = "SAR_CMP_B3_TAILASSIST"
    extra = ["clk3_boost", "XCMP3.tail"]
    require(all(word.encode() not in raw for word in (cell, *extra)), "Repeated b3 assist")
    header = "subckt SAR_CMP (inp inn avdd bvdd clk bx by)"
    end = "ends SAR_CMP"
    instance = "XCMP3 (sensep sensen vdd vdd clk3 q3p q3n) SAR_CMP"
    require(lines.count(header) == lines.count(end) == lines.count(instance) == 1 and
            sum(x.startswith("XCMP3 ") for x in lines) == 1, "Unexpected b3 topology")
    body = lines[lines.index(header)+1:lines.index(end)]
    tails = [x for x in body if x.startswith("M7 ")]
    require(len(tails) == 1 and not any(x.startswith("M7_ASSIST ") for x in body), "Ambiguous tail")
    match = re.fullmatch(r"M7\s+\(([^)]*)\)(.+)", tails[0])
    require(match and match[1].split() == ["tail", "clk", "0", "0"], "Wrong tail or ports")
    body.insert(body.index(tails[0])+1, "M7_ASSIST (tail clk_boost 0 0)" + match[2])
    clone = [header.replace("SAR_CMP", cell).replace("clk bx", "clk clk_boost bx"), *body, "ends "+cell]
    saves = [s for s in lines if s.startswith("save ")]
    require(len(saves) == 1 and saves[0].split()[1:] == wave["saved_signals"], "Wrong saved probe set")
    clocks = [s for s in lines if s.startswith("V_clk3 ")]
    require(len(clocks) == 1 and clocks[0].startswith("V_clk3 (clk3 0) ") and
            "delay=3.24e-10 rise=1e-12 fall=1e-12 width=2.425e-10 " in clocks[0], "Unexpected b3 pulse")
    boost = clocks[0].replace("clk3","clk3_boost").replace("delay=3.24e-10","delay=3.34e-10").replace(
        "width=2.425e-10","width=2.325e-10")
    trial = deepcopy(wave)
    trial["saved_signals"].extend(extra)
    lines[lines.index(saves[0])] += " " + " ".join(extra)
    lines[lines.index(instance)] = instance.replace("clk3 q3p", "clk3 clk3_boost q3p").replace("SAR_CMP", cell)
    lines.insert(lines.index(clocks[0])+1,boost)
    last = lines.index(end)+1
    lines[last:last] = clone
    return ("\n".join(lines)+"\n").encode("ascii"), trial
