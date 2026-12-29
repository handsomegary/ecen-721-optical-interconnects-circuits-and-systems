# PAM4 Project #6 迭代史（2026-11-06 → 2026-12-21）

ECEN 721 Project #6：224 Gb/s PAM4 ADC-based receiver front-end（AFE + 7 bit 112 GS/s TI-ADC + ±0.5 UI 差動 P/N skew 補償）。28 nm、VDD 0.9 V、原理圖層級，Spectre classic `+mt=1`。這份文件按時間整理每一輪改了什麼、核對到哪些數字、做了什麼決定，以及還沒過的關卡。數字一律照該輪原門檻判讀，沒有為了評分擬合或放寬門檻。

- **全部版本的索引與共用原始碼庫**：[archive/](archive/)（[版本表](archive/VERSIONS.md)、機器可讀的 [versions.json](archive/versions.json)、離線驗證與還原工具 `archive/control/archive.py`）
- 代表性的重現組（控制、輸入、紀錄）：[campaigns/ti112_readsplit_pair_20261218](campaigns/ti112_readsplit_pair_20261218/)
- 較早的逐日工程筆記：[ENGINEERING_JOURNAL.md](ENGINEERING_JOURNAL.md)
- 「已公開」欄有連結的是本 repo 裡有完整套件與結果的批次；寫「本表」的批次，這裡的一列就是公開紀錄（原始套件與量測留在核准的位置）。

## 目前狀態（2026-12-29）

| 關卡 | 狀態 |
|---|---|
| AFE：56 GHz 最多 20 dB peaking | TT 達標（兩級 CTLE，56 GHz 相對低頻提升約 20–21.8 dB）；PVT 不在範圍內 |
| ±0.5 UI P/N skew 補償 | C0 固定碼、C1、C2 TT 配對都顯示補償在兩個方向改善；C2 19/19 新 seed 兩個輸出都改善（符號檢定 p = 1.9×10⁻⁶）。只有 TT |
| SAR7 單路 1.75 GS/s | **通過**：完整 12 碼 TT，錯碼 5/12、最大 1 LSB（job 769735） |
| 112 GS/s TI-ADC 整合 | **未通過**。`stage_frontend_pass`、`full_112gs_adc_pass` 都是 null。目前只做第 0 路 TT；最佳結果是含理想輸入驅動與代理負載的**診斷候選**（BITFORK 858007：5 fF 三種歷史全過），還沒有實體硬體組合通過 |
| 待回收 | 2026-12-21 LOADRETURN（PADISO 870302／PADWIRE 870304，以 6.4 kΩ 汲極分流取代理想縮放輸出）已求解，尚未回收與判讀 |

TI112 的通過判定（不可放寬）：每案錯碼 ≤ 6/12、最大碼差 ≤ 1 LSB、交接差動在 ±1 LSB 內（low 55 ps／main 65 ps）、未決位元 0、比較器缺值 0、讀窗與共模有效；同一家族三種歷史（plateau／alternate／multilevel）都過才列診斷候選；只有不含理想或診斷元件的組合能列為硬體通過。

## 1. 基準與重現（11/06–11/12）

| 日期 | 迭代 | 改動 | 核對結果 | 決定 |
|---|---|---|---|---|
| 11/06 | 224 Gb/s 前端工作流程 | 建立 baseline／candidate（次取樣支路每側 25 fF、TG 2 µm）與 2,432 符號刺激 | 前端可運作 | 作為基準 |
| 11/07–11/08 | 量化模型與新輸入驗證 | 7 bit ADC + FFE 對 raw FFE | 新資料 holdout：secondary raw 220→205、ADC+FFE 241→241 平手；30 對交叉 seed 全部記錄 | 不能宣稱 ADC 勝出，STOP |
| 11/10–11/11 | Olympus 歷史重現 | 原模型重播 R7 | 416 個無雜訊案逐位相同；有雜訊 20 seed 範圍記錄；最後 85 案重播完成 | 重現性確立 |

## 2. P/N skew 補償（11/12–11/18）

