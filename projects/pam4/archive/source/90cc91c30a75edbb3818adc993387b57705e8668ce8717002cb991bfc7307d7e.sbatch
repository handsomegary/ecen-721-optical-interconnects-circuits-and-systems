#!/bin/bash
#SBATCH --job-name=pam4-sar7-three-day
#SBATCH --partition=adademic
#SBATCH --qos=olympus-academic
#SBATCH --account=all
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=1
#SBATCH --mem=6G
#SBATCH --time=12:00:00
#SBATCH --array=0-4%5
#SBATCH --no-requeue
#SBATCH --signal=B:TERM@180

set -eo pipefail
: "${PAM4_SAR7_CAMPAIGN_PACKAGE:?Set exact reviewed campaign package}"
: "${PAM4_SAR7_CAMPAIGN_ROOT:?Set exact approved canonical campaign root}"
: "${PAM4_SAR7_CAMPAIGN_SEGMENT:?Set segment 0 through 5}"
: "${SLURM_ARRAY_TASK_ID:?Run only through the reviewed array chain}"
source /opt/coe/cadence/IC231/setup.IC231.linux.bash
export PATH="$HOME/ECEN721/py311bin:/opt/coe/cadence/SPECTRE/tools.lnx86/bin:$PATH"
set -u
export LC_ALL=C.UTF-8 PYTHONIOENCODING=utf-8 SPECTRE_DEFAULTS=-E
# The runner validates approval and SUCCESS.json itself. A bare marker is never trusted.
# exec forwards the advance batch TERM to the runner's own graceful-stop handler.
exec /usr/bin/python3.11 -B "$PAM4_SAR7_CAMPAIGN_PACKAGE/campaign.py" run \
  --root "$PAM4_SAR7_CAMPAIGN_ROOT" --segment "$PAM4_SAR7_CAMPAIGN_SEGMENT" \
  --lane "$SLURM_ARRAY_TASK_ID"
