# READSPLIT 配對結果（858001 SLIMBUF／858007 BITFORK）

只有診斷結果：`diagnostic_only = true`，`stage_frontend_pass` 與 `full_112gs_adc_pass` 都是 null。兩臂案 2 都在 release_witness 被時間格拒絕（`multiple off-grid events`，Spectre 0 errors 完成），列缺案，不補判、不重送；其餘 0、1、3、4、5 五案通過原完整性核對。因為有缺案，沒有做完整六案回收（report／paired_comparison／bridge_contrasts）。

## 逐案原判

前一批 = 857603 LOCALRESET：案 0、4 pass；案 1、3、5 各缺一碼 fail。

| 案 | 臂 | 原判 | 可讀比較碼 | 錯碼（比較／暫存） | 最大碼差（LSB） | 原始位解出 | 比較-暫存一致 | 剩餘預算（比較／暫存） | 857603 |
|---|---|---|---|---|---|---|---|---|---|
| 0 | SLIMBUF | pass | 12/12 | 5／5 | 1 | 84/84 | 12 | 1／1 | pass |
| 1 | SLIMBUF | fail | 10/12 | 4／5 | 1 | 82/84 | 10 | 缺碼不補／1 | fail |
| 3 | SLIMBUF | fail | 11/12 | 4／5 | 1 | 83/84 | 11 | 缺碼不補／1 | fail |
| 4 | SLIMBUF | pass | 12/12 | 5／5 | 1 | 84/84 | 12 | 1／1 | pass |
| 5 | SLIMBUF | fail | 9/12 | 4／4 | 1 | 81/84 | 9 | 缺碼不補／2 | fail |
| 0 | BITFORK | pass | 12/12 | 5／5 | 1 | 84/84 | 12 | 1／1 | pass |
| 1 | BITFORK | pass | 12/12 | 5／5 | 1 | 84/84 | 12 | 1／1 | fail |
| 3 | BITFORK | pass | 12/12 | 5／5 | 1 | 84/84 | 12 | 1／1 | fail |
| 4 | BITFORK | pass | 12/12 | 5／5 | 1 | 84/84 | 12 | 1／1 | pass |
| 5 | BITFORK | pass（預算用盡） | 12/12 | 6／6 | 1 | 84/84 | 12 | 0／0 | fail |
| 2 | 兩臂 | 缺案（時間格） | — | — | — | — | — | — | 缺案 |

所有已核實案的時脈邊緣、交接差動與共模、主時脈列、source_target 都 pass；SLIMBUF 案 1、3、5 只在 original_slice_code_gates（原始位解出、比較暫存一致、最大碼差、錯碼上限）失敗。逐案數字在 [case_budget.json](case_budget.json)。

## 三處 b0 焦點（基準 857603；M 單位 mV）

M(p,n) = max(min(180−p, n−720), min(p−720, 180−n))；M_X 用 (Y, X)，M_Q 用 (Qp, Qn)。

| 案／轉換 | 目標 | 前六位 | 857603 Q／int／M_Q／M_X／暫存 | SLIMBUF Q／int／M_Q／M_X／暫存 | SLIMBUF 判讀 | BITFORK Q／int／M_Q／M_X／暫存 | BITFORK 判讀 |
|---|---|---|---|---|---|---|---|
| 1／3 | 31 | 001111 | 缺／缺／−155.00／−81.53／30 | 缺／0／−41.98／+151.49／30 | output_missing | 0／0／+133.56／+170.78／30 | reset_changed |
| 3／2 | 127 | 111111 | 缺／缺／−58.20／−5.51／126 | 缺／0／−28.76／+153.83／126 | output_missing | 0／0／+134.61／+170.98／126 | reset_changed |
| 5／8 | 42 | 010101 | 缺／缺／−98.94／−34.39／43 | 缺／0／−98.96／+139.81／42 | output_missing（read_direction_kept false） | 0／0／+130.00／+170.09／42 | reset_changed（read_direction_kept false） |

- 503.5 ps 預充：三處兩臂 pre_min 902.3–904.5 mV（門檻 ≥ 720 mV）。504／509 ps 感測差（d_sense）各槽最大約 2.5×10⁻⁴ mV（門檻 ≤ 7.8125 µV）。
- 兩臂間 503.5 ps 的 |Δ(Y−X)| 約 74 µV，超過 7.8125 µV，所以 BITFORK 的改善不能單獨歸因於扇出。
- 552 ps 讀點 Y−X：857603 −386／−560／+492 mV；SLIMBUF −863／−867／−846 mV；BITFORK −889／−889／−888 mV。重播的 `read_direction_kept` 只在碼 42 為 false（+491.93 → −846.17 mV）。
- 案 5 轉換 8 碼 42 的 b4：兩臂都是 internal 0、Q 0，M_Q +54.26 mV、M_X +27.23 mV，暫存 42，與 857603 相同。

## 其他槽

- SLIMBUF 對 857603：60 槽中 preserved 54、output_missing 6；新增缺位 3（案／轉換 1/10、5/2、5/3），ΔM_Q 中位數 −31.76 mV。
- BITFORK 對 857603：60/60 槽 reset_changed，新缺位 0；三槽 b0 由 1 變 0（1/10 讀成 126 答對；5/2、5/3 讀成 126、30），ΔM_Q 中位數 −6.79 mV。
- BITFORK 對 SLIMBUF：翻轉 0，暫存不同 2 槽（5/2、5/3），ΔM_Q 中位數 +24.61 mV。
- 原過案 0、4 在兩臂都維持 pass。

## 結論

INCONCLUSIVE。BITFORK 讓三處 b0 的 Q 全部解出、5 個已核實案全過原判，但與 SLIMBUF 的復位狀態不同（60/60 reset_changed），扇出與復位分不開；SLIMBUF 排除「只縮小反相器 P 就足夠」。下一輪（2026-12-21 LOADRETURN：PADISO／PADWIRE，以 6.4 kΩ 汲極分流取代理想縮放輸出）已求解，尚未回收。
