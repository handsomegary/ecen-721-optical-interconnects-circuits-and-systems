#!/usr/bin/env bash
#SBATCH --job-name=pam4-sar7-slice
#SBATCH --cpus-per-task=1
#SBATCH --mem=6G
#SBATCH --time=00:30:00

set -euo pipefail

: "${PAM4_SAR7_PACKAGE:?Set the verified SAR slice package directory}"
: "${PAM4_SAR7_RUN_ROOT:?Set a new directory beneath ~/ecen720_28nm/runs}"
: "${PAM4_SAR7_APPROVAL:?Set the path to the campaign approval JSON}"
: "${PAM4_PDK_ROOT:?Set the existing private shrink kit root}"
: "${PAM4_C0_ORIGINAL_PACKAGE:?Set the original C0 runner package}"
: "${PAM4_C0_SWITCH_PACKAGE:?Set the completed SWITCH64 source package}"
: "${PAM4_C0_R5_ORIGINAL:?Set the original r5 source directory}"

exec python3 -B "$PAM4_SAR7_PACKAGE/sar7_run.py" run --index "${1:?Pass case index 0 or 1}" \
    --root "$PAM4_SAR7_RUN_ROOT" --model-root "$PAM4_PDK_ROOT" --approval "$PAM4_SAR7_APPROVAL"
