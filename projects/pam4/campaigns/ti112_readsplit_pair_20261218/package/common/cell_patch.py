"""Two unit cells in bank zero, referenced to the measured single-cell branches."""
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
SINGLE_PINS = {
    "CAPX2": (
        "34c9ee6a9690b665ef4544c6839f420b43876df88400c0c14be90c69e2063a13",
        "c19d77010f0f35d4a11fe313d0f319028d1f8490319f1d93231fb76e0e6ef623",
        "78255eb3c606b3b6872d105627176321d5602afe3462b2363e365a0f4e094ed5",
        "b54bf73288965062370c7e6b1534d586bf8e5557f2f8bec96245039ff34edd1a",
        "17fd9baa6c9efd229e7221a855572000401fbfdb477570c3d85ed177c0a01ece",
        "9b3edec13a86013751dcf1d1ef3c2d872fb8ddd1173879f6e9880cef0621db2f",
    ),
    "RETX2": (
        "873153b92d4a5bb89ff7a8a06ee77cab5839a15eadd910dbd918aec8ea064b2f",
        "dff62d3e46dcb8a86828d9f837b1c54dc4aa5c33aa890c72ee6a80250e96baa6",
        "9f568a366e07f3615f99c73e3fa1ef9759c5ada270f60416f88a0bffe6aa3a82",
        "26bc16322b1a256e0b21aa400fccaa2766e0c3f9dbed7cd29162b86f01b459b2",
        "2aec749b170fafe8e13e396550731a31fb9484039b0fec8d0cd897207867c14c",
        "5009205393d1839364a349b3d921bb230b7316b139e9bc152b0331a5f6a003ff",
    ),
}
OUTPUT_PINS = {
    "CAPX2": (
        "0626a83f3539bce451fc21ca49e4a68777fa41d1dc22a0aedd596a4d8857d636",
        "212f5dd11e80221e08f9be656131c6a6806cdeb58546779c1caf1aedf79268ac",
        "f304a9659178283cb6bfd5efa312abd27dfd1f2ff30a1d95b136e696c56545fc",
        "3d4cd285dee812ac03be7967fb6c88981166d9b9015920d2095fa1fa71e058c4",
        "df18bbc1dd1b8e7480d17617fca01b965982e30dd2ddf82c4503db12c9e2af5b",
        "4bad06043fa2d52192a6aabd8162c1ced3a2eeaca523da2103746c819b7871a8",
    ),
    "RETX2": (
        "a3f0af8ddc4920b639eedfc56c0f9ee6aa008dc6d083509d228c2976d2bca71c",
        "5c4f089fc14bf06157c9ba67f5946ab840e8ff5a492764a3d310b94f2bdea3d9",
        "098407c10619c389972efed2f8c2b715a8a3fee4f7a228c54f4f8f37757e740d",
        "819ec16698b217c856437d3f0d40edefe93fff92ecd2ea2b7d63b19994ebdca0",
        "be886120aad1881348ab3ebe4b94183c131219c0b3634e12be4f77c63ae593d0",
        "de96a587ca681ded1753a15974c8c20187f67268e6cf55d5de7ea5f68b568483",
    ),
}
ADDED_FF = 7.7
PREFIX = b"MTIcell2"
DEVICES = tuple(d for side in (b"p", b"n")
                for d in (b"MTI1P0"+side, b"MTIreplicaP0"+side+b"_1", b"MTIhdN0"+side))


def _check(ok):
    if not ok:
        raise ValueError("Invalid cell geometry, mode or input digest")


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


def _units(data, reverse):
    # Copy only the instance identifiers. Keep terminals, geometry and
    # parasitic parameters byte-for-byte identical in each parallel cell.
    lines = data.splitlines(keepends=True)
    _check(sum(row.lower().startswith(PREFIX.lower()) for row in lines) == 6*int(reverse))
    for name in DEVICES:
        i, = [j for j,row in enumerate(lines) if row.startswith(name+b" ")]
        extra = PREFIX + lines[i][3:]
        if reverse:
            _check(i+1 < len(lines) and lines[i+1] == extra)
            del lines[i+1]
        else:
            lines.insert(i+1, extra)
    return b"".join(lines)


def _index(raw, mode, pins):
    _check(type(raw) is bytes and type(mode) is str and mode in OUTPUT_PINS)
    h = sha256(raw).hexdigest()
    _check(h in pins)
    return pins.index(h)


def _path(raw, mode, reverse):
    return (_capload if mode == "CAPX2" else _return_path)(raw, reverse)


def single(raw: bytes, mode: str) -> bytes:
    """Recover the corresponding measured single-cell input from COARSE or x2."""
    _check(type(raw) is bytes and type(mode) is str and mode in OUTPUT_PINS)
    if sha256(raw).hexdigest() in COARSE_PINS:
        i = _index(raw, mode, COARSE_PINS)
        result = _path(raw, mode, False)
    else:
        i = _index(raw, mode, OUTPUT_PINS[mode])
        result = _units(raw, True)
    _check(sha256(result).hexdigest() == SINGLE_PINS[mode][i])
    return result


def apply(raw: bytes, mode: str) -> bytes:
    i = _index(raw, mode, COARSE_PINS)
    result = _units(single(raw, mode), False)
    _check(sha256(result).hexdigest() == OUTPUT_PINS[mode][i])
    return result


def restore(raw: bytes, mode: str) -> bytes:
    _check(type(mode) is str and mode in OUTPUT_PINS)
    i = _index(raw, mode, OUTPUT_PINS[mode])
    result = _path(single(raw, mode), mode, True)
    _check(sha256(result).hexdigest() == COARSE_PINS[i])
    return result
