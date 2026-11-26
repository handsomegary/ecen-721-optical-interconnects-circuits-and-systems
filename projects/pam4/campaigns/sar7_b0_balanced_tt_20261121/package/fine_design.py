"""Five physical bit-0 load splits with an identical ten-attofarad total."""

from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
TRANSFER_MANIFEST_SHA = "f6179ea3d38cfc04c17bd2099701184885ef5a5849c2c899581ddb411f868f95"
BASELINE_SHA = "75889f32f0d3e5d07c29283de0be28a4fa896e3543c6ee0a7fe88a4cb0d38f9f"
SPLITS_AF = ((5, 5), (6, 4), (4, 6), (8, 2), (2, 8))
COARSE_P = b"CDIAG_DRAIN (p 0) capacitor c=5e-17\n"
COARSE_Q = b"CDIAG_DRAIN (q 0) capacitor c=5e-17\n"


def case_ids():
    return tuple(range(len(SPLITS_AF)))


def _load_file(directory, name):
    path = directory / (name + ".py")
    spec = spec_from_file_location("_sar7_coarse_" + name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def prior():
    """Authenticate the original package before resolving its three absolute sibling imports."""
    directory = Path(os.environ.get("PAM4_SAR7_TRANSFER_PACKAGE",
                     HERE.parent / "PAM4_SAR7_TRANSFER_DIAGNOSTIC_TT_20261121")).resolve(strict=True)
    manifest = (directory / "SHA256SUMS.txt").read_bytes()
    if sha256(manifest).hexdigest() != TRANSFER_MANIFEST_SHA:
        raise ValueError("Unexpected transfer package manifest")
    for entry in manifest.decode("ascii").splitlines():
        pin, name = entry.split("  ", 1)
        if Path(name).name != name or sha256((directory / name).read_bytes()).hexdigest() != pin:
            raise ValueError("Changed original transfer package payload: " + name)
    # The sealed predecessor imports these three siblings by their short names.
    # Restore the caller's module namespace once transfer has its own references.
    saved = {name: sys.modules.get(name) for name in ("audit", "builder", "metrics")}
    try:
        for name in saved:
            sys.modules[name] = _load_file(directory, name)
        transfer = _load_file(directory, "transfer")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
    transfer.verify_files()
    return transfer


@lru_cache(maxsize=1)
def _parents():
    transfer = prior()
    baseline, base_meta = transfer.build(0)
    p_template, p_meta = transfer.build(5)
    q_template, q_meta = transfer.build(6)
    if (sha256(baseline).hexdigest() != BASELINE_SHA or base_meta["portable_sha256"] != BASELINE_SHA
            or p_template.count(COARSE_P) != 1 or q_template.count(COARSE_Q) != 1
            or p_template.replace(COARSE_P, COARSE_Q) != q_template
            or b"CDIAG_FINE_" in p_template
            or p_meta["diagnostic"]["case"]["node"] != "p" or q_meta["diagnostic"]["case"]["node"] != "q"
            or base_meta["wave"] != p_meta["wave"] or base_meta["wave"] != q_meta["wave"]):
        raise ValueError("Original baseline or mirrored b0 probe changed")
    return p_template, base_meta


def build(index):
    if type(index) is not int or index not in case_ids():
        raise ValueError("Unknown fixed b0 case")
    p_aF, q_aF = SPLITS_AF[index]
    if p_aF <= 0 or q_aF <= 0 or p_aF + q_aF != 10:
        raise ValueError("Invalid fixed total")
    template, base_meta = _parents()
    replacement = (f"CDIAG_FINE_P (p 0) capacitor c={p_aF}e-18\n"
                   f"CDIAG_FINE_Q (q 0) capacitor c={q_aF}e-18\n").encode("ascii")
    portable = template.replace(COARSE_P, replacement)
    meta = deepcopy(base_meta)
    meta["portable_sha256"] = sha256(portable).hexdigest()
    meta["diagnostic"].update(case=dict(index=index, name=f"b0_p{p_aF}_q{q_aF}_aF",
                                       axis="fixed_total_b0_drains", p_aF=p_aF, q_aF=q_aF, total_aF=10),
                              coarse_orientation_cases={"p": 5, "q": 6})
    return portable, meta
