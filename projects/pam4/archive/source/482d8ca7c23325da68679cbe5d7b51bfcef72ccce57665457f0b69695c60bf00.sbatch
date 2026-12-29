#!/bin/bash
set -e -o pipefail
source /opt/coe/cadence/IC231/setup.IC231.linux.bash
export PATH="$HOME/ECEN721/py311bin:/opt/coe/cadence/SPECTRE/tools.lnx86/bin:$PATH"
set -u
export LC_ALL=C.UTF-8 PYTHONIOENCODING=utf-8 SPECTRE_DEFAULTS=-E
[[ ${SLURM_ARRAY_TASK_ID:-} == 3 && ${SLURM_CPUS_PER_TASK:-} == 1 ]] || exit 64
exec /usr/bin/python3.11 -B "$PAM4_NATIVE_REPAIR_PACKAGE/native_repair.py" fallback-run
