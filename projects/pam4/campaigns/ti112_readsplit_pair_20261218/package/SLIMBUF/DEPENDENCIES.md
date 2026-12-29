# 第一帳號的相依與固定目錄

在本帳號私有上傳目錄核對本輪 ZIP、旁檔與交接指紋。使用 852232 已核對的本帳號原生結果和前一輪的共用來源。兩帳號無須交叉存取。僅執行本帳號的新臂。已存在的目錄只核對，不能覆寫。

~~~bash
umask 077
readsplit_upload=$(pwd -P)
source "$HOME/ecen720_28nm/runs/incoming_gain_neut_20261203/session_env.sh" || exit 1
set -e -o pipefail
upload="$readsplit_upload"
runs="$HOME/ecen720_28nm/runs"
prior="$runs/pam4_ti112_switch_pkg_20261216.from849453"
support="$prior/PAM4_TI112_SWITCH_SUPPORT_20261216"
export PAM4_SWITCH_PACKAGE="$prior/PAM4_TI112_CML_PARK_ACCT1_TT_20261216"
export PAM4_UNILATERAL_PACKAGE="$runs/pam4_ti112_unilateral_pkg_20261216.from850216/PAM4_TI112_CML_UPARK_ACCT1_TT_20261216"
export PAM4_GAP_PACKAGE="$runs/pam4_ti112_gap_pkg_20261216.from850353/PAM4_TI112_CML_GUPARK_ACCT1_TT_20261216"
export PAM4_B0PAIR_PACKAGE="$runs/pam4_ti112_b0pair_pkg_20261216.from850584/PAM4_TI112_CML_QLOAD_ACCT1_TT_20261216"
export PAM4_REAL_PACKAGE="$runs/pam4_ti112_real_pkg_20261216.from850851/PAM4_TI112_CML_RSHUNT_ACCT1_TT_20261216"
export PAM4_TG_PACKAGE="$runs/pam4_ti112_tg_pkg_20261216.from851236/PAM4_TI112_CML_TGONLY_ACCT1_TT_20261216"
control="$runs/pam4_ti112_cml_tgonly_acct1_tt_20261216.from851236"
export PAM4_CONTROL_REPORT="$control/study_report.json"
export PAM4_TG_COMPARISON="$control/paired_comparison.json"
export PAM4_FREEZE_PACKAGE="$support/PAM4_TI112_ACQUISITION_FREEZE_ACCT1_TT_20261203"
export PAM4_TRACK_PACKAGE="$support/PAM4_TI112_CML_TRACK_SETTLING_ACCT1_TT_20261207"
export PAM4_SCALE_PACKAGE="$support/PAM4_TI112_CML_DIFF_SCALE_ACCT1_TT_20261208"
export PAM4_MAIN_PACKAGE="$support/PAM4_TI112_SCALE_MAIN_ACCT1_TT_20261208"
export PAM4_EARLY_PACKAGE="$support/PAM4_TI112_SCALE_EARLY_OFF_ACCT1_TT_20261208"
export PAM4_ZERO_PACKAGE="$support/PAM4_TI112_CML_ZERO_ACCT1_TT_20261213"
export PAM4_PRECHARGE_PACKAGE="$support/PAM4_TI112_CML_PRECHARGE_ACCT1_TT_20261213"
export PAM4_TRIM_PACKAGE="$support/PAM4_TI112_CML_TRIM_ACCT1_TT_20261214"
export PAM4_UNMASK_PACKAGE="$support/PAM4_TI112_CML_UNMASK_ACCT1_TT_20261214"
export PAM4_CLEAR_PACKAGE="$support/PAM4_TI112_CML_CLEAR_ACCT1_TT_20261214"
export PAM4_RESTORE_PACKAGE="$support/PAM4_TI112_CML_RESTORE_ACCT1_TT_20261215"
export PAM4_MIDPOINT_PACKAGE="$support/PAM4_TI112_CML_MIDPOINT_ACCT1_TT_20261215"
export PAM4_RELEASE_PACKAGE="$support/PAM4_TI112_CML_RELEASE_ACCT1_TT_20261215"
export PAM4_CONDUCT_PACKAGE="$support/PAM4_TI112_CML_CONDUCT_ACCT1_TT_20261215"
stage="$runs/pam4_ti112_readsplit_pkg_20261218.from852232"
name="PAM4_TI112_CML_SLIMBUF_ACCT1_TT_20261218"
zip="ECEN721_PAM4_TI112_READSPLIT_PAIR_TT_20261218.zip"
pkg="$stage/$name"
root="$runs/pam4_ti112_cml_slimbuf_acct1_tt_20261218.from852232"
assert_readsplit_root() {
  [[ "$runs" == "$HOME/ecen720_28nm/runs" &&
     "$stage" == "$runs/pam4_ti112_readsplit_pkg_20261218.from852232" &&
     "$pkg" == "$stage/PAM4_TI112_CML_SLIMBUF_ACCT1_TT_20261218" && "$root" == "$runs/pam4_ti112_cml_slimbuf_acct1_tt_20261218.from852232" &&
     "$control" == "$runs/pam4_ti112_cml_tgonly_acct1_tt_20261216.from851236" &&
     "$support" == "$runs/pam4_ti112_switch_pkg_20261216.from849453/PAM4_TI112_SWITCH_SUPPORT_20261216" &&
     "$PAM4_SWITCH_PACKAGE" == "$runs/pam4_ti112_switch_pkg_20261216.from849453/PAM4_TI112_CML_PARK_ACCT1_TT_20261216" &&
     "$PAM4_UNILATERAL_PACKAGE" == "$runs/pam4_ti112_unilateral_pkg_20261216.from850216/PAM4_TI112_CML_UPARK_ACCT1_TT_20261216" &&
     "$PAM4_GAP_PACKAGE" == "$runs/pam4_ti112_gap_pkg_20261216.from850353/PAM4_TI112_CML_GUPARK_ACCT1_TT_20261216" &&
     "$PAM4_B0PAIR_PACKAGE" == "$runs/pam4_ti112_b0pair_pkg_20261216.from850584/PAM4_TI112_CML_QLOAD_ACCT1_TT_20261216" &&
     "$PAM4_REAL_PACKAGE" == "$runs/pam4_ti112_real_pkg_20261216.from850851/PAM4_TI112_CML_RSHUNT_ACCT1_TT_20261216" &&
     "$PAM4_TG_PACKAGE" == "$runs/pam4_ti112_tg_pkg_20261216.from851236/PAM4_TI112_CML_TGONLY_ACCT1_TT_20261216" &&
     "$PAM4_CONTROL_REPORT" == "$control/study_report.json" &&
     "$PAM4_TG_COMPARISON" == "$control/paired_comparison.json" ]] || return 1
  local x
  for x in "$root" "$pkg" "$stage" "$support" "$PAM4_SWITCH_PACKAGE" "$PAM4_UNILATERAL_PACKAGE" "$PAM4_GAP_PACKAGE" "$PAM4_B0PAIR_PACKAGE" "$PAM4_REAL_PACKAGE" "$PAM4_TG_PACKAGE" "$control"; do
    [[ ! -L "$x" && "$(realpath -m -- "$x")" == "$x" ]] || return 1
  done
}
assert_readsplit_root || exit 1
test -f "$PAM4_RC_PACKAGE/SHA256SUMS.txt"
test -f "$PAM4_GRID_PACKAGE/grid_submit.py"
test -f "$PAM4_TI112_PACKAGE/ti_design.py"
test -f "$PAM4_TI112_PACKAGE/ti_run.py"
printf '%s  %s\n' 'a4953c36360b487e769d7ace47d2bce46a2bdf418751b02019652cfb61b02c13' "$support/SHA256SUMS.txt" '5b68886c39a53e787cadc18f1c802bcaa45ea335a36ac95fe1244d3b3ed18ae1' "$PAM4_SWITCH_PACKAGE/SHA256SUMS.txt" 'a95e3f713994360589dc727a52abbb1cec71b360f44df59f1767081553197db5' "$PAM4_CONTROL_REPORT" '5b66f85824e3b6c98d26142e84962084cee8e5550db56ba331f666ffd3004ad8' "$PAM4_TG_COMPARISON" | sha256sum -c -
(cd "$support" && sha256sum -c SHA256SUMS.txt)
(cd "$PAM4_SWITCH_PACKAGE" && sha256sum -c SHA256SUMS.txt)
printf '%s  %s\n' '0cd6e74acfa921937dda21e745ba9f1c0fd2f02da0a5303ba0cdb69087f70818' "$PAM4_UNILATERAL_PACKAGE/SHA256SUMS.txt" | sha256sum -c -
(cd "$PAM4_UNILATERAL_PACKAGE" && sha256sum -c SHA256SUMS.txt)
printf '%s  %s\n' '40544ddb20c5dbf2d35878393508be308377b05defe8d01c8b1d1b38c8c5c37d' "$PAM4_GAP_PACKAGE/SHA256SUMS.txt" | sha256sum -c -
(cd "$PAM4_GAP_PACKAGE" && sha256sum -c SHA256SUMS.txt)
printf '%s  %s\n' '939078af9caa552c0baa9226a4254bc49876a8fbd50d12a2b834991d7ef66ef4' "$PAM4_B0PAIR_PACKAGE/SHA256SUMS.txt" | sha256sum -c -
(cd "$PAM4_B0PAIR_PACKAGE" && sha256sum -c SHA256SUMS.txt)
printf '%s  %s\n' '983be1814d0421116b18fb69d4b4c4ebfac5d25ac16f4201885cbdecb86b4e89' "$PAM4_REAL_PACKAGE/SHA256SUMS.txt" | sha256sum -c -
(cd "$PAM4_REAL_PACKAGE" && sha256sum -c SHA256SUMS.txt)
printf '%s  %s\n' 'a4327ab06d53eb32affbaf759d2e62ec656c1d583d58a242c76b1a98d1282be4' "$PAM4_TG_PACKAGE/SHA256SUMS.txt" | sha256sum -c -
(cd "$PAM4_TG_PACKAGE" && sha256sum -c SHA256SUMS.txt)
cd "$upload"
sha256sum -c "$zip.sha256"
test "$(sha256sum "$zip" | cut -d' ' -f1)" = "$(awk 'NR==1 {print $1}' "$zip.sha256")"
mkdir -p -- "$stage"
if [[ ! -e "$pkg" ]]; then unzip -qn "$zip" "$name/*" -d "$stage"; fi
assert_readsplit_root || exit 1
test -z "$(find "$pkg" -type l -print -quit)"
unzip -p "$zip" "$name/SHA256SUMS.txt" | cmp - "$pkg/SHA256SUMS.txt"
(cd "$pkg" && sha256sum -c SHA256SUMS.txt)
cd "$pkg"
~~~

每次重新載入後都要核對本輪目錄。若提交意圖或收據衝突、原生檔案不齊、帳號或指紋不符，先停止該臂並回報，保留原始資料。接續[交接步驟](HANDOFF_zh_TW.md)。
