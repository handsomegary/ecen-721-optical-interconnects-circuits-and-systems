# 第二帳號的相依與固定目錄

在本帳號私有上傳目錄核對本輪 ZIP、旁檔與交接指紋。使用 852260 已核對的本帳號原生結果和前一輪的共用來源。兩帳號無須交叉存取。僅執行本帳號的新臂。已存在的目錄只核對，不能覆寫。

~~~bash
umask 077
resetlink_upload=$(pwd -P)
source "$HOME/ecen720_28nm/runs/incoming_handoff_target_20261204/session_env.sh" || exit 1
set -e -o pipefail
upload="$resetlink_upload"
runs="$HOME/ecen720_28nm/runs"
prior="$runs/pam4_ti112_switch_pkg_20261216.from849453"
support="$prior/PAM4_TI112_SWITCH_SUPPORT_20261216"
export PAM4_SWITCH_PACKAGE="$prior/PAM4_TI112_CML_BARE_ACCT2_TT_20261216"
export PAM4_UNILATERAL_PACKAGE="$runs/pam4_ti112_unilateral_pkg_20261216.from850223/PAM4_TI112_CML_UBARE_ACCT2_TT_20261216"
export PAM4_GAP_PACKAGE="$runs/pam4_ti112_gap_pkg_20261216.from850362/PAM4_TI112_CML_GUBARE_ACCT2_TT_20261216"
export PAM4_B0PAIR_PACKAGE="$runs/pam4_ti112_b0pair_pkg_20261216.from850589/PAM4_TI112_CML_B0BIAS_ACCT2_TT_20261216"
export PAM4_REAL_PACKAGE="$runs/pam4_ti112_real_pkg_20261216.from850853/PAM4_TI112_CML_RTRACK_ACCT2_TT_20261216"
export PAM4_TG_PACKAGE="$runs/pam4_ti112_tg_pkg_20261216.from851242/PAM4_TI112_CML_TGCROSS_ACCT2_TT_20261216"
control="$runs/pam4_ti112_cml_tgcross_acct2_tt_20261216.from851242"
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
stage="$runs/pam4_ti112_resetlink_pkg_20261217.from852260"
name="PAM4_TI112_CML_LOCALRESET_ACCT2_TT_20261217"
zip="ECEN721_PAM4_TI112_RESETLINK_PAIR_TT_20261217.zip"
pkg="$stage/$name"
root="$runs/pam4_ti112_cml_localreset_acct2_tt_20261217.from852260"
assert_resetlink_root() {
  [[ "$runs" == "$HOME/ecen720_28nm/runs" &&
     "$stage" == "$runs/pam4_ti112_resetlink_pkg_20261217.from852260" &&
     "$pkg" == "$stage/PAM4_TI112_CML_LOCALRESET_ACCT2_TT_20261217" && "$root" == "$runs/pam4_ti112_cml_localreset_acct2_tt_20261217.from852260" &&
     "$control" == "$runs/pam4_ti112_cml_tgcross_acct2_tt_20261216.from851242" &&
     "$support" == "$runs/pam4_ti112_switch_pkg_20261216.from849453/PAM4_TI112_SWITCH_SUPPORT_20261216" &&
     "$PAM4_SWITCH_PACKAGE" == "$runs/pam4_ti112_switch_pkg_20261216.from849453/PAM4_TI112_CML_BARE_ACCT2_TT_20261216" &&
     "$PAM4_UNILATERAL_PACKAGE" == "$runs/pam4_ti112_unilateral_pkg_20261216.from850223/PAM4_TI112_CML_UBARE_ACCT2_TT_20261216" &&
     "$PAM4_GAP_PACKAGE" == "$runs/pam4_ti112_gap_pkg_20261216.from850362/PAM4_TI112_CML_GUBARE_ACCT2_TT_20261216" &&
     "$PAM4_B0PAIR_PACKAGE" == "$runs/pam4_ti112_b0pair_pkg_20261216.from850589/PAM4_TI112_CML_B0BIAS_ACCT2_TT_20261216" &&
     "$PAM4_REAL_PACKAGE" == "$runs/pam4_ti112_real_pkg_20261216.from850853/PAM4_TI112_CML_RTRACK_ACCT2_TT_20261216" &&
     "$PAM4_TG_PACKAGE" == "$runs/pam4_ti112_tg_pkg_20261216.from851242/PAM4_TI112_CML_TGCROSS_ACCT2_TT_20261216" &&
     "$PAM4_CONTROL_REPORT" == "$control/study_report.json" &&
     "$PAM4_TG_COMPARISON" == "$control/paired_comparison.json" ]] || return 1
  local x
  for x in "$root" "$pkg" "$stage" "$support" "$PAM4_SWITCH_PACKAGE" "$PAM4_UNILATERAL_PACKAGE" "$PAM4_GAP_PACKAGE" "$PAM4_B0PAIR_PACKAGE" "$PAM4_REAL_PACKAGE" "$PAM4_TG_PACKAGE" "$control"; do
    [[ ! -L "$x" && "$(realpath -m -- "$x")" == "$x" ]] || return 1
  done
}
assert_resetlink_root || exit 1
test -f "$PAM4_RC_PACKAGE/SHA256SUMS.txt"
test -f "$PAM4_GRID_PACKAGE/grid_submit.py"
test -f "$PAM4_TI112_PACKAGE/ti_design.py"
test -f "$PAM4_SKEW_PACKAGE/skew_submit.py"
printf '%s  %s\n' 'a4953c36360b487e769d7ace47d2bce46a2bdf418751b02019652cfb61b02c13' "$support/SHA256SUMS.txt" 'bcdbe8237a104c9ee171680790dcca0fe1012577582301acce1e5721c40f3217' "$PAM4_SWITCH_PACKAGE/SHA256SUMS.txt" '3a0cebd9f310b6aac952ceaa1f89038061d552164317d8d400c568b4ff909f5f' "$PAM4_CONTROL_REPORT" '0a2ac5ca90e9e7fb3127663a59ee3d2ff26ca9eb8af9c2f88c6180f2f1a39bec' "$PAM4_TG_COMPARISON" | sha256sum -c -
(cd "$support" && sha256sum -c SHA256SUMS.txt)
(cd "$PAM4_SWITCH_PACKAGE" && sha256sum -c SHA256SUMS.txt)
printf '%s  %s\n' '169f30e92ec51b21621f11a48e4189d1e247ede52f6eb74c732ef795ac35d0bb' "$PAM4_UNILATERAL_PACKAGE/SHA256SUMS.txt" | sha256sum -c -
(cd "$PAM4_UNILATERAL_PACKAGE" && sha256sum -c SHA256SUMS.txt)
printf '%s  %s\n' 'bfa58e113240dde678acca66c8c37597c5f5eb50801c4949ce1d4362844a89dc' "$PAM4_GAP_PACKAGE/SHA256SUMS.txt" | sha256sum -c -
(cd "$PAM4_GAP_PACKAGE" && sha256sum -c SHA256SUMS.txt)
printf '%s  %s\n' 'ad50a6468f43ab78af27b69d9f50357f1cf8f87385ec87f504f5aa1b4ed71cd9' "$PAM4_B0PAIR_PACKAGE/SHA256SUMS.txt" | sha256sum -c -
(cd "$PAM4_B0PAIR_PACKAGE" && sha256sum -c SHA256SUMS.txt)
printf '%s  %s\n' 'c8d60a459246cb6efb17902e82e2b890927aed43f194c540557e87509165efa2' "$PAM4_REAL_PACKAGE/SHA256SUMS.txt" | sha256sum -c -
(cd "$PAM4_REAL_PACKAGE" && sha256sum -c SHA256SUMS.txt)
printf '%s  %s\n' '541849f989f2077ce42239c67639f05ba9b2e692075cc810c96afedd5b72d3e8' "$PAM4_TG_PACKAGE/SHA256SUMS.txt" | sha256sum -c -
(cd "$PAM4_TG_PACKAGE" && sha256sum -c SHA256SUMS.txt)
cd "$upload"
sha256sum -c "$zip.sha256"
test "$(sha256sum "$zip" | cut -d' ' -f1)" = "$(awk 'NR==1 {print $1}' "$zip.sha256")"
mkdir -p -- "$stage"
if [[ ! -e "$pkg" ]]; then unzip -qn "$zip" "$name/*" -d "$stage"; fi
assert_resetlink_root || exit 1
test -z "$(find "$pkg" -type l -print -quit)"
unzip -p "$zip" "$name/SHA256SUMS.txt" | cmp - "$pkg/SHA256SUMS.txt"
(cd "$pkg" && sha256sum -c SHA256SUMS.txt)
cd "$pkg"
~~~

每次重新載入後都要核對本輪目錄。若提交意圖或收據衝突、原生檔案不齊、帳號或指紋不符，先停止該臂並回報，保留原始資料。接續[交接步驟](HANDOFF_zh_TW.md)。
