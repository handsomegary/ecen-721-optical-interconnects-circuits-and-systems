#!/bin/bash
#SBATCH --job-name=ecen721-pn-pilot
#SBATCH --cpus-per-task=6
#SBATCH --mem=16G
#SBATCH --time=04:00:00
#SBATCH --array=0-0%1
set -euo pipefail
: "${PN_PACKAGE_ROOT:?Set the reviewed package path on Olympus}"
: "${PN_ADMISSION:?Set admitted original r5 input manifest}"
: "${PN_APPROVAL:?Set user-approved plan/admission/case manifest}"
: "${PN_RUN_ROOT:?Create a new campaign under ~/ecen720_28nm/runs}"
# Operator loads the existing licensed environment. Do not copy/print license settings.
unset OA_HOME LD_LIBRARY_PATH
source /opt/coe/cadence/IC231/setup.IC231.linux.bash
export PATH="/opt/coe/cadence/SPECTRE/tools.lnx86/bin:$PATH"
export SPECTRE_DEFAULTS=-E
python3 "$PN_PACKAGE_ROOT/native/run_case.py" \
  --admission "$PN_ADMISSION" --plan "$PN_PACKAGE_ROOT/protocol/phase_A_plan.json" \
  --approval "$PN_APPROVAL" --run-root "$PN_RUN_ROOT" \
  --case-index "$SLURM_ARRAY_TASK_ID"
