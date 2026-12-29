#!/bin/bash
#SBATCH --job-name=pam4-sar7-transfer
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
: "${PAM4_TRANSFER_PACKAGE:?Use the reviewed transfer package}"
: "${PAM4_TRANSFER_ROOT:?Use the approved transfer run root}"
: "${PAM4_TRANSFER_PHASE:?Use the accepted control or variants job}"
source /opt/coe/cadence/IC231/setup.IC231.linux.bash
export PATH="$HOME/ECEN721/py311bin:/opt/coe/cadence/SPECTRE/tools.lnx86/bin:$PATH"
set -u
export LC_ALL=C.UTF-8 PYTHONIOENCODING=utf-8 SPECTRE_DEFAULTS=-E
case "$PAM4_TRANSFER_PHASE" in
    control) [[ -z ${SLURM_ARRAY_TASK_ID+x} ]] || exit 64; index=0 ;;
    variants) [[ ${SLURM_ARRAY_TASK_ID:-} =~ ^[1-6]$ ]] || exit 64; index=$SLURM_ARRAY_TASK_ID ;;
    *) exit 64 ;;
esac
now=$(date +%s)
batch_end=$(date -u -d '2026-11-24T21:00:00Z' +%s)
allocation_end=${SLURM_JOB_END_TIME:-$((now + 1800))}
[[ $allocation_end =~ ^[0-9]+$ ]] || exit 64
if (( allocation_end < batch_end )); then batch_end=$allocation_end; fi
remaining=$((batch_end - now - 5))
if (( remaining <= 0 )); then exit 65; fi
exec timeout --kill-after=5s "${remaining}s" /usr/bin/python3.11 -B "$PAM4_TRANSFER_PACKAGE/transfer.py" run \
    --root "$PAM4_TRANSFER_ROOT" --index "$index"
