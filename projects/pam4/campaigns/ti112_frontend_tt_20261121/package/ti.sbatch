#!/bin/bash
#SBATCH --job-name=pam4-ti112-frontend
#SBATCH --partition=adademic
#SBATCH --qos=olympus-academic
#SBATCH --account=all
#SBATCH --array=0-5%6
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=1
#SBATCH --mem=8G
#SBATCH --time=03:00:00
#SBATCH --no-requeue

set -eo pipefail
source /opt/coe/cadence/IC231/setup.IC231.linux.bash
export PATH="$HOME/ECEN721/py311bin:/opt/coe/cadence/SPECTRE/tools.lnx86/bin:$PATH"
set -u
export LC_ALL=C.UTF-8 PYTHONIOENCODING=utf-8 SPECTRE_DEFAULTS=-E
[[ ${SLURM_ARRAY_TASK_ID:-} =~ ^[0-5]$ && ${SLURM_CPUS_PER_TASK:-} == 1 ]] || exit 64
lane=$SLURM_ARRAY_TASK_ID
for case_id in "$lane" "$((lane + 6))"; do
    /usr/bin/python3.11 -B "$PAM4_TI112_PACKAGE/ti_run.py" run --root "$PAM4_TI112_ROOT" --index "$case_id"
done