| 日期 | 迭代 | 改動 | 核對結果 | 決定 | 已公開 |
|---|---|---|---|---|---|
| 11/12–11/13 | PVT r1–r3、AC 稀疏掃描 | skew／AFE PVT 套件 | r3 AFE PVT 結果；SS/85 °C/0.81 V peaking 16.6 dB | 補償電路開發 | [pnskew_pvt](campaigns/pnskew_pvt_20261112/) |
| 11/13 | ACNEXT、selector、雙輸入對、細內插、實體 driver | 補償架構選型 | selector 與雙輸入對 TT；細內插與實體 driver 首批 | 轉低功耗 driver | [acnext](campaigns/pnskew_acnext_20261113/)、[selector](campaigns/pnskew_selector_20261113/)、[gmselect](campaigns/pnskew_gmselect_20261113/)、[gmfine](campaigns/pnskew_gmfine_20261113/) |
| 11/13 | 共源 driver、LP driver、LP_NEXT | 功耗與角落 | LP_NEXT 各角落功耗記錄 | 進偏壓設計 | [gmdrive](campaigns/pnskew_gmdrive_20261113/)、[gmdrive_lp](campaigns/pnskew_gmdrive_lp_20261113/)、[lp_next](campaigns/pnskew_lp_next_20261113/) |
| 11/13–11/14 | replica bias、native bias、REFTRIM、REFMIRROR | 偏壓產生 | replica bias 4.2 與 4.5 mA/leg 全角落過；native bias 首批 Iref 偏離；REFMIRROR 鏡像負載 OTA 過；整合後六個條件全過 | 偏壓定案 | [lp_bias](campaigns/pnskew_lp_bias_20261113/)、[reftrim](campaigns/pnskew_lp_reftrim_20261114/)、[refmirror](campaigns/pnskew_lp_refmirror_20261114/)、[integrate](campaigns/pnskew_lp_integrate_20261114/) |
| 11/14 | 診斷、延伸診斷、signoff、endpoint | 啟動、STB、kick、AC | 啟動與 kick 全角落過；replica 20 GHz 與有損線圈 AC 全角落過；endpoint／fine 兩個符號全角落覆蓋 | 進全域碼表 | [diag](campaigns/pnskew_lp_diag_20261114/)、[diagnext](campaigns/pnskew_lp_diagnext_20261114/)、[signoff](campaigns/pnskew_lp_signoff_20261114/)、[endpoint](campaigns/pnskew_lp_endpoint_20261114/) |
| 11/14 | GLOBAL、GMTAP 系列（coarse3、Fine16、Trim32、MIDBIAS、CENTER64、COMMON64） | 碼表與 gm-tap | native TG selector 損耗不過；COMMON64 三角落共用靜態碼表驗證（0–963） | 改 SWITCH64 | [global](campaigns/pnskew_lp_global_20261114/)、[gmtap](campaigns/pnskew_lp_gmtap_20261114/)、[gmtap16](campaigns/pnskew_lp_gmtap16_20261114/)、[gmtaptrim](campaigns/pnskew_lp_gmtaptrim_20261114/)、[gmtapmid](campaigns/pnskew_lp_gmtapmid_20261114/)、[gmtapc64](campaigns/pnskew_lp_gmtapc64_20261114/)、[gmtapcm64](campaigns/pnskew_lp_gmtapcm64_20261114/) |
| 11/14–11/15 | SWITCH64 | 動態切換 | 密集 AC 驗證、35/37 切換暫態回收、endpoint 84/86 收集 | ready_to_design_C0 | [gmtapsw64](campaigns/pnskew_lp_gmtapsw64_20261114/) |
| 11/15 | C0 固定碼與正式 C0 | 相位／碼選擇 | 補償在兩個方向都減少錯誤；正式窗重評分有固定 +0.36 殘差偏移；N-late +60 有幫助；P-late −60 配對 | 進 C1 | [c0review](campaigns/pnskew_lp_c0review_20261115/)、[c0fixed](campaigns/pnskew_lp_c0fixed_20261115/)、[c0formal](campaigns/pnskew_lp_c0formal_20261115/) |
| 11/16 | C1 TT seed 1001 | 雜訊配對 | 5/5 完成，配對差兩側改善（P −125/−173、N −278/−224），無削波 | 進 C2 | [c1](campaigns/c1_tt_noise_smoke_20261116/) |
| 11/18 | C2 TT 配對 | 95 案統計 | 95/95 完成、削波 0；N late +60 主要指標 7316→2042、P late −60 4482→1811；19/19 新 seed 兩輸出都改善 | TT 補償成立 | [c2](campaigns/c2_tt_paired_20261116/) |

