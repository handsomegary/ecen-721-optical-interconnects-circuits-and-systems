Stage: SAR7 b0 等總負載實體 TT 對照
ZIP: ECEN721_PAM4_SAR7_B0_BALANCED_TT_20261121.zip
SHA256: 1424f3f1b4483711d19f9cfbfccc0bad623c78ab15510d6f925578ba899b73ab
Guide: OneDrive ECEN 720/outputs/PAM4_SAR7_B0_BALANCED_TT_20261121/HANDOFF_zh_TW.md
Recommended: 先核對兩帳號是否已有正式 TT 通過收據；尚未通過才在第二帳號送出一個五案陣列，沿用原 12 碼門檻
Resources: 第二帳號 olympus-academic；0–4%5，每案 1 CPU、6 GiB、30 分鐘；solver 每案最多 900 秒，RAW 全批預留 900 MB 加收據空間
Commit allowed: no
Needs user decision: no

## 10:30 結果與設計決定

已核對保留量測摘要的 SHA-256（3a58eb73ea03570ba4987a9298dfc2ea894014a304a5c5875289ff82edc3b244），並用 36 筆觀測重算。基準在 pre/compare 的 held 與 sense 排序，均投影 conv8 的 43→42、conv10 的 127→126，其餘十碼維持原判決，可達 5/12、max 1。compare-held 兩個區間最近端點相差約 0.0067 LSB，無法由此得知真實偏移或電容量。正式基準仍錯 7/12。依 Bheemisetti 的 Sec. III-B／Fig. 6 與 Sec. IV／Fig. 12，使用逐位隔離的實體對照觀察比較前訊號及再生結果。[IEEE JSSC 原文](https://doi.org/10.1109/JSSC.2024.3449115)

## 送件與回報

1. 五案都只改 b0 兩個汲極，新增電容合計 10 aF。A/B 依案號 0–4 為 5/5、6/4、4/6、8/2、2/8 aF。中央案可判斷總負載效應，兩對鏡像可檢查局部不對稱。用已驗證的 769722 收據作無新增負載基準。
2. 依 guide 載入第二帳號原 transfer 環境，核對外部 ZIP、manifest `8536536f9d049baaf03e5f119ae344183709f9599f068d7534d344530f8de644`、Bash 語法、verify、unittest 和 approval。五個實體輸入的 SHA 均已固定，本機 19 項測試已通過。在第一帳號使用既有 first-status 流程，檢查兩帳號正式 winner。依 03:20 授權在第二帳號執行 `fine_submit.py --root` 送件一次；回報 array ID 與受理狀態。本包個別截止為 11/24 15:00 Chicago。
3. 完成後回傳每案實測碼、原始 gate、修好／新增錯碼、未決及高位前綴變動。比對中心與原基準、兩對鏡像，特別核對 conv8、10 是否回正，以及 conv4、5、7 有無突破 ±1 LSB。核對並保存量測輸出後清理該相位 RAW。依 guide 將 report JSON 及 SHA 放回 OneDrive 結果目錄。任一實體案正式通過即結束 SAR7 TT。
