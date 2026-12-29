"""Isolate b2 drain trim on the six sealed FIR4 inputs, with optional b0 redistribution."""
from hashlib import sha256


# Cross-checked against the FIR4 authorization and collected 855954 fingerprints.
FIR4_PINS = (
    "8bc0b7b1e5e06d70ed2cc3516babf5e9de3274567b66bf1bf75cbca73ba65856",
    "e0ee9513943091e00cdb818ddea8f535f7c6672c947357cf118b58768a50dc5c",
    "36e2287f7c552b1e874fb9ecbbb8c24009853398fae81566f60b7dd289c41129",
    "aea5ebc0ec3218a3822cbab60eeaadd32d5be204ee3c0f7eebfdcc6c1eed30f0",
    "02b5021b2f862e994b1f969a93d7c5a6d3f67d16157898a50504088bb05e29f8",
    "8c6b2e44fa9fd2c9bdc9bf27b7de15b7025b9b628fcfc8eff1e5bd53979a4e5c",
)
_COMMON = b"SAR_CMP"
_B2 = b"SAR_CMP_B2_DRAIN_TRIM"
_B5 = b"SAR_CMP_B5_PRECHARGE"
_B0 = b"SAR_CMP_B0_DRAIN_TRIM"
_BASE = (b"7.5", b"2.5")
_SHIFT = (b"8", b"2")


def _need(ok, message):
    if not ok:
        raise ValueError(message)


def _lines(raw, mode):
    _need(type(mode) is str and mode in ("BIT2", "BIT20"), "Unknown local trim arm")
    _need(type(raw) is bytes and raw.endswith(b"\n") and b"\r" not in raw and raw.isascii(),
          "Expected ASCII bytes with LF termination")
    return raw[:-1].split(b"\n")


def _one(lines, prefix):
    ids = [i for i, line in enumerate(lines) if line.startswith(prefix)]
    _need(len(ids) == 1, "Missing or duplicate comparator role")
    return ids[0]


def _block(lines, name):
    first = _one(lines, b"subckt " + name + b" ")
    last = lines.index(b"ends " + name)
    _need(first < last and lines.count(lines[last]) == 1, "Malformed comparator block")
    return first, last


def _pair(lines, name, old, new):
    start, end = _block(lines, name)
    rows = lines[end-2:end]
    _need(end-start > 2 and len(rows) == 2, "Missing paired trim")
    for i, side in enumerate((b"P", b"Q")):
        body, _, value = rows[i].rpartition(b" c=")
        _need(body.startswith(b"CDIAG_FINE_" + side + b" ") and value == old[i] + b"e-18",
              "Wrong drain pair or polarity")
        lines[end-2+i] = body + b" c=" + new[i] + b"e-18"
    return rows


def _rebind(lines, old, new):
    i = _one(lines, b"XCMP2 ")
    _need(lines[i].endswith(b" " + old), "Unexpected b2 mapping")
    lines[i] = lines[i][:-len(old)] + new


def apply(raw: bytes, mode: str) -> bytes:
    lines = _lines(raw, mode)
    _need(sha256(raw).hexdigest() in FIR4_PINS, "Unsealed FIR4 input")
    _need(_B2 not in raw, "b2 already private")
    start, end = _block(lines, _COMMON)
    _need(not any(row.startswith(b"CDIAG_FINE_") for row in lines[start:end]), "Shared trim")
    # Keep native b2 precharge, tail, devices and loads. Only the two b5 capacitors are donors.
    donor = _pair(lines, _B5, (b"6", b"4"), (b"6", b"4"))
    _pair(lines, _B0, _BASE, _SHIFT if mode == "BIT20" else _BASE)
    _rebind(lines, _COMMON, _B2)
    clone = lines[start:end+1]
    clone[0] = clone[0].replace(_COMMON, _B2, 1)
    clone[-1] = clone[-1].replace(_COMMON, _B2, 1)
    clone[-1:-1] = donor
    lines[end+1:end+1] = clone
    return b"\n".join(lines) + b"\n"


def restore(raw: bytes, mode: str) -> bytes:
    lines = _lines(raw, mode)
    start, end = _block(lines, _B2)
    del lines[start:end+1]
    _rebind(lines, _B2, _COMMON)
    _pair(lines, _B0, _SHIFT if mode == "BIT20" else _BASE, _BASE)
    original = b"\n".join(lines) + b"\n"
    # Replaying also rejects edits inside the removed clone or a displaced clone.
    _need(apply(original, mode) == raw, "Not a canonical b2 intervention")
    return original
