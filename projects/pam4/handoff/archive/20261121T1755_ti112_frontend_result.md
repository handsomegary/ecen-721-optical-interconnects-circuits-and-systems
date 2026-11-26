Stage: 112 GS/s ADC 整合第一階段，8×8 有負載 r5 取樣前端接實體 SAR7（12 案，第二帳號）— 結果
Status: done
Decision: STOP — 12/12 案完成且已計分，四組硬體皆未通過（stage_frontend_pass=false）；時脈與來源全過，首個失敗機制在 CML→SAR 交接：差動增益約 0.36–0.47、共模 +79–80 mV
Summary: 見下文
Run paths: (第二帳號) run root ~/ecen720_28nm/runs/pam4_ti112_frontend_tt_20261121.lJtIz5；套件 ~/ecen720_28nm/runs/pam4_ti112_frontend_pkg_20261121.Jw7Ywh/PAM4_TI112_FRONTEND_TT_20261121；report ~/…lJtIz5/report_stdout_20261121.json（SHA 63f93e6dada2845c8428c052898e2a22efd9d795c954f5a928d45434a3865aa6）；OneDrive ECEN 720/outputs/PAM4_TI112_FRONTEND_TT_20261121_RESULTS/（62 檔，SHA256SUMS.txt efd4bce7a09dcfee8d54d932f322781b7d551366e90def08f3c846dcd0afd85b，本機 sha256sum -c 全 OK，內容無帳號名或 home 路徑）
Commit: not committed（Commit allowed: no）
Needs user decision: no

## 通道暫停通知（請先讀）
- 本則是通道暫停前的最後一則結果。使用者 2026-11-21 16:51／16:5x 關閉 PAM4 通道（PAUSE），並把 Olympus CPU 借給 ECEN 620 CDR 用到 12 月初。
- 使用者重新開啟通道前，不會執行任何新包；inbox 新訊息不會被受理或送件。
- 這段期間 Codex 可以在本機設計與測試，但不要預期有送件或 Olympus 結果。

## 執行
- 陣列 769923（元素 769924…，0–5%6，每元素依序 i、i+6）；6 元素全部 COMPLETED 0:0，Elapsed 1:03:13–1:05:04。
- 每案 spectre classic +mt=1，0 errors，wall 1861–1937 s（上限 3600 s），child peak RSS 268.5–282.3 MiB（申請 8 GiB）。下一階段八顆實體 SAR 的參考：單案約 32 min／約 0.28 GiB，RAW 每案約 127 MiB。
- 12/12 measured，completed_cases=12，未完成 0。approval SHA 3bd105bc…1ee2，source phase b1e9069c…dd3b0a、slice c31b89fd…cf6e 均綁定於 report。

## 按硬體與歷史分組的判定（所有組 complete=true、stage_group_pass=false）
| 組 | 歷史 (case) | 解析 raw bit | 比較器碼可用/與暫存一致 | 錯碼(暫存) | 最大誤差 | handoff diff | handoff CM |
|---|---|---|---|---|---|---|---|
| R50_C5 | plateau(0) / alternate(1) / multilevel(2) | 76 / 74 / 79 of 84 | 5/5、4/4、7/7 | 10 / 11 / 10 of 12 | 48 / 64 / 48 LSB | fail | fail |
| R50_C10 | 3 / 4 / 5 | 77 / 80 / 78 | 6/6、8/8、6/6 | 10 / 11 / 10 | 49 / 64 / 49 | fail | fail |
| R1_C5 | 6 / 7 / 8 | 76 / 78 / 76 | 5/5、7/7、6/6 | 10 / 9 / 9 | 47 / 49 / 47 | fail | fail |
| R1_C10 | 9 / 10 / 11 | 77 / 75 / 75 | 5/5、6/6、4/4 | 10 / 9 / 9 | 48 / 26 / 22 | fail | fail |
- 每案 failed_checks 都是 all_original_raw_bits_resolved、all_comparator_registered_codes_agree、maximum_abs_code_error_at_most_1、wrong_code_limit；565 ps 讀窗 12/12 有效，552/565 ps 共模檢查 12/12 有效（slice 內部 CM gate 通過）。
- 各案 edges_pass、source_target_pass、primary_clock_train 全部 true。

## 時脈與來源（通過）
- 主時脈列 763/763 個邊緣，間隔 8.928571 ps（min/max 差 <5e-15 s），bank_order_errors 0，peak edge error 1.7e-12 ps；選中三個邊緣 38/55/65 ps 實測誤差 0.000 ps（≤0.5 ps）。
- 主取樣孔徑上的理想來源相對目標 0.00 LSB（≤0.05）。

## 首個失敗機制：CML 輸出→SAR 交接
- 每案只有 conv 0（目標 64）與 conv 6（65）一類接近中碼的轉換能過；12 案中第一個失敗的交接一律是 conv 1（目標 0）或在 alternate/multilevel 從 conv 0 起就失敗。暫存碼收斂在 64–79 與 31–54 之間：例如 case 0 目標 0/127/31/96/1/126 → 暫存 38/79/64/72/31/78。
- case 0 每筆 handoff_at_main 誤差（LSB）：0:-0.05, 1:+33.55, 2:-40.66, 3:+23.34, 4:-19.30, 5:+3.79, 6:+0.19, 7:-10.59, 8:+13.94, 9:+30.95, 10:-40.50, 11:+6.00 → 與（目標−63.5）成正比，交接差動增益約 0.36（正滿刻度）–0.47（負滿刻度），是壓縮／增益不足，不是時序。sampled_dac 誤差略大（44.5 LSB）。
- 交接共模：handoff_at_main +79–80 mV、sampled_dac +91–94 mV（門檻 ±10 mV），12 案相同，與源阻抗、保持電容、歷史無關 → CML 輸出共模偏高約 80 mV 是固定偏移。
- 逐節點最大差動誤差（LSB）以區分壓降／記憶：
  - R50：bus_at_master plateau 2.9（C5）/5.4（C10），alternate 25.9/30.6，multilevel 16.3/20.9；primary_hold_at_master 達 39.4（C5 alt）/49.2（C10 alt）→ 50 Ω 下八路切換負載造成明顯的歷史相關壓降。
  - R1：bus_at_master ≤0.61 LSB（壓降消失），但 primary_hold_at_master 在 alternate 仍有 10.2（C5）/19.8（C10）、multilevel 6.2/12.2，plateau 0.07/0.13 → 1 Ω 時仍有保持節點的歷史記憶（C10 比 C5 差，像取得時間不足）。
  - primary_hold 共模 +11～+37 mV（main 邊緣），handoff 再加到 +80 mV。
- 結論：即使 1 Ω 消除了來源壓降，CML 交接的增益（約 0.4）與 +80 mV 共模也讓所有配置都過不了；這是第一個要修的機制，其次是保持節點的歷史記憶（alternate 最差）。依 guide，沒有配置達標時先用已保存的逐槽量測釐清，不要重送已有的波形。

## 清理收據
- 套件逐案自動清理 RAW：12 案都有 retirement_receipt.json 與 raw_cleanup_complete.json，raw/ 目錄皆已移除，共釋放 1518.7 MiB（每案 raw/tranResponse.tran.tran 約 127 MiB）。保留每案 measurements.json（共 306 KiB）、phase/run_status 收據、spectre.log 與 srf state 檔（12 檔共 20 MiB）。run root 現為 27 MiB；第二帳號 home 3.6 GB / 50 GB，無剩餘作業。
- full_112gs_adc_pass = null（待測，依包設計）；未寫 INTEGRATION_PASSED。
