# TI112 第 0 路 TT｜READSPLIT 配對（SLIMBUF／BITFORK，2026-12-18）

這是 112 GS/s TI-ADC 整合目前路徑上**最新一個完整跑完、可核對的迭代**，作為本專案的代表性重現組：控制程式、輸入程式、案例設定與精簡結果都在這個資料夾。整個迭代史見 [ITERATION_HISTORY.md](../../ITERATION_HISTORY.md)。

## 代表的是什麼

| 項目 | 內容 |
|---|---|
| 階段 | 112 GS/s TI-ADC 整合，8 bank × 8 路，只做第 0 路（lane 0），TT 單一條件 |
| 製程與條件 | 28 nm、VDD 0.9 V、TT；輸入共模 0.756855 V、100 mVppd、1 LSB = 0.78125 mV；UI = 1/112 GHz，bank 週期 1/14 GHz，切片週期 1/1.75 GHz |
| 案例 | 每臂 6 案（0–5）：案 0／1／2 每側 2.5 fF、案 3／4／5 每側 5 fF，依序為 plateau／alternate／multilevel 三種歷史；每案 12 槽固定碼 [64,0,127,31,96,63,65,85,42,1,126,64] |
| 基準 | 857603（LOCALRESET）；再往上可逐案逆向核回 857240（TAPSHIFT）與 857044（CROSS44） |
| 第一臂 SLIMBUF（job 858001） | 只把 b0 的 X、Y→Qp、Qn 兩個反相器的 P 從 500 nm 改為 240 nm（N 240 nm、L 30 nm、Q 每側 1 fF 不變） |
| 第二臂 BITFORK（job 858007） | 在 SLIMBUF 上，只把 b0 成對 NOR 的資料腳由各自 Q 改接該側兩級反相後的解碼輸出 |
| 求解 | Spectre classic、`+mt=1`、每案 1 CPU／8 GiB／3 h（單次求解上限 9,000 s），時基 0.25 ps，停於 6.85075 ns |
| 判定 | 逐案原判：錯碼 ≤ 6/12、最大碼差 ≤ 1 LSB、原始位全部解出、比較器與暫存碼一致、交接差動（low 55 ps／main 65 ps）與共模、讀窗有效。三種歷史都通過才算診斷候選；含理想或診斷元件的組合不算硬體通過 |

為什麼選它：12/18 之後只有 12/21 的 LOADRETURN（PADISO／PADWIRE）已求解，但尚未回收與核對，不算完整迭代。READSPLIT 兩臂的逐位診斷已收集、指紋已核對、兩臂配對已用原程式產生，所以它是目前路徑上最新而且證據齊全的一輪。它仍是**診斷**：兩臂案 2 在 release_witness 被時間格拒絕（`multiple off-grid events`；Spectre 0 errors），列為缺案、不補判；`stage_frontend_pass` 與 `full_112gs_adc_pass` 都是 null。

## 結果

完整表格見 [results/SUMMARY.md](results/SUMMARY.md)。

| 臂 | 已核實案 | 原判 pass | 已決位 | 三處 b0 焦點（碼 31、127、42） | reader 判讀 |
|---|---|---|---|---|---|
| SLIMBUF 858001 | 0、1、3、4、5 | 2/5（案 0、4） | 414/420 | 內部解出但 Q 仍缺；另新增 3 處同類缺位 | `direction_changed`，排除「只縮小 P 就足夠」 |
| BITFORK 858007 | 0、1、3、4、5 | 5/5（案 5 錯碼 6/12，預算用盡） | 420/420 | 三處 Q 全部解出，內外同向，暫存與內部一致 | 兩臂間 60/60 槽 `reset_changed`，`fanout_decision = inconclusive` |