## 3. SAR7 單路（11/15–11/21）

| 日期 | 迭代 | 改動 | 核對結果 | 決定 | 已公開 |
|---|---|---|---|---|---|
| 11/15 | slice 首案、42 ps、60/60 ps | 實體 7 bit SAR | 未決 0，但錯碼 10/12；比較器慢、CDAC 共模下垂 | STOP | [slice](campaigns/sar7_slice_20261115/)、[timing](campaigns/sar7_timing_20261115/)、[relaxed](campaigns/sar7_relaxed_20261115/) |
| 11/15 | 輸入隔離、CDAC 稽核、Vref trim | 找靜態誤差 | 隔離後共模 −110→−4 mV；CDAC 跨度 107/119 對 127 LSB；Vref trim 錯碼 10→7、max 7→2 LSB | 修 CDAC | [isolate](campaigns/sar7_isolate_20261115/)、[cdac_audit](campaigns/sar7_cdac_audit_20261115/)、[ref_trim](campaigns/sar7_ref_trim_20261115/) |
| 11/15 | 原生 r5 CML 感測、源極退化 | 前級 | 感測增益 0.033→0.588（補上 B0_RDEG） | STOP，回 CDAC | [cml_sense](campaigns/sar7_cml_sense_20261115/)、[cml_rdeg](campaigns/sar7_cml_rdeg_20261115/)、[rdeg_audit](campaigns/sar7_cml_rdeg_audit_20261115/) |
| 11/16 | CDAC 修正兩輪、offset 負載 | 跨度／比例、匹配 q 負載 | 9/12→6/12、max 2；offset pilot 達 max 1、sum 6 | 慢速目標達成 | [cdac_fix](campaigns/sar7_cdac_fix_20261116/)、[round2](campaigns/sar7_cdac_round2_audit_20261116/)、[offset](campaigns/sar7_offset_pilot_20261116/) |
| 11/16 | 1.75 GS/s 首案與稽核 | 固定時序 | CDAC 21 ps 未建立；試位步進落在比較之後（非 kickback） | 改驅動與解碼 | [fast](campaigns/sar7_fast_pilot_20261116/)、[fast_audit](campaigns/sar7_fast_timing_audit_20261116/) |
| 11/16 | 理想閘驅動、原生解碼、strong decode、q-buffer | 驅動／解碼 | 暫存 6/12、max 1；原生解碼 b0 在 550 ps 後翻轉；q-buffer 讓原始 q 解出但暫存碼不變 | STOP | [dac_drive](campaigns/sar7_dac_drive_pilot_20261116/)、[native_decode](campaigns/sar7_native_decode_pilot_20261116/)、[strong_decode](campaigns/sar7_strong_decode_pilot_20261116/)、[qbuffer](campaigns/sar7_qbuffer_pilot_20261116/)、[qbuffer_audit](campaigns/sar7_qbuffer_audit_20261116/) |
| 11/17 | refpath2、read-overlap、compare window、b2 局部驅動、accept gap | 時序借用 | 暫存都是 7 錯、max 1；未決 4→2→1，case 21 的 b2 Z 都在 b1 比較前但 conv8 b1 仍未決 | STOP | [refpath2](campaigns/sar7_refpath2_pilot_20261116/)、[read_overlap](campaigns/sar7_read_overlap_pilot_20261117/)、[collect_fix](campaigns/sar7_read_overlap_collect_fix_20261117/)、[compare_window](campaigns/sar7_compare_window_pilot_20261117/)、[b2_local](campaigns/sar7_b2_local_drive_pilot_20261117/)、[accept_gap](campaigns/sar7_accept_gap_pilot_20261117/) |
| 11/17 | 核心 sentinel、CML drive2 | 能力上限 | 控制 56/56、±1 LSB 14/14 在 44 ps 前正確；drive2 max 2 LSB | 回文獻 | [sentinels](campaigns/sar7_core_sentinels_20261117/)、[drive2](campaigns/sar7_cml_drive2_lease_fix_20261117/) |
| 11/18–11/21 | b1 局部診斷、三天 TT 佇列、完整 12 碼驗收 | 候選池 | b0 比較器汲極微調 8/2 aF 的等總負載組合 | **SAR7 TT 通過**：錯碼 5/12、max 1 LSB（769735） | [b0_balanced](campaigns/sar7_b0_balanced_tt_20261121/) |

