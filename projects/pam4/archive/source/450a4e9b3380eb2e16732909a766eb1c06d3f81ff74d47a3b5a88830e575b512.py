"""Bank-zero capacitive load and neutralization controls for measured RETX2."""
import re
from hashlib import sha256

RETX2_PINS = ('a3f0af8ddc4920b639eedfc56c0f9ee6aa008dc6d083509d228c2976d2bca71c', '5c4f089fc14bf06157c9ba67f5946ab840e8ff5a492764a3d310b94f2bdea3d9', '098407c10619c389972efed2f8c2b715a8a3fee4f7a228c54f4f8f37757e740d', '819ec16698b217c856437d3f0d40edefe93fff92ecd2ea2b7d63b19994ebdca0', 'be886120aad1881348ab3ebe4b94183c131219c0b3634e12be4f77c63ae593d0', 'de96a587ca681ded1753a15974c8c20187f67268e6cf55d5de7ea5f68b568483')
OUTPUT_PINS = {'DIAGX2': ('8cda489d8c737decb3524610c425e05fa25d8f41455de13da5e0cc3648f8e6fd', '98fe43bdd69b9c32d6ecc82a7a21042a74c8628e91bb7e980ac175844ee5d061', '9072a4bd2a5197769ca943c0ca25cd22f4997e5ea991de5cd54c48fd6bdc8615', '61101d57902759aa38cca83394b883a104e7fcd7d86f2e845263e83bb29c5899', '13a4e52c2bedf84d78b7ff49d9fc140af7901fed192d6d571f8e9ecbf7a6e9e3', '1ed11d7102f10ebeb3caa0883cfb5316b909e93dea1b4b200f7de191965b28ea'), 'NEUTX2': ('16636108172638f3a7af13468ce057f4a42287f2ac94a7f8ee79b89d988ed4b4', '8716b740371f740fe3301d4c986516f3d2262d07e0d2397a37736e9e9fe6b7a6', '10f4ecc1068751ff121f3154d87a3735ac18ddbfd74f28ecd8bf9bc0ae702385', '3e701472a9ad5148ead938b528a2efd447100de00dbfb9fbfc7e2ffe1f3dd4f5', '0906df9fc40555546731ccb67329b73d9602bf7f57e2c784ad9d95fee5e8692d', '2a1ae6bb41e833e8c65bb7b1b5aaf42f9c8912848c58a7cf74f049bff2533922')}
MODES = ("DIAGX2", "NEUTX2")
CAP_AF = 1200


def _need(ok):
    if not ok:
        raise ValueError("Invalid RETX2 intervention, cell inventory or polarity")


def _index(raw, mode, pins):
    _need(type(raw) is bytes and type(mode) is str and mode in MODES)
    h = sha256(raw).hexdigest()
    _need(h in pins)
    return pins.index(h)


def _endpoints(raw):
    # Confirm the series branch between each hold and its CML gates.
    # Follow all four MOS drain ports and the supply load on each side.
    groups = {}
    for line in raw.splitlines():
        if not line.startswith((b"MTIin0", b"RTIload0", b"BTIfreeze", b"CTI10")):
            continue
        match = re.fullmatch(rb'(\S+) \(([^()]+)\) .+', line)
        _need(match is not None)
        tag, nodes = match.groups()
        _need(tag not in groups)
        groups[tag] = tuple(nodes.split())
    holds, drains = {}, {}
    for side, opposite in ((b"p", b"n"), (b"n", b"p")):
        hold = b"ti_h1"+side+b"0"
        gate = b"ti_freeze_g"+side
        _need(groups.pop(b"CTI10"+side, None) == (hold, b"0"))
        _need(groups.pop(b"BTIfreeze"+side, None) == (gate, hold))
        load = groups.pop(b"RTIload0"+side, None)
        _need(load == (b"vdd", b"ti_xfer_"+opposite+b"0"))
        for j in (b"0", b"1", b"2", b"3"):
            dev = groups.pop(b"MTIin0"+side+b"_"+j, None)
            _need(dev == (load[1], gate, b"ti_emit"+side+b"0_"+j, b"0"))
        holds[side] = hold
        drains[side] = load[1]
    _need(not groups and len(set(holds.values()) | set(drains.values())) == 4)
    return holds, drains


def _network(raw, mode):
    _need(mode in MODES)
    h, d = _endpoints(raw)
    parts = []
    def add(label, a, b):
        parts.append(b"CTIbridge0"+label+b" ("+a+b" "+b+b") capacitor c=1.2e-15\n")
    for side, other in ((b"p", b"n"), (b"n", b"p")):
        if mode == "DIAGX2":
            add(b"H"+side, h[side], b"0")
            add(b"D"+side, d[side], b"0")
        else:
            add(b"X"+side, h[side], d[other])
    return b"".join(parts)


def _edit(raw, mode, reverse):
    anchor = b"\nRTIload0p "
    _need(raw.count(anchor) == 1)
    pos = raw.index(anchor) + 1
    block = _network(raw, mode)
    if reverse:
        _need(pos >= len(block) and raw[pos-len(block):pos] == block)
        raw = raw[:pos-len(block)] + raw[pos:]
        _need(b"ctibridge" not in raw.lower())
        return raw
    _need(b"ctibridge" not in raw.lower())
    return raw[:pos] + block + raw[pos:]


def apply(raw: bytes, mode: str) -> bytes:
    i = _index(raw, mode, RETX2_PINS)
    changed = _edit(raw, mode, False)
    _need(_index(changed, mode, OUTPUT_PINS[mode]) == i)
    _need(_edit(changed, mode, True) == raw)
    return changed


def restore(raw: bytes, mode: str) -> bytes:
    _need(type(mode) is str and mode in MODES)
    i = _index(raw, mode, OUTPUT_PINS[mode])
    original = _edit(raw, mode, True)
    _need(_index(original, mode, RETX2_PINS) == i)
    return original
