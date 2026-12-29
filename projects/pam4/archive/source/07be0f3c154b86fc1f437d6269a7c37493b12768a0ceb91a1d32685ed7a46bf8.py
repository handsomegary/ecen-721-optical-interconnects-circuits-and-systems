"""One isolated capacitive load or one fixed redistribution of differential gain."""
from hashlib import sha256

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
    "CAPLOAD": (
        "34c9ee6a9690b665ef4544c6839f420b43876df88400c0c14be90c69e2063a13",
        "c19d77010f0f35d4a11fe313d0f319028d1f8490319f1d93231fb76e0e6ef623",
        "78255eb3c606b3b6872d105627176321d5602afe3462b2363e365a0f4e094ed5",
        "b54bf73288965062370c7e6b1534d586bf8e5557f2f8bec96245039ff34edd1a",
        "17fd9baa6c9efd229e7221a855572000401fbfdb477570c3d85ed177c0a01ece",
        "9b3edec13a86013751dcf1d1ef3c2d872fb8ddd1173879f6e9880cef0621db2f",
    ),
    "REGALLOC": (
        "9123ec05a66d1fdec48669c45cdd262d57355f2d329afe3e0af1f82f4d90ae05",
        "487b420d4c77bae48beeb58d1b1a7075e4b621b00727766d6d97d6f884ee507c",
        "f225e7ab72e599ce35487ada267ebbf43aeca6e9550e4194265207056220d7f5",
        "6ce32ab3e5dd5c3f0a3d748935e2259ca5b2d9c9465888e777672d6a9c0bc8b1",
        "4115233c2b804d917dbdab8941be638ac7db55b9fea25abf53bf39df7825cd1c",
        "a7781ad4185e6d04c03be61f2004be5aeb5f3b7a3efc039af0d3966e8ca5e378",
    ),
}
K = 6/7
COARSE_GAIN = 0.7893458881845794
REGALLOC_GAIN = COARSE_GAIN / K
ADDED_FF = 7.7


def _check(ok):
    if not ok:
        raise ValueError("Invalid COARSE baseline, gain, load or diagnostic mode")


def _capload(raw, reverse):
    lines = raw.splitlines(keepends=True)
    for side in ("p", "n"):
        name = "CTICapLoad0" + side
        nodes = "(ti_h1" + side + "0 0)"
        anchor = ("CTI10" + side + " " + nodes + " capacitor ").encode("ascii")
        add = f"{name} {nodes} capacitor c={ADDED_FF}e-15\n".encode("ascii")
        i, = [k for k,row in enumerate(lines) if row.startswith(anchor)]
        _check(raw.count(name.encode("ascii")) == int(reverse))
        if reverse:
            _check(lines[i+1] == add)
            del lines[i+1]
        else:
            lines.insert(i+1, add)
    return b"".join(lines)


def _regalloc(raw, reverse):
    taps = tuple(t*K for t in ff.TAPS["FIR4"])
    _check(ff.TAPS["REGALLOC"] == taps and .050*sum(map(abs,taps)) < .050)
    source, target = (ff.TAPS["FIR4"], COARSE_GAIN), (taps, REGALLOC_GAIN)
    if reverse:
        source, target = target, source
    native = ff.restore(raw)
    _check(ff.apply_fir(native, source[0]) == raw)
    lines = ff.apply_fir(native, target[0]).splitlines(keepends=True)
    # The unity transfer in each leg adds a*(opposite-own) from its
    # series correction. Differential gain is 1-2a and common mode is unity.
    def tail(gain):
        a = (1.-gain)/2.
        _check(1.-2.*a == gain)
        return f" gain={a!r}\n".encode("ascii")
    old, new = tail(source[1]), tail(target[1])
    for side, other in (("p","n"),("n","p")):
        branch = f"ETIScale{side.upper()} (ti_scale_adj_{side} 0 ti_xfer_{other}0 ti_xfer_{side}0) "
        i, = [k for k,row in enumerate(lines) if row.startswith(branch.encode("ascii"))]
        _check(lines[i].endswith(old))
        lines[i] = lines[i][:-len(old)] + new
    return b"".join(lines)


def _transform(raw, mode, reverse):
    _check(type(raw) is bytes and type(mode) is str and mode in OUTPUT_PINS)
    source, target = COARSE_PINS, OUTPUT_PINS[mode]
    if reverse:
        source, target = target, source
    h = sha256(raw).hexdigest()
    _check(h in source)
    data = (_capload if mode == "CAPLOAD" else _regalloc)(raw, reverse)
    _check(sha256(data).hexdigest() == target[source.index(h)])
    return data


def apply(raw: bytes, mode: str) -> bytes:
    return _transform(raw, mode, False)


def restore(raw: bytes, mode: str) -> bytes:
    return _transform(raw, mode, True)
