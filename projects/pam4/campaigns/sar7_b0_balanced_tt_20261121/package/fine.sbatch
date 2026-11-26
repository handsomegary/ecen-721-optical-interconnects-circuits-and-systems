#!/bin/bash
#SBATCH --job-name=pam4-sar7-b0-balanced
#SBATCH --partition=adademic
#SBATCH --qos=olympus-academic
#SBATCH --account=all
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=1
#SBATCH --mem=6G
#SBATCH --time=00:30:00
#SBATCH --no-requeue

set -eo pipefail
: "${PAM4_FINE_PACKAGE:?Use the reviewed fine package}"
: "${PAM4_FINE_ROOT:?Use the approved fine run root}"
: "${PAM4_FINE_BATCH_END_UTC:?Use the admitted batch window}"
source /opt/coe/cadence/IC231/setup.IC231.linux.bash
export PATH="$HOME/ECEN721/py311bin:/opt/coe/cadence/SPECTRE/tools.lnx86/bin:$PATH"
set -u
export LC_ALL=C.UTF-8 PYTHONIOENCODING=utf-8 SPECTRE_DEFAULTS=-E
[[ ${SLURM_ARRAY_TASK_ID:-} =~ ^[0-4]$ ]] || exit 64
[[ ${SLURM_CPUS_PER_TASK:-} == 1 ]] || exit 64
now=$(date +%s)
batch_end=$(date -u -d "$PAM4_FINE_BATCH_END_UTC" +%s)
allocation_end=${SLURM_JOB_END_TIME:-$((now + 1800))}
[[ $allocation_end =~ ^[0-9]+$ ]] || exit 64
if (( allocation_end < batch_end )); then batch_end=$allocation_end; fi
remaining=$((batch_end - now - 5))
if (( remaining <= 0 )); then exit 65; fi
exec timeout --kill-after=5s "${remaining}s" /usr/bin/python3.11 -B "$PAM4_FINE_PACKAGE/fine_run.py" run \
    --root "$PAM4_FINE_ROOT" --index "$SLURM_ARRAY_TASK_ID"