## 4. 112 GS/s TI-ADC 整合（11/21–12/21）

### 4a. 8×8 全負載前端（11/21–12/02）

| 日期 | 迭代 | 改動 | 核對結果 | 決定 | 已公開 |
|---|---|---|---|---|---|
| 11/21 | 第一階段 | 8×8 有負載 r5 前端接實體 SAR7 | 時脈與來源過；CML→SAR 交接差動增益約 0.4、共模 +80 mV | STOP | [frontend](campaigns/ti112_frontend_tt_20261121/) |
| 11/26 | frontend_fix（788760） | 八個 bank 交接共模與差動修正 | 18/18 完成，6 組 0 過；交接差動誤差 13–94 LSB | STOP | 本表 |
| 11/27 | 減載、X4 驅動 | 次級負載 | 交接誤差大降，但 X4 使交替／多階保持端惡化 > 1 LSB | INCONCLUSIVE | 本表 |
| 11/27–11/28 | 長網格（兩帳號各 216 案） | 取樣開關 N/P 配比、全負載網格 | 72＋72 組 0 過；最佳交接差動約 12.6 LSB；少一條 N 支路在保持端較佳 | STOP | 本表 |
| 11/28–11/29 | 驅動與源極退化、輸出分組、RC 旁路、PMOS 虛設、差動並聯 | CML 驅動 | 全部 0/24；X10 驅動最差仍 22.5–28.1 LSB；分組變差 +7.3～+19.6 LSB；旁路 −2.62～+0.48 LSB；虛設只改善 1–5 LSB | 結束這些方向 | 本表 |
| 11/29–12/02 | 主取樣相位、關閉斜坡、輸出隔離／次級取樣孔徑、CML 汲極負載 | 時序與傳輸 | 關閉斜坡只改 −0.37～+0.10 LSB；理想緩衝零串阻時實體 CML 汲極在孔徑已有 −15～−22 LSB | 轉查 CML 傳輸／偏壓 | 本表 |

### 4b. 交接與 SAR 判碼分離（12/03–12/15）

