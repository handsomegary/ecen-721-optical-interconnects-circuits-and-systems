Stage: 112 GS/s ADC 整合第一階段，8×8 有負載的 r5 取樣前端接實體 SAR7
ZIP: ECEN721_PAM4_TI112_FRONTEND_TT_20261121.zip
SHA256: 1a96735095fa513f2d1bb66ed06fe74dae6814beb2204b78dc64d1e51125b41d
Guide: OneDrive ECEN 720/outputs/PAM4_TI112_FRONTEND_TT_20261121/HANDOFF_zh_TW.md
Recommended: 依 DEPENDENCIES.md 在第二帳號載入 SAR7 成功收據與既有依賴，核對整包後使用 ti_submit.py 一次送出十二個實體測試案
Resources: 第二帳號 olympus-academic；0–5%6，每 lane 依序兩案、1 CPU／8 GiB／3 小時，單案 solver 最多 3,600 秒；RAW 每案最多 600 MiB，六案預留至少 3.52 GiB 另加收據與日誌
Commit allowed: no
Needs user decision: no

## 授權與設計

16:21 的授權指定進入 112 GS/s ADC 整合。沿用 11/16 計畫的 8×8 架構，凍結已通過的 case 3（陣列 769731 的元素 3、作業 769735，b0 8/2 aF）。本機已核對 SUCCESS.json、case-3 完整收據與原六項 TT gate。各 bank 的孔徑間隔 8.929 ps，同一 bank 每 71.429 ps 取樣，每顆 SAR 每 571.429 ps 取得一筆。樣本索引固定為 n=64q+8j+k。

本包有八個實體主取樣開關組、八個 r5 CML 緩衝器、一顆完整 SAR7 與 63 路切換開關／電容替代負載。四組源阻抗和保持電容各跑相同三種歷史。相同硬體三案皆須通過來源及交接電壓、孔徑邊緣與原十二碼驗收，才可列為本階段通過。guide 分別訂出八實體 SAR 的下一步和全 64 路最終驗收；目前此包的 full_112gs_adc_pass 為待測。Bheemisetti Fig. 2、13、14 分別對應階層取樣、單路線性度及單路 FFT；整體頻譜另對照 Pfaff 的 112 GS/s 雙頻量測。[Bheemisetti，IEEE JSSC](https://doi.org/10.1109/JSSC.2024.3449115) · [Pfaff，IEEE JSSC](https://doi.org/10.1109/JSSC.2024.3466092)

## 執行與回報

請依 guide 核對 ZIP、manifest `4817829448ea973d2d567100ac73dbe3cb93633151c83d83922d8f98ba6ab3d1`、十個檔案、Bash 語法、十二個輸入 SHA、verify、unittest 與 approval，再於新 run root 送件。22 項本機測試均通過。來源成功收據 `2eaa3f2a41e16d3426fe1aa7ba01a4889a04e8101355026f1d35269febc9a398`，完整收據 `b1e9069c95dfaccf4b7b55ac02bd58614ed1a4f7a17ee8307a69acdc1bdd3b0a`。第一帳號維持原有資源分配；本陣列僅使用第二帳號。個別批次截止 Chicago 11/28 15:00。

受理時回報陣列 ID。完成後回報按硬體及輸入歷史分組的門檻、各案原始碼和失敗點、主要實測誤差與清理收據，並依 guide 放回可攜 report。單顆 SAR 的 TT_PASSED 繼續作為已完成的來源證據。