- BITFORK 每側 5 fF（案 3、4、5）三種歷史全過：252/252 位已決，36 槽比較與暫存全符，錯碼 5、5、6，最大碼差 1 LSB；在隔離輸出下 72 個孔徑最大誤差 0.77763 LSB。依原判列為**診斷候選**（含理想輸入驅動與代理負載），不是硬體通過。
- 案 5 的 12 碼全讀成偶數（6 個奇數目標各錯 1 碼），其餘四案各有 b0 = 1，不能據此斷言全域卡零。
- 兩臂 503.5 ps 的 |Δ(Y−X)| 約 74 µV，超過 7.8125 µV 歸因門檻，所以扇出與復位各自的貢獻分不開。

## 資料夾內容

| 路徑 | 內容 |
|---|---|
| `package/common/` | 兩臂完全相同的 31 個檔：設計說明 `DESIGN_zh_TW.md`、網表修補（`*_patch.py`）、刺激 `ff_input.py`、`history_metrics.py`、分析（`readsplit_read.py`、`release_witness.py`、`compare_study.py`、`bridge_direct.py`）、輸入紀錄（`history_vectors.json`、`prior_pins.json`、`bridge_direct.json`）、`study.sbatch`、單元測試 |
| `package/SLIMBUF/`、`package/BITFORK/` | 兩臂不同的 12 個檔：`AUTHORIZATION.json`（逐案參數與輸入指紋）、`DEPENDENCIES.md`、`HANDOFF_zh_TW.md`（執行、回收、判讀步驟）、`SHA256SUMS.txt`、`study_case.py`、`study_design.py`、`study_run.py`、`submit_study.py`、`control_evidence.json`、兩個測試 |
| `package/assemble_arm.sh` | 把 `common/` 和一臂的檔組回原始套件資料夾，並用該臂原始 `SHA256SUMS.txt` 逐檔核對 |
| `package/ECEN721_PAM4_TI112_READSPLIT_PAIR_TT_20261218.zip.sha256` | 原始交件 ZIP 的 SHA-256（ZIP 本身含網表產生所需的私有模型引用，不公開） |
| `results/pair_readsplit.json` | 兩臂逐槽配對（原始位元組，SHA-256 `3e780f1c3a7545387fe909adf080f3b65038a7427110376d314f4dcb8ff142d5`）；只有各讀點的純量，沒有波形陣列 |
| `results/case_budget.json` | 從兩份已核對的 `observations.json` 抽出的逐案原判預算與收據指紋 |
| `results/SUMMARY.md` | 逐案與焦點槽數據表 |
| `results/SHA256SUMS.txt` | 結果檔指紋 |

兩份 `observations.json`（各約 389 KB）、提交與受理收據、執行紀錄沒有放進來；它們的 SHA-256 記在 `case_budget.json`，原檔留在核准的位置。

## 重現步驟

先決條件（不在 Git 裡，必須留在核准的位置）：

1. 私有 28 nm 模型目錄，以 `PAM4_PDK_ROOT` 指向；`study_case.py` 透過上游 `model_preflight.verify_private_kit(..., "tt")` 核對。模型檔與網表（`*.scs`）一律不公開。
2. 上游套件鏈。這一包沿用前幾輪已核對的原生結果與程式，以環境變數指定，各自用 SHA-256 核對（見各臂 `DEPENDENCIES.md` 的 `printf ... | sha256sum -c -` 與 `assert_readsplit_root`）：
   - 程式來源：`PAM4_TI112_PACKAGE`（`PAM4_TI112_FRONTEND_FIX_TT_20261126`，提供 `ti_design.py`／`ti_run.py`）、`PAM4_GRID_PACKAGE`（`PAM4_TI112_LONG_TT_20261127`）、`PAM4_SKEW_PACKAGE`（`PAM4_TI112_SAMPLER_BALANCE_TT_20261127`）、`PAM4_RC_PACKAGE`（2026-11-28 的 RC_DEGEN 套件）。
   - 12/03–12/16 的修補鏈：`PAM4_FREEZE_PACKAGE`、`PAM4_TRACK_PACKAGE`、`PAM4_SCALE_PACKAGE`、`PAM4_MAIN_PACKAGE`、`PAM4_EARLY_PACKAGE`、`PAM4_ZERO_PACKAGE`、`PAM4_PRECHARGE_PACKAGE`、`PAM4_TRIM_PACKAGE`、`PAM4_UNMASK_PACKAGE`、`PAM4_CLEAR_PACKAGE`、`PAM4_RESTORE_PACKAGE`、`PAM4_MIDPOINT_PACKAGE`、`PAM4_RELEASE_PACKAGE`、`PAM4_CONDUCT_PACKAGE`、`PAM4_SWITCH_PACKAGE`、`PAM4_UNILATERAL_PACKAGE`、`PAM4_GAP_PACKAGE`、`PAM4_B0PAIR_PACKAGE`、`PAM4_REAL_PACKAGE`、`PAM4_TG_PACKAGE`。
   - 控制組：`PAM4_CONTROL_REPORT`（TGONLY 851236 的 `study_report.json`，SHA-256 `a95e3f71…`）與 `PAM4_TG_COMPARISON`（`paired_comparison.json`，`5b66f858…`）。
   - 輸入重建用的原生基準：857044、857240、857603（`AUTHORIZATION.json` 的 `*_base_array` 與 `*_base_pins` 逐案核對）。
