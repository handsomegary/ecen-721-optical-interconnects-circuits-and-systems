Stage: SAR7 b0 等總負載實體 TT 對照（結果）— SAR7 TT 正式通過
Status: needs_user
Decision: PROCEED — case 3（b0 汲極 A/B = 8/2 aF，總 10 aF）完整 12 碼 TT 正式通過：錯 5/12（限 ≤6）、最大 1 LSB、84/84 判決、比較器/565 ps 暫存碼 12/12 一致、讀窗 12/12、共模 12/12
Summary: array 769731（0–4%5）5 案 COMPLETED 0:0（各約 6 分鐘）；winner case 3，conv8 43→42、conv10 127→126 回正且無新增錯碼，與 10:30 投影（5/12、max 1）完全一致；其餘四案未過。已寫 TT_PASSED。
Run paths: (第二帳號) run root ~/ecen720_28nm/runs/pam4_sar7_b0_balanced_tt_20261121.dhrAO6 ；package ~/ecen720_28nm/runs/pam4_sar7_b0_balanced_pkg_20261121.zd6vgn/PAM4_SAR7_B0_BALANCED_TT_20261121 ；OneDrive ECEN 720/outputs/PAM4_SAR7_B0_BALANCED_TT_20261121_RESULTS/
Commit: not committed (Commit allowed: no)
Needs user decision: yes: SAR7 TT 已通過，下一階段由使用者決定（另：第一帳號 763388_0–4 三日佇列最後一段仍在跑，約 13:50 結束，是否提前取消）

## 正式收據
- SUCCESS.json SHA-256 2eaa3f2a41e16d3426fe1aa7ba01a4889a04e8101355026f1d35269febc9a398：case_index 3，full_sha256 b1e9069c95dfaccf4b7b55ac02bd58614ed1a4f7a17ee8307a69acdc1bdd3b0a，control_full 21816c12…（769722）。
- case-3 phase_receipt.json SHA-256 = b1e9069c…（與 SUCCESS 綁定一致）；scoring.gate passed=true、full_tt_pass=true、failed_checks []。
- report：`fine_run.py report --root` rc0 → b0_balanced_report_20261121.json SHA-256 2b9922bbd63065bd8a06dfaed5ff0fe5dce5b52936f997e890b8da399669704d（107 KB）。approval SHA 23f321a7…。
- 送件時兩帳號皆無先前 winner（第一帳號 first-status = no_verified_winner）。

## 十二碼（conv0–11）
| | 碼 | 錯碼 | 最大誤差 | 判決 | gate |
|---|---|---|---|---|---|
| 期望 | 64 0 127 31 96 63 65 85 42 1 126 64 | | | | |
| 基準 769722 | 64 0 127 31 95 64 64 86 43 0 127 64 | 7 | 1 | 84/84 | 未過 |
| c0 5/5 | 與基準完全相同 | 7 | 1 | 84/84 | 未過（wrong_code_limit） |
| c1 6/4 | conv8 比較器碼未決（暫存 43），其餘同基準 | 6* | 1 | 83/84 | 未過（未決、cmp≠reg 11/12） |
| c2 4/6 | conv6、7 未決（暫存 64、87），其餘同基準 | 5* | 1 | 82/84 | 未過（未決、cmp≠reg 10/12；conv7 b0/前綴變動） |
| **c3 8/2** | **64 0 127 31 95 64 64 86 42 0 126 64** | **5** | **1** | **84/84** | **通過** |
| c4 2/8 | 64 0 127 31 95 64 65 87 43 0 127 65 | 7 | 2（conv7 87） | 84/84 | 未過（max、wrong） |

- c3：修好 conv8、conv10；新增錯碼 0；高六位 12/12 與基準相同；剩餘錯碼 conv4 −1、conv5 +1、conv6 −1、conv7 +1、conv9 −1（都守在 ±1）。
- c4：修好 conv6，新增 conv11（64→65），conv7 86→87（+2）。
- 中心 c0 對無新增負載基準：12 碼與高六位不變 → 等量 10 aF 共模負載本身不改判決。鏡像對：A 側多（c1、c3）往 conv8/10 下降方向；B 側多（c2、c4）往 conv6/7/11 上升方向，±1 aF 時出現未決（落在切換點附近），±3 aF 時判決完整。所有案高六位均未變（upper_six_changed 皆空），b0 解讀前提成立。

## RAW
- 套件於每相位量測後自行清理，5 案皆有 raw_cleanup_complete.json 與 retirement_receipt.json；run root 剩 2.6 MB，無 RAW。第二帳號 home 3.5G/50G。

## OneDrive 結果
`PAM4_SAR7_B0_BALANCED_TT_20261121_RESULTS/`：b0_balanced_report_20261121.json、SUCCESS.json、case3_{phase_receipt,measurements,paired_to_control,retirement_receipt,raw_cleanup_complete,run_status}.json、SHA256SUMS.txt（approval/submission 含帳號路徑，未放）。

## 其他
- TT_PASSED 已寫入任務資料夾，喚醒上限回到每 24 h 24 次。
- 依規則 TT 通過後的任何工作都需使用者決定；第一帳號 763388_0–4 未動（約 13:50 自然結束）。
