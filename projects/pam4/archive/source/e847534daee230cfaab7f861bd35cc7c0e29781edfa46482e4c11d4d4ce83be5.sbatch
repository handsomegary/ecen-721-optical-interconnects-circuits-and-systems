#!/bin/bash
#SBATCH --job-name=pam4-sar7-near-pool
#SBATCH --partition=adademic
#SBATCH --qos=olympus-academic
#SBATCH --account=all
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=1
#SBATCH --mem=6G
#SBATCH --time=12:00:00
#SBATCH --no-requeue

set -eo pipefail
: "${PAM4_POOL_PACKAGE:?Set exact pool package}"
: "${PAM4_POOL_ROOT:?Set approved pool root}"
: "${SLURM_ARRAY_TASK_ID:?Use the authorized pool array}"
source /opt/coe/cadence/IC231/setup.IC231.linux.bash
export PATH="$HOME/ECEN721/py311bin:/opt/coe/cadence/SPECTRE/tools.lnx86/bin:$PATH"
set -u
export LC_ALL=C.UTF-8 PYTHONIOENCODING=utf-8 SPECTRE_DEFAULTS=-E
# Clamp the process tree to the earlier of delegation and actual allocation.
# The runner reserves time before this bound to score and retire its own RAW.
now=$(date +%s)
cutoff=$(date -u -d '2026-11-23T21:00:00Z' +%s)
allocation_end=${SLURM_JOB_END_TIME:-$((now + 43200))}
[[ $allocation_end =~ ^[0-9]+$ ]] || { echo 'Missing valid allocation end time.' >&2; exit 64; }
if (( allocation_end < cutoff )); then cutoff=$allocation_end; fi
export PAM4_POOL_END_EPOCH="$cutoff"
seconds=$((cutoff - now - 5))
if (( seconds <= 0 )); then echo 'Authorization or allocation ended.' >&2; exit 65; fi
exec timeout --kill-after=5s "${seconds}s" /usr/bin/python3.11 -B "$PAM4_POOL_PACKAGE/pool_campaign.py" run \
  --root "$PAM4_POOL_ROOT" --lane "$SLURM_ARRAY_TASK_ID" --segment 0
