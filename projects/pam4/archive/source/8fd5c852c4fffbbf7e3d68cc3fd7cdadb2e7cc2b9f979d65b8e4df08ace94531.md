# Olympus 第二帳號的執行環境

本批沿用第二帳號 A/B（790931／790932）已驗證的 staging `pam4_ti112_balance_stage_20261127.V9SVWW`、本帳號的 28 nm TT 環境、Spectre 23.1 與 Python 3.11。原套件與原 run 各在其原目錄。新批次建立自己的 staging、run 和送件登錄。

在第二帳號載入當時使用的 TT profile。如需重建環境，使用原 sampler 套件 DEPENDENCIES.md 中「在第二帳號驗證」末段的環境設定，沿用當時解開的相依包。下列命令從含本次 ZIP 與校驗檔的目錄執行。

```bash
set -e -o pipefail
umask 077
zip=ECEN721_PAM4_TI112_DRIVE_DEGEN_TT_20261128.zip
sha256sum -c "$zip.sha256"
runs="$HOME/ecen720_28nm/runs"
s="$runs/pam4_ti112_balance_stage_20261127.V9SVWW"
export PAM4_SKEW_PACKAGE="$s/PAM4_TI112_SAMPLER_BALANCE_TT_20261127"
export PAM4_GRID1_PACKAGE="$s/PAM4_TI112_LONG_TT_20261127"
export PAM4_SAR7_NEAR_PACKAGE="$s/PAM4_SAR7_NEAR_PASS_FULL_TT_20261121"
export PAM4_SAR7_POOL_PACKAGE="$s/PAM4_SAR7_NEAR_POOL_TT_20261121"
export PAM4_SAR7_TRANSFER_PACKAGE="$s/PAM4_SAR7_TRANSFER_DIAGNOSTIC_TT_20261121"
export PAM4_SAR7_FINE_PACKAGE="$s/PAM4_SAR7_B0_BALANCED_TT_20261121"
export PAM4_TI112_PACKAGE="$s/PAM4_TI112_FRONTEND_FIX_TT_20261126"
export PAM4_HOLD_PACKAGE="$s/PAM4_TI112_HOLD_MEMORY_TT_20261126"
export PAM4_LOAD_PACKAGE="$s/PAM4_TI112_CML_LOAD_DIAGNOSTIC_TT_20261126"
export PAM4_DRIVE_PACKAGE="$s/PAM4_TI112_FULL_LOAD_DRIVE_TT_20261126"
deps="$s/deps"
if [[ ! -f "$deps/env_near_dependencies.sh" ]]; then
    deps="$runs/pam4_sar7_near_xfer_20261121.N1q1Jx/deps"
fi
source "$deps/env_near_dependencies.sh"
: "${PAM4_PDK_ROOT:?load the original second-account TT environment}"
(
    cd "$PAM4_SKEW_PACKAGE"
    printf '%s  %s\n' 970048658ad44477d93101295c5f25eaa7459e1e38fee7d8764fa722f4cbfe0b SHA256SUMS.txt | sha256sum -c -
    sha256sum -c SHA256SUMS.txt
)
stage=$(mktemp -d "$runs/pam4_ti112_drive_degen_stage_20261128.XXXXXX")
unzip -q "$zip" -d "$stage"
cd "$stage/PAM4_TI112_DRIVE_DEGEN_TT_20261128"
sha256sum -c SHA256SUMS.txt
```

第二帳號身分由原 769731 核准收據驗證。照原 sampler 包可從預設路徑或 `PAM4_SECOND_ACCOUNT_PROOF` 讀取該原件。跨案對照只讀既有 `pam4_ti112_sampler_balance_tt_20261127.gtkaUw/balance_B_report.json`。模型與實際生成的輸入均留在執行端。
