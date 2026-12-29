#!/bin/bash
#SBATCH --job-name=pam4-ti112-drive
#SBATCH --partition=adademic
#SBATCH --qos=olympus-academic
#SBATCH --account=all
#SBATCH --array=0-2%3
#SBATCH --dependency=afterok:789304
#SBATCH --kill-on-invalid-dep=yes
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
[[ ${SLURM_ARRAY_TASK_ID:-} =~ ^[0-2]$ && ${SLURM_CPUS_PER_TASK:-} == 1 ]] || exit 64
exec /usr/bin/python3.11 -B "$PAM4_DRIVE_PACKAGE/drive_run.py" run --root "$PAM4_DRIVE_ROOT" --index "$SLURM_ARRAY_TASK_ID"
