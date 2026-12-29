"""Bank-zero capacitive load and neutralization controls for measured RETX2."""
import re
from hashlib import sha256

RETX2_PINS = ('a3f0af8ddc4920b639eedfc56c0f9ee6aa008dc6d083509d228c2976d2bca71c', '5c4f089fc14bf06157c9ba67f5946ab840e8ff5a492764a3d310b94f2bdea3d9', '098407c10619c389972efed2f8c2b715a8a3fee4f7a228c54f4f8f37757e740d', '819ec16698b217c856437d3f0d40edefe93fff92ecd2ea2b7d63b19994ebdca0', 'be886120aad1881348ab3ebe4b94183c131219c0b3634e12be4f77c63ae593d0', 'de96a587ca681ded1753a15974c8c20187f67268e6cf55d5de7ea5f68b568483')
OUTPUT_PINS = {'GROUND44': ('71d0318d04d2675f63e0997990e9fb79389aca390c544a07f41114846bfc60b0', '18e8944632dbfe0e87e2b6dc173fecb817886c0b6b18804812b4f7150e539cd8', '11c1475dfc6e49332a655c588608d89ee9f8ddbe621d2192c843a109c0de300c', '0d79ce9cdc7a90c83222bf2691052794798a9bbaa8f01552a5fdab52443c9f35', '815c21a697cdcab820ab88b874ef9f6ebcf21f6c8c9671745263421fa3a900a9', '764d41e30c71fc9f3a16959376116a9fcfb8c7e2eb43c6c73d20a08265b472e3'), 'CROSS44': ('319777c5ecf6b872fe99c113e4fa3c091b2336d889d3469b3663fc40250e72e2', '227e6d9c1ef09cdfc5a8f8b0c9e88d60fbe0486dc442d00587b0ba112fc53f17', '273d6f64e363e82244c9f0218e5cddeaf86185cad29bcded545942b0aa73660b', 'be5b8d8e12e5475a9f4ff6ba3c89f9af92e7b470a7e9c537750be2e5ddb3e16b', 'bc54ba975452be58749be26ffca192fffc3384b1cebabe29b7a8efbfc0b5e993', '8b0a81be64e19690dd6e27d7f4356838cd833496ee1f5bfe5f87e44bdd01d7d3')}
MODES = ("GROUND44", "CROSS44")
CAP_AF = 4400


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
        parts.append(b"CTIbridge0"+label+b" ("+a+b" "+b+b") capacitor c=4.4e-15\n")
    for side, other in ((b"p", b"n"), (b"n", b"p")):
        if mode == "GROUND44":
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
