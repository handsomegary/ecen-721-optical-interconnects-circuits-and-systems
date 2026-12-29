"""Queue the approved first-account TI112 array using its original Slurm submitter."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys


BASE_NAME = "PAM4_TI112_FRONTEND_FIX_TT_20261126"
BASE_MANIFEST_SHA = "84bdc36fb9b832e811a445b660b0f701c0b8592babcc37b20678b5480b5d1792"
RUN_NAME = "pam4_ti112_frontend_fix_tt_20261126.LTNUD8"
APPROVAL_SHA = "7d3d9496aacafe09e9050ca58f265997cfbd2d9cd9f3cd89904c00047678716f"


def checked_package(directory):
    directory = Path(directory).expanduser().resolve(strict=True)
    manifest = (directory / "SHA256SUMS.txt").read_bytes()
    if sha256(manifest).hexdigest() != BASE_MANIFEST_SHA:
        raise ValueError("Expected the sealed 20:57 TI112 package manifest")
    for line in manifest.decode("ascii").splitlines():
        pin, name = line.split("  ", 1)
        if sha256((directory / name).read_bytes()).hexdigest() != pin:
            raise ValueError("Original TI112 package member changed: " + name)
    return directory


package = checked_package(os.environ.get("PAM4_TI112_PACKAGE", Path(__file__).resolve().parent.parent / BASE_NAME))
sys.path.insert(0, str(package))
import ti_run
import ti_submit

for module in (ti_submit, ti_run, ti_run.ti_design):
    if Path(module.__file__).resolve().parent != package:
        raise ValueError("Integration module was not loaded from the sealed TI112 package")


class QueueSubmitter(ti_submit.Submitter):
    def capacity(self, requested):
        old_lanes, deferred = super().capacity(requested)
        if deferred and deferred["existing_project_jobs"]:
            return old_lanes, deferred
        # Slurm applies the QoS CPU ceiling when tasks start. Queue occupancy
        # from other work does not reduce the requested array throttle.
        return requested, None


def submit_approved(root, throttle):
    root = Path(root).expanduser().resolve(strict=True)
    if root.name != RUN_NAME or ti_submit.io.sha(root / "approval.json") != APPROVAL_SHA:
        raise ValueError("Use the original run root and its approved 21:12 receipt")
    return QueueSubmitter(ti_run, root).submit(throttle)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    action = cli.add_mutually_exclusive_group(required=True)
    action.add_argument("--verify", action="store_true", help="verify the sealed package and all 18 portable inputs")
    action.add_argument("--root", type=Path, help="submit once from the already approved run root")
    cli.add_argument("--max-parallel", type=int, choices=range(1, ti_submit.LANES+1), default=ti_submit.LANES)
    args = cli.parse_args()
    if args.verify:
        result = dict(base_manifest_sha256=BASE_MANIFEST_SHA, portable_sha256=ti_run.verify())
    else:
        result = submit_approved(args.root, args.max_parallel)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
