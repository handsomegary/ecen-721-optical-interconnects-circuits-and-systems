"""Redistribute the sealed BIT20 drain pairs, preserving 10 aF per comparator."""
from hashlib import sha256

import bit_patch as bp


# Case order checked against both the BIT20 authorization and collection 856046.
BIT20_PINS = (
    "d1c34cc49ff09017089d7fc6b5e346917f004535eb46e35bccc40292a43272e4",
    "76a5b6cf14ffff6edf6ee0706de4809acbd4adb77d002f42080cbf61baf7e6cc",
    "c0865b0e2916bd0fd2582ee0312a1b5a29375977b55190ebd89a1aaca2793ec4",
    "0530f0c1cb397baf941c752a0cc7fc6edb60881d99ece82e3c648b5a1430f82f",
    "79c12cd50ea4e9e043080709998a11ffc44a43c45625f12a0752de4840b1a19f",
    "17cc74b4d1b1f3d1e4a4211e2483226daeafd9beeea9543dcf370ef50dfc55c2",
)
OUTPUT_PINS = {
    "CENTER": (
        "1fab7636671cc4c9c69710143788de7f3710168e42b1dedbe748db7f00c5707f",
        "c26c4cf63369de5e1476e516f20d7342a9848dae22f4a5badec879a81d484b0c",
        "9bacb4bb7ac1e7eb4b074bb2aebc6e4727b62e1bded74c60cce93ab3d6a13dea",
        "c35fb693e36f0d6707728037ad75f9817d2a2f1848c75e0dd6ceda9e4e66010b",
        "c28be2e514df43be285131f5653c1315ac5e262889025df5a22e4e773fbb86c2",
        "2931ecef763fa61142c3efdaf3a1b120c92d92af8e1cc14c7cf75c2280a09bea",
    ),
    "COARSE": (
        "246d7195e7734047014412ed443543daf3ef5f92ea69eb8c6f4eda3c55b5bf84",
        "2dbfecbe3577081f2a960949a1f67120025725ac2c3d9520a74c9e5c65456319",
        "70ba8b3cd64af9b9f1ff0f721e3e605f910c06f33d31f4adc4cbc086dd94d274",
        "9fd9834bbe37ebddb55414727d3c3a36383b44a2a32ba629762998355f62f927",
        "6a9da15248c8c3f6a87fd54b11931d0cd4214ec018af697a89b5d5808c13a96b",
        "a5f681fcd061afdca427e6829a65742d0d246c4872673c4773e2cbb0ea5f72e4",
    ),
}


def _transform(raw, mode, reverse):
    bp._need(type(mode) is str and mode in OUTPUT_PINS, "Unknown centering arm")
    lines = bp._lines(raw, "BIT20")
    src, dst = BIT20_PINS, OUTPUT_PINS[mode]
    if reverse:
        src, dst = dst, src
    digest = sha256(raw).hexdigest()
    bp._need(digest in src, "Unsealed input or incorrect centering arm")
    # The b2 clone already exists. Changing its donor b5 must leave b2 intact.
    for name, old, new in (
        (bp._B0, (b"8", b"2"), (b"8.3", b"1.7")),
        (bp._B2, (b"6", b"4"), (b"6", b"4")),
        (bp._B5, (b"6", b"4"), (b"1", b"9") if mode == "COARSE" else (b"6", b"4")),
    ):
        if reverse:
            old, new = new, old
        bp._pair(lines, name, old, new)
    data = b"\n".join(lines) + b"\n"
    bp._need(sha256(data).hexdigest() == dst[src.index(digest)], "Incorrect centering output")
    return data


def apply(raw: bytes, mode: str) -> bytes:
    return _transform(raw, mode, False)


def restore(raw: bytes, mode: str) -> bytes:
    return _transform(raw, mode, True)