| 日期 | 迭代 | 改動 | 核對結果 | 決定 |
|---|---|---|---|---|
| 12/03 | 主取樣關閉後差動穿透（CROSS） | 常關交叉支路 | 保持漂移反向減少約 1 LSB，交接誤差仍 19–26 LSB，0 組 | STOP |
| 12/08 | MAIN／LOW 開關配對、MAIN 輔助開關 | 次級取樣 | MAIN 單獨決定主板孔徑與判碼改善，也單獨造成讀出共模失敗；EARLY_OFF 消除 48 個共模失敗（判碼超差 112→48） | INCONCLUSIVE |
| 12/08–12/13 | b1 建立、b2 實體 Z 開關、b3 再生、b1 試位 | SAR 後段 | 持續超差槽修正 0；b1 延後 4 ps 只修 8/32 槽並新增 9 個超限 | 各方向收束 |
| 12/13 | ZERO_HISTORY、PULSE_HISTORY、REFERENCE_SPAN | 次級取樣歷史與參考跨度 | ZERO_HISTORY 讓暫存與比較器超差歸零、三歷史極差縮小，但 38／55／65 ps 誤差變大；REFERENCE_SPAN 解開原未決群但碼 42 出現新超差 | 0/48，STOP |
| 12/14 | PRECHARGE、TRIM、UNMASK | 比較器 | 焦點位朝預期方向，但碼 126 b0／碼 31 退步；UNMASK 失去全部原通過案（20→0） | STOP |
| 12/15 | CLEAR、RESTORE、MIDPOINT | 差動清除、參考 1.02 倍、b0 偏移點 | CLEAR 每案剛好 7 錯（碼 126 讀成 127）；RESTORE 首次有案通過全項（7/24、8/24）；**MIDPOINT 首次出現三歷史全過的家族**（19/24） | PROCEED |
| 12/15–12/16 | RELEASE、CONDUCT | 分離主取樣誤差與取樣後漂移 | 兩種來源都存在；BOOST（10 Ω 理想並聯）把 38 ps 最差 12.0→2.56 LSB；CROSS 把 55→65 ps 保持移動 2.745→0.021 LSB | PROCEED（診斷） |

### 4c. 第 0 路 bank 0 取樣開關與 b0 讀出（12/16–12/21）

每批兩臂各 6 案（2.5／5 fF × 三種歷史）。「案 2」在 12/17 以後多次被 release_witness 時間格拒絕，一律列缺案、不補判。

| 日期 | 迭代（job） | 改動 | 原判 | 重點 | 決定 |
|---|---|---|---|---|---|
| 12/16 | PARK／BARE | 主開關停放、移除 | 整體 0 組 | PARK 讓 plateau 兩案首次通過，動態 41 ps 保持變差 | PROCEED |
| 12/16 | UPARK／UBARE | CML 輸入單向隔離 | 動態 0/8 | UBARE 關斷後保持完全不動，41 ps 最差 12.7→1.71 LSB | PROCEED |
| 12/16 | GUPARK／GUBARE | 第 4 路重新導通與第 0 路關斷分開 | GUBARE 動態 2/8 | 41 ps 最差 1.71→0.551 LSB；暫存 > ±1 由 4→0 | PROCEED |
| 12/16 | QLOAD／B0BIAS（850851） | b0 讀點負載與偏移 | B0BIAS 6/6、QLOAD 4/6 | **B0BIAS 兩組列診斷候選**（各案錯碼 6/12，剛好在上限） | 診斷候選 |
| 12/16 | RSHUNT／RTRACK | 實體並聯／追蹤電阻取代理想 | 4/6、5/6 | 沒有六案全過 | INCONCLUSIVE |
| 12/16 | TGONLY／TGCROSS、TGPC、PONLY／PCROSS | 實體主取樣傳輸閘 | 0/6 | 主保持 0.6→4–14 LSB、保持共模 +28～+57 mV；只留 P 型時 38→41 ps 漂移大增 | 失敗 |
| 12/17 | NQUIET、HDLOW／HDCLK | 固定閘壓、保持端 N 補償 | 0/6 | 歷史相依未解 | STOP |
| 12/17 | FIR2／FIR4、BIT2／BIT20、CENTER／COARSE（856102） | 因果輸入前饋四抽頭、b2／b0／b5 | FIR4 2/6、BIT20 4/6、CENTER 5/6、**COARSE 6/6** | FIR4 後交接 144 個孔徑超限 0；COARSE 兩組列診斷候選 | 診斷候選 |
| 12/17 | RETURN／LIMIT、CAPLOAD／REGALLOC（856293） | 實際閘極回流、輸入擺幅、增益分配 | RETURN 0/6、LIMIT 2/6、CAPLOAD 1/6、**REGALLOC 6/6** | 回流與擺幅要分開看；REGALLOC 只在單向隔離下成立 | 診斷候選 |
| 12/17 | CAPX2／RETX2、DIAGX2／NEUTX2、GROUND44／CROSS44 | 固定負載、實際回路、對地／交叉中和 | 3/6、0/6、0/6、0/6、0/6、blocked | 1.2 fF 對地幾乎重現 RETX2；交叉只消去約 19% 晚段殘差；4.4 fF 交叉過補償 | 失敗 |
| 12/17 | DCMATCH／TAPSHIFT（857234／857240） | 受限擺幅下相鄰符號誤差 | 1/5、2/5 | TAPSHIFT 交接超限 28/120→0/120，但 b0／b4 首缺；5 fF 動態 RMS 0.7235→0.3348 LSB | 轉查再生與輸出 |
| 12/17 | LOOPPAIR／NORFORK（857403／857409） | 雙份 b0 交叉 P、b4 NOR 移到解碼端 | 0/5、0/5 | 移載恢復碼 42 的 b4；原過案 0、4 退步 | STOP |
| 12/18 | DECODETAP／LOCALRESET（857597／857603） | 單份交叉 P＋b4 移載、去掉 X/Y 等化 | 2/5、2/5 | b4 恢復；b0 三處（碼 31、127、42）仍缺，60 槽復位全變 | STOP |
| 12/18 | **SLIMBUF／BITFORK（858001／858007）** | b0 反相器 P 500→240 nm；b0 NOR 改接解碼輸出 | 2/5、**5/5** | BITFORK 5 fF 三歷史全過：252/252 位、錯碼 5／5／6、72 孔徑最大 0.77763 LSB；兩臂間 60/60 槽 reset_changed，扇出與復位分不開 | 診斷候選，INCONCLUSIVE（[重現組](campaigns/ti112_readsplit_pair_20261218/)） |
| 12/21 | PADISO／PADWIRE（870302／870304） | 以 6.4 kΩ 汲極分流取代理想縮放輸出；隔離緩衝或直接次級負載 | 已求解，待回收 | — | 待判讀 |