3. Cadence IC 23.1 環境與 Spectre classic、Python 3.11、Slurm（`study.sbatch` 用 1 CPU／8 GiB／3 h）。

步驟（以第一臂為例；第二臂把 `SLIMBUF` 換成 `BITFORK`）：

```bash
bash package/assemble_arm.sh SLIMBUF "$WORK"          # 組回原始套件並逐檔核對指紋
export PAM4_PDK_ROOT=<私有模型目錄>
# 依 package/SLIMBUF/DEPENDENCIES.md 設定並核對所有 PAM4_*_PACKAGE、控制組與 root，
# 把其中的 "$HOME/ecen720_28nm/runs" 換成你自己放上游套件的目錄
pkg="$WORK/PAM4_TI112_CML_SLIMBUF_ACCT1_TT_20261218"; root=<新的空 run root>
cd "$pkg"
bash -n study.sbatch
python3.11 -B -m unittest discover -v                 # 完整套件 120 項（第二臂 119 項）
python3.11 -B study_run.py verify > /dev/null         # 由上游重建 6 案並核對 AUTHORIZATION 的 portable_sha256
python3.11 -B study_run.py approval-template --root "$root"   # 產生 approval.json，人工把 approved 改成 true
python3.11 -B submit_study.py --root "$root" --max-parallel 6 # 送出陣列 0–5
# 全部結束後（缺案只限時間格拒絕）：
python3.11 -B readsplit_read.py collect "$root" "$job" > observations.json
# 兩臂都收集後，用第一臂的 reader 配對：
python3.11 -B readsplit_read.py join SLIMBUF_obs.json <sha> BITFORK_obs.json <sha> > pair_readsplit.json
```

兩臂都沒有缺案時，`HANDOFF_zh_TW.md` 的「完整六案回收」再做 `study_run.py report`、`compare_study.py`、`bridge_direct.py`。

## 驗證紀錄

- 交件時（2026-12-18，Python 3.11.13）：兩臂 `sha256sum -c SHA256SUMS.txt` 0 項不符；上游相依核對 441 項 OK；單元測試 120/120 與 119/119 OK；`verify` 兩臂都重建 6 案；`AUTHORIZATION.json` 逐項 0 項不符。
- 回收時：兩份 `observations.json` 的 SHA-256 與原端一致（SLIMBUF `1cd73355…`、BITFORK `fb3ef5d4…`）；`join` 以原程式產生 `pair_readsplit.json`，`inputs_sha256` 與兩檔一致。
- 這次公開前（2026-12-29）：`assemble_arm.sh` 組回兩臂並通過原始 `SHA256SUMS.txt`；在沒有上游套件的機器上單元測試可獨立執行 49 項中的 37 項，其餘 12 項因缺少上游套件而無法載入（預期行為），所有 `.py` 都能剖析。沒有重新求解。
