"""Two isolated changes to the six measured COARSE inputs from job 856102."""
from bisect import bisect_right
from hashlib import sha256
from math import isfinite

import ff_input as ff


COARSE_PINS = (
    "246d7195e7734047014412ed443543daf3ef5f92ea69eb8c6f4eda3c55b5bf84",
    "2dbfecbe3577081f2a960949a1f67120025725ac2c3d9520a74c9e5c65456319",
    "70ba8b3cd64af9b9f1ff0f721e3e605f910c06f33d31f4adc4cbc086dd94d274",
    "9fd9834bbe37ebddb55414727d3c3a36383b44a2a32ba629762998355f62f927",
    "6a9da15248c8c3f6a87fd54b11931d0cd4214ec018af697a89b5d5808c13a96b",
    "a5f681fcd061afdca427e6829a65742d0d246c4872673c4773e2cbb0ea5f72e4",
)
OUTPUT_PINS = {
    "RETURN": (
        "873153b92d4a5bb89ff7a8a06ee77cab5839a15eadd910dbd918aec8ea064b2f",
        "dff62d3e46dcb8a86828d9f837b1c54dc4aa5c33aa890c72ee6a80250e96baa6",
        "9f568a366e07f3615f99c73e3fa1ef9759c5ada270f60416f88a0bffe6aa3a82",
        "26bc16322b1a256e0b21aa400fccaa2766e0c3f9dbed7cd29162b86f01b459b2",
        "2aec749b170fafe8e13e396550731a31fb9484039b0fec8d0cd897207867c14c",
        "5009205393d1839364a349b3d921bb230b7316b139e9bc152b0331a5f6a003ff",
    ),
    "LIMIT": (
        "86ee10f88eeaadaf197530c4529d13f9219a5afb2f2102eb04ce3198ee514b2f",
        "b384f3e60ab332ea4d28f455a9cae970584b892fd413821baca9cdb278d90a64",
        "002ab3f0da0933a057296cfa368064ee0341689230221888026c4181917cfb3b",
        "0286cc8b24aeeb0dab8c6b26fe6af307022a1b865422d6684dcb9f0c27733452",
        "cc0805dd50e89fce312bf0c640126efe1ca9571ea493d9774c16aeece1dec34a",
        "8a96a09ef2c48fa0b1b92501badcecfc20c08d9c2fc461212100b44e2cf2a492",
    ),
}
LIMIT_V = 0.050


def _check(ok):
    if not ok:
        raise ValueError("Invalid COARSE boundary, pin or diagnostic mode")


def _return_path(raw, reverse):
    # The two series drivers are exactly the original BARE paths, with both
    # control waveforms still zero. Gate voltage follows hold in either mode.
    lines = raw.splitlines(keepends=True)
    for name, count in ((b"VTIfreezeBlend", 49), (b"VTIfreezeCommand", 24)):
        v = ff.read_wave(lines, name)[3]
        _check(len(v) == count and all(a == 0.0 for a in v))
    for side, gain in (("p", "0.5"), ("n", "-0.5")):
        gate, hold = "ti_freeze_g" + side, "ti_h1" + side + "0"
        name = "BTIfreeze" + side
        before = f"{name} ({gate} 0) bsource v=v({hold})\n".encode("ascii")
        expr = gain + "*v(ti_freeze_blend)*(v(ti_freeze_command)-v(ti_h1p0,ti_h1n0))"
        after = f"{name} ({gate} {hold}) bsource v={expr}\n".encode("ascii")
        if reverse:
            before, after = after, before
        i, = [k for k, line in enumerate(lines) if line.startswith(name.encode("ascii")+b" ")]
        _check(lines[i] == before)
        lines[i] = after
    return b"".join(lines)


def _at(t, x, a):
    j = bisect_right(t, a)
    if j == len(t):
        return x[-1]
    _check(j > 0)
    return x[j-1] + (x[j]-x[j-1])*((a-t[j-1])/(t[j]-t[j-1]))


def _limit(t, x, grid, delta):
    # FIR4 merges floating-point copies of a knot. Use the exact independent
    # source timestamp when that knot is shared, avoiding double breakpoints.
    _check(len(grid) == len(delta) and len(t) == len(x) and grid[0] == t[0] == 0.)
    axis = list(grid)
    for a in t:
        i = bisect_right(grid, a-1.e-22)
        _check(i < len(grid) and abs(grid[i]-a) < 1.e-22)
        axis[i] = a
    _check(all(b-a > 1.e-15 for a, b in zip(axis, axis[1:])))
    d = [v if a == b else _at(grid, delta, a)
         for a, b, v in zip(axis, grid, delta, strict=True)]
    y = [_at(t, x, a)+v for a, v in zip(axis, d, strict=True)]
    knots, correction = [], []
    for i, (a, v) in enumerate(zip(axis, y, strict=True)):
        if i:
            u, start = y[i-1], axis[i-1]
            # A segment can cross both limits, in either order.
            rails = (-LIMIT_V, LIMIT_V) if u < v else (LIMIT_V, -LIMIT_V)
            for level in rails:
                if min(u,v) < level < max(u,v):
                    crossing = start + (a-start)*((level-u)/(v-u))
                    knots.append(crossing)
                    correction.append(level-_at(t, x, crossing))
        knots.append(a)
        correction.append(d[i] if abs(v) <= LIMIT_V else
                          max(-LIMIT_V, min(v, LIMIT_V))-_at(t, x, a))
    _check(all(b-a > 1.e-15 for a, b in zip(knots, knots[1:])))
    _check(all(isfinite(v) and abs(_at(t,x,a)+v) <= LIMIT_V + 1.e-15
               for a,v in zip(knots, correction, strict=True)))
    return knots, correction


def _limit_path(raw):
    lines = raw.splitlines(keepends=True)
    _, _, t, p = ff.read_wave(lines, b"V_srcp")
    _, _, tn, n = ff.read_wave(lines, b"V_srcn")
    _, _, grid, pos = ff.read_wave(lines, b"VTIffp")
    _, _, gn, neg = ff.read_wave(lines, b"VTIffn")
    _check(t == tn and grid == gn and all(a == -b for a,b in zip(pos, neg)))
    x = [a-b for a,b in zip(p,n)]
    delta = [a-b for a,b in zip(pos,neg)]
    _check((grid,delta) == ff.correction(t, x, ff.TAPS["FIR4"]))
    clipped, d = _limit(t, x, grid, delta)
    _check(len(clipped) > len(grid))
    for side, scale in ((b"p", .5), (b"n", -.5)):
        i, j, _, _ = ff.read_wave(lines, b"VTIff"+side)
        _check(b"".join(lines[i:j]) == ff.series(side, grid, delta, scale))
        lines[i:j] = [ff.series(side, clipped, d, scale)]
    return b"".join(lines)


def _transform(raw, mode, reverse):
    _check(type(mode) is str and mode in OUTPUT_PINS and type(raw) is bytes)
    source, target = COARSE_PINS, OUTPUT_PINS[mode]
    if reverse:
        source, target = target, source
    h = sha256(raw).hexdigest()
    _check(h in source)
    if mode == "RETURN":
        data = _return_path(raw, reverse)
    elif reverse:
        data = ff.apply_fir(ff.restore(raw), ff.TAPS["FIR4"])
    else:
        data = _limit_path(raw)
    _check(sha256(data).hexdigest() == target[source.index(h)])
    return data


def apply(raw: bytes, mode: str) -> bytes:
    return _transform(raw, mode, False)


def restore(raw: bytes, mode: str) -> bytes:
    return _transform(raw, mode, True)
