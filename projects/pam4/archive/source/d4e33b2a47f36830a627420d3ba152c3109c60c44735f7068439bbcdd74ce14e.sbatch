#!/bin/bash
#SBATCH --partition=adademic
#SBATCH --qos=olympus-academic
#SBATCH --account=all
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=1
#SBATCH --mem=8G
#SBATCH --time=02:00:00
#SBATCH --no-requeue

set -eo pipefail
source /opt/coe/cadence/IC231/setup.IC231.linux.bash
export PATH="$HOME/ECEN721/py311bin:/opt/coe/cadence/SPECTRE/tools.lnx86/bin:$PATH"
set -u
export LC_ALL=C.UTF-8 PYTHONIOENCODING=utf-8 SPECTRE_DEFAULTS=-E
[[ ${PAM4_GRID_STAGE:-} =~ ^[AB]$ && ${SLURM_ARRAY_TASK_ID:-} =~ ^[0-9]{1,3}$ && ${SLURM_CPUS_PER_TASK:-} == 1 ]] || exit 64
(( 10#$SLURM_ARRAY_TASK_ID < 108 )) || exit 64
exec /usr/bin/python3.11 -B "$PAM4_GRID_PACKAGE/grid_run.py" run --root "$PAM4_GRID_ROOT" --stage "$PAM4_GRID_STAGE" --index "$SLURM_ARRAY_TASK_ID"