## 從迭代學到的機制

- 112 GS/s 的主要誤差在第 0 bank 的取樣開關：38 ps 主保持誤差，加上釋放後 38→55 ps 的保持漂移；誤差可由前一個 UI 與本槽的碼差預測（記憶效應）。
- 導通不足與關斷後耦合是兩個獨立來源（BOOST 與 CROSS 分別只解一個）；早期差異以等效負載為主，41 ps 以後還有晚段回耦。
- 交接修好之後，限制移到 SAR 讀出：b0 的再生與輸出、b4 的 NOR 扇出。b0 在 504 ps 已決 0 與 1 的感測差動範圍重疊，單一門檻分不開。
- 實體互補傳輸閘、只用 P 型主開關、固定閘壓、峰化、單純換 CDAC 參考都試過，沒有通過；不要在沒有新證據時重提。

## 未完成的關卡

1. 回收並判讀 LOADRETURN（870302／870304），判斷隔離與直連次級負載下 6.4 kΩ 實體分流能不能保住 BITFORK 的三歷史全過。
2. 去掉理想輸入驅動與 63 個代理切片，換成實體電路後重新照原判驗收；之前都只算診斷候選。
3. 案 2 時間格拒絕的來源仍未定（857044、857234、857240 在轉換 2、9 的同一索引同向偏移），目前不補判、不重送。
4. 第 0 路之外的 7 路與整機 112 GS/s 測試還沒做；C1／C2 長測與非 TT 條件需要另外同意。

## 參考文獻

- Bheemisetti 等，IEEE JSSC 2024，DOI 10.1109/JSSC.2024.3449115（圖 2、3、6–8、12–14；第 II-A、III-A、III-B 節）
- Razavi，IEEE SSCM 2015，DOI 10.1109/MSSC.2015.2449714；IEEE SSCM 2020，DOI 10.1109/MSSC.2020.3036143
- Heydari，ISQED 2003，DOI 10.1109/ISQED.2003.1194748（圖 1(a)、5、11，式 (11)）
- Momtaz、Green，IEEE JSSC 2010，DOI 10.1109/JSSC.2009.2039268（圖 1、13、19–21）
