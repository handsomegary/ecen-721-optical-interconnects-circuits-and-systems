#!/bin/bash
#SBATCH --job-name=pam4-sar7-near
#SBATCH --partition=adademic
#SBATCH --qos=olympus-academic
#SBATCH --account=all
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=1
#SBATCH --mem=6G
#SBATCH --time=00:20:00
#SBATCH --no-requeue

set -eo pipefail
: "${PAM4_NEAR_PACKAGE:?Set exact reviewed package}"
: "${PAM4_NEAR_ROOT:?Set exact approved second-account root}"
: "${PAM4_NEAR_PHASE:?Set reference or full}"
source /opt/coe/cadence/IC231/setup.IC231.linux.bash
export PATH="$HOME/ECEN721/py311bin:/opt/coe/cadence/SPECTRE/tools.lnx86/bin:$PATH"
set -u
export LC_ALL=C.UTF-8 PYTHONIOENCODING=utf-8 SPECTRE_DEFAULTS=-E
# The Python runner verifies second-account approval, source pins, and durable
# positive reference before any full solver. It alone validates a success marker.
case "$PAM4_NEAR_PHASE" in
  reference)
    if [ -n "${SLURM_ARRAY_TASK_ID:-}" ]; then
      echo 'Reference must be one discrete job.' >&2
      exit 64
    fi
    exec /usr/bin/python3.11 -B "$PAM4_NEAR_PACKAGE/near_campaign.py" reference --root "$PAM4_NEAR_ROOT"
    ;;
  full)
    : "${SLURM_ARRAY_TASK_ID:?Full candidates require the reviewed array}"
    exec /usr/bin/python3.11 -B "$PAM4_NEAR_PACKAGE/near_campaign.py" full \
      --root "$PAM4_NEAR_ROOT" --slot "$SLURM_ARRAY_TASK_ID"
    ;;
  *) echo 'Unknown reviewed phase.' >&2; exit 64 ;;
esac
