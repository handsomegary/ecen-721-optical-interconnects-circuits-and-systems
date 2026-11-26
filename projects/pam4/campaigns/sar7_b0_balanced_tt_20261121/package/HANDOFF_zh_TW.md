# SAR7 最低位比較器的等總負載 TT 對照

10:30 的保留量測讓五個實體對照有明確的判讀目標。在原來十二個轉換中，conv8 是 42→43，conv10 是 126→127；兩者都只有 b0 多了 1。用比較前與比較當下的 held、sense 排序，可以用同一閾值讓兩筆同時回正，其餘十個碼與基準相同。該投影為錯 5/12、最大 1 LSB。實測基準仍是錯 7/12。這一包只以原始實體 TT 驗收判定成敗。

## 五個實體設計

在 b0 比較器原先測過的兩個對稱汲極各加一個電容，兩側總量一律 10 aF（0.010 fF）。中心及兩對鏡像使用相同刺激、元件尺寸、時脈及原讀點。A 對應前包 case 5 加負載時的側別；該側單獨加 50 aF 曾使十二個 b0 全為 0。B 對應前包 case 6，十二個 b0 全為 1。

| 案號 | A / B（aF） | 對照用途 |
|---|---:|---|
| 0 | 5 / 5 | 量新增共模負載本身的影響，也可成為正式通過案 |
| 1、2 | 6 / 4、4 / 6 | 各由中心轉移 1 aF，觀察最先翻轉的輸入與極性 |
| 3、4 | 8 / 2、2 / 8 | 各由中心轉移 3 aF，辨別更大的不平衡是否改善或破壞判決 |

上述幅度是有限的 TT 靈敏度對照。從基準 compare-held 的可分區間 [−0.272934, 1.101109) 到最佳投影區間 [1.107837, 1.760910)，兩區間最近端點相差 0.006728 LSB。基準的實際切換點在區間內仍未知。上一包粗換側時 compare-sense 的兩案平均差約 0.17 ADC-LSB；這是節點電壓變化，不能與閾值區間相除來換算電容。本包只評估指定的 28 nm、1.75 GS/s、100 mVppd、12 碼 TT 條件；電容解析度和失配容忍度需另外的實體證據。

Bheemisetti 等人的 3 nm、1.75 GS/s 原型將輸入積分與鎖存再生分開討論（Sec. III-B、Fig. 6），並以零差分和匹配共模校正各比較器，再量測輸出機率（Sec. IV、Fig. 12）。這裡借用逐位隔離比較器的方式。若兩案高六位與 held 相近、b0 隨鏡像干預改變，且原讀窗內的判決仍完整，便能定位局部負載對這組錯碼的貢獻。另將均衡中心對照既有無新增負載的基準，以區別總負載改變對時間的影響。[IEEE JSSC 原文，DOI 10.1109/JSSC.2024.3449115](https://doi.org/10.1109/JSSC.2024.3449115)

## 執行位置與驗證

先在第一帳號的既有環境執行 `pool_campaign.py first-status`，並在第二帳號檢查既有實體 TT 通過收據及佇列。任一帳號已正式通過即結案。第一帳號既有工作由原流程繼續管理，本包使用第二帳號。先核對外部 ZIP SHA 與同名 .sha256，再解壓至獨立 staging 目錄，從解壓後含 `fine_run.py` 的目錄執行下列指令。

```bash
runs="$HOME/ecen720_28nm/runs"
transfer_stage="$runs/pam4_sar7_transfer_pkg_20261121.R8cuNt"
source "$transfer_stage/env_transfer.sh"
export PAM4_SAR7_TRANSFER_PACKAGE="$transfer_stage/PAM4_SAR7_TRANSFER_DIAGNOSTIC_TT_20261121"
export PAM4_SAR7_TRANSFER_ROOT="$runs/pam4_sar7_transfer_tt_20261121.sg4sbB"
export PAM4_SAR7_B0_MARGIN_SUMMARY="$runs/pam4_sar7_b0_margin_20261121.BCSEb9/b0_margin_summary.json"
sha256sum -c SHA256SUMS.txt
bash -n fine.sbatch
python3.11 -B fine_run.py verify
python3.11 -B -m unittest discover -s . -p 'test_*.py' -v
run_root=$(mktemp -d "$runs/pam4_sar7_b0_balanced_tt_20261121.XXXXXX")
python3.11 -B fine_run.py approval-template --root "$run_root"
```

沿用 10:04 原本已驗證的執行環境。原 transfer manifest 是 `f6179ea3d38cfc04c17bd2099701184885ef5a5849c2c899581ddb411f868f95`。前次實體報告的 SHA 是 `d74e5a4e8b097863d354cff7946f692af65dd85e22f38c395cab02b81914ca53`，保留量測摘要是 `3a58eb73ea03570ba4987a9298dfc2ea894014a304a5c5875289ff82edc3b244`。保留原報告、基準完整收據及清理收據供核對。物理基準直接使用已精確重現的 769722，本批最多執行上述五個新設計。

依 03:20「直到 TT 通過」授權，核對 root、帳號、父案雜湊、五個實體輸入、資源和截止時間後，在本次 approval.json 僅將 approved 改為 true。送件前再次查兩帳號的正式 winner。提交一次：

```bash
python3.11 -B fine_submit.py --root "$run_root"
```

應取得單一 0–4%5 array 的工作 ID。每案 1 CPU、6 GiB、30 分鐘，單執行緒 solver 最長 900 秒。上批每相位 RAW 約 122 MB，此批按每案 180 MB 預留，五案共 900 MB，另留收據與日誌空間。若遇佇列容量限制，等容量足夠再依送件收據處理；若提交回應不明，先核對 Slurm 與既有收據，避免重送。此包個別工作到期為芝加哥 2026-11-24 15:00。

## 正式判定與回報

1. 每個設計跑完整 12 碼。沿用 84/84 原始比較器判決、20/80% rails、比較器與 565 ps 暫存碼 12/12 一致、最大絕對誤差 ≤1 LSB、錯碼 ≤6/12、12 個讀窗與 552/565 ps 共模條件。中心和任一鏡像皆有資格正式通過。若第一帳號先通過，在原環境用 `pool_campaign.py first-status --export "$proof"` 匯出並傳送成功收據，再用 `fine_run.py import-first-success --root "$run_root" --proof "$copied_proof"` 匯入；待已啟動的相位完成量測與清理。
2. 完成指定分析並核對原始收據後清理各自相位的 RAW。若分析或驗證失敗，保留未分析相位以便恢復。執行 `python3.11 -B fine_run.py report --root "$run_root"`，將結果存成獨立 JSON，回報該檔及正式收據的 SHA。請將可攜式報告放到 OneDrive ECEN 720/outputs/PAM4_SAR7_B0_BALANCED_TT_20261121_RESULTS/，供本機讀取。
3. 受理時回報 array ID、實際並行數、基準收據 SHA。完成時回報每案的完整門檻，列出實測十二碼、相對於無新增負載基準修好與新增的錯碼，以及高六位變動或未決的 conversion。特別核對 conv8、10 能否在不引入新錯碼時各下降一碼，及 conv4、5、7 能否守住最大誤差。分析中心對無新增負載、兩對鏡像對中心的變化；僅在相同實際前綴下解讀 b0。若有正式通過，回傳首個有效收據並結束 SAR7 TT；若全部未過，以實測結果說明排序是否保持、是否有特定位在原期限內未決，再由 Codex 決定後續。
