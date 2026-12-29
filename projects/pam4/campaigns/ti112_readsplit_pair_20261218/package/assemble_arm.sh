#!/usr/bin/env bash
# Rebuild one original arm folder from package/common + package/<ARM> and verify it
# against that arm's original SHA256SUMS.txt.
# usage: bash assemble_arm.sh SLIMBUF|BITFORK <empty destination directory>
set -euo pipefail
arm=${1:?arm SLIMBUF or BITFORK}; dest=${2:?destination directory}
case "$arm" in
  SLIMBUF) name=PAM4_TI112_CML_SLIMBUF_ACCT1_TT_20261218 ;;
  BITFORK) name=PAM4_TI112_CML_BITFORK_ACCT2_TT_20261218 ;;
  *) echo "unknown arm: $arm" >&2; exit 64 ;;
esac
here=$(cd "$(dirname "$0")" && pwd -P)
mkdir -p -- "$dest"; dest=$(cd "$dest" && pwd -P)
[[ ! -e "$dest/$name" ]] || { echo "refusing to overwrite $dest/$name" >&2; exit 65; }
mkdir -- "$dest/$name"
cp -- "$here"/common/* "$dest/$name/"
cp -- "$here/$arm"/* "$dest/$name/"
(cd "$dest/$name" && sha256sum -c --quiet SHA256SUMS.txt && echo "$name: all files match SHA256SUMS.txt")
