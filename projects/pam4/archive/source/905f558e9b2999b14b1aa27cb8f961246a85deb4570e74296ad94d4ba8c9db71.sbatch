#!/bin/bash
#SBATCH --job-name=pam4-sar7-b1-parallel
#SBATCH --partition=adademic
#SBATCH --qos=olympus-academic
#SBATCH --account=all
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=1
#SBATCH --mem=6G
#SBATCH --time=00:12:00
#SBATCH --no-requeue
#SBATCH --signal=B:TERM@60

set -eo pipefail
: "${PAM4_SAR7_B1_PARALLEL_PACKAGE:?Set exact reviewed package}"
: "${PAM4_SAR7_B1_PARALLEL_ROOT:?Set variant isolated root}"
: "${PAM4_SAR7_B1_PARALLEL_APPROVAL:?Set its exact approval}"
: "${PAM4_SAR7_B1_PARALLEL_VARIANT:?Set approved variant}"
: "${PAM4_SAR7_ACCEPT_GAP_PACKAGE:?Set immutable case21 parent}"
: "${PAM4_PDK_ROOT:?Set existing approved private model root}"

source /opt/coe/cadence/IC231/setup.IC231.linux.bash
export PATH="$HOME/ECEN721/py311bin:/opt/coe/cadence/SPECTRE/tools.lnx86/bin:$PATH"
set -u
export LC_ALL=C.UTF-8 PYTHONIOENCODING=utf-8 SPECTRE_DEFAULTS=-E
exec /usr/bin/python3.11 -B "$PAM4_SAR7_B1_PARALLEL_PACKAGE/sar7_b1_parallel.py" run \
  --variant "$PAM4_SAR7_B1_PARALLEL_VARIANT" --root "$PAM4_SAR7_B1_PARALLEL_ROOT" \
  --approval "$PAM4_SAR7_B1_PARALLEL_APPROVAL" --model-root "$PAM4_PDK_ROOT"
