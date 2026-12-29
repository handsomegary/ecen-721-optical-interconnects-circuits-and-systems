# PAM4 迭代版本庫（archive）

Project #6 所有可辨識的 PAM4 實驗版本都在這裡：一個共用的內容定址原始碼庫、一份給程式讀的版本索引（`versions.json`）、一份給人讀的版本表（[VERSIONS.md](VERSIONS.md)），以及精簡結果紀錄。時間順序的工程敘述在 [../ITERATION_HISTORY.md](../ITERATION_HISTORY.md)。

- 版本 234 個，其中 208 個 canonical（複本、回收、重新分析都指向它們的 canonical 版本），設計／實驗版本 187 個。
- 去重後的原始碼與輸入物件 2182 個：1654 個存在 `source/<sha256>.<副檔名>`，528 個與 repo 既有 campaign 檔案完全相同，直接指向 `../campaigns/...`，不重複存放。精簡結果紀錄 120 份（`records/`）。
- 沒有任何可公開原始碼的版本 8 個；它們仍有 ID、狀態與缺口說明。
- 家族：C0/C1/C2 4、P/N deskew 47、SAR7 43、TI112 139、other PAM4 1。

## 怎麼用

在這個資料夾執行（Python 3.9 以上，不需要網路或私有檔）：

```sh
python control/archive.py verify                 # 驗證所有物件與紀錄的 SHA-256、版本參照、campaign 連結與孤兒檔
python control/archive.py timeline               # 依時間列出全部版本與 canonical 連結
python control/archive.py list --question T4     # 依設計問題、家族（--family）或種類（--kind）篩選
python control/archive.py show PAM4_TI112_CML_BITFORK_ACCT2_TT_20261218
python control/archive.py record PAM4_TI112_CML_BITFORK_ACCT2_TT_20261218
python control/archive.py materialize PAM4_TI112_CML_BITFORK_ACCT2_TT_20261218 ./bitfork
```

`materialize` 會把該版本的檔案以原始相對路徑寫到新資料夾；同一路徑有多個內容時，第一個用原檔名，其餘加 `.variantN`。

## 歷史案例精簡紀錄的重現方式

13 個早期版本（SAR7 1 個、TI112 12 個）的精簡紀錄由 `control/compact_historical.py` 依 `control/compact_historical_mapping.json` 從 14 份原始結果報告產生：只保留版本狀態、案例與硬體分組的判定欄位與純量量測，排除路徑、帳號、主機、job、雜湊、模型、網表與波形欄位；每份紀錄另記來源報告檔名與其 SHA-256。

```sh
python control/compact_historical.py --inputs <授權的結果資料夾> --mapping control/compact_historical_mapping.json --output <新資料夾>
```

產生的檔案應與 `records/` 中同名檔逐位元組相同，SHA-256 與 `versions.json` 的 `records` 一致（原始報告不在 repo）。

- 11 份案例報告共 854 個觀察案例（SAMPLER_BALANCE 216、ISO_RETRY 62 個重試案例、其餘 8 個版本各 72）。
- SWITCH_TIMING 仍是 blocked：紀錄裡的 144 列（variable 72、fixed 72）只是參考組，不是 SWITCH_TIMING 的實際結果。
- SAR7 CASE29 與 CROSS44 是保留資料的診斷紀錄，不是通過／失敗判定。

## 依設計問題分組

| 問題 | 版本數 | canonical | 有原始碼 | 有精簡紀錄 | 重點 |
|---|---|---|---|---|---|
| PN1 P/N skew compensation circuit, bias and code map | 47 | 36 | 43 | 10 | 補償電路、偏壓與碼表：AC 選型 → 低功耗 gm-tap driver → replica／native bias → SWITCH64 動態切換。各角落 AC、啟動與 kick 都過；native TG selector 損耗不過，改 gm-tap。 |
| PN2 P/N skew system validation (C0/C1/C2) | 5 | 5 | 5 | 0 | 系統驗證：C0 固定碼（兩個方向都減少錯誤）→ C1 seed 1001（P −125/−173、N −278/−224）→ C2 95/95（19/19 新 seed 兩輸出都改善，p = 1.9×10⁻⁶）。只有 TT。 |
| S1 SAR7 static accuracy (CDAC, reference, offset) | 10 | 9 | 8 | 2 | 靜態精度：CDAC 跨度 107/119 對 127 LSB → Vref trim（錯碼 10→7、max 7→2 LSB）→ CDAC 修正（6/12、max 2）→ offset 匹配負載（max 1、sum 6）。 |
| S2 SAR7 comparator front-end (CML sense, isolation) | 6 | 5 | 6 | 0 | 比較器前級：原生 r5 CML 感測增益 0.033，補上源極退化後 0.588；理想隔離使共模下垂 −110→−4 mV。 |
| S3 SAR7 1.75 GS/s timing, drive, decode, input history | 21 | 19 | 21 | 8 | 1.75 GS/s：CDAC 21 ps 未建立、b0 讀出翻轉、b1 未決；read-overlap、比較窗、b2 局部驅動、accept gap 都停在 7 錯／max 1 或 2 LSB。 |
| S4 SAR7 full 12-code TT validation | 6 | 6 | 6 | 1 | 完整 12 碼 TT：b0 比較器汲極 8/2 aF 等總負載組合通過，錯碼 5/12、max 1 LSB（769735）。 |
| T1 TI112 8x8 loaded front-end and CML handoff | 32 | 31 | 30 | 18 | 8×8 全負載前端：CML→SAR 交接增益約 0.4、共模 +80 mV；驅動、退化、分組、旁路、虛設、並聯、斜坡都 0 組通過（最佳約 12.6 LSB）。 |
| T2 TI112 primary sampler and secondary handoff | 26 | 24 | 26 | 18 | 主取樣與次級交接：常關交叉支路減少約 1 LSB 漂移；MAIN／LOW 開關各自的孔徑與共模效應；EARLY_OFF 消除讀出共模失敗。 |
| T3 TI112 SAR decisions in the interleaved context | 25 | 25 | 25 | 24 | SAR 判碼：b1／b2／b3 修正 0；ZERO_HISTORY、REFERENCE_SPAN、PRECHARGE、TRIM、UNMASK、CLEAR 各有新退步；RESTORE 首次有案通過全項；MIDPOINT 首次出現三歷史全過的家族。 |
| T4 TI112 lane-0 bank-0 sampler and b0 readout | 56 | 48 | 56 | 35 | 第 0 路 bank 0：UBARE／GUBARE 隔離、B0BIAS 6/6、COARSE 6/6、REGALLOC 6/6（診斷候選）；實體傳輸閘與實際回路都失敗；BITFORK 858007 5 fF 三歷史全過（診斷候選）；LOADRETURN 已求解待回收。 |

每一列的完整版本清單、狀態與結論在 [VERSIONS.md](VERSIONS.md)。

## 索引欄位（versions.json）

| 欄位 | 意義 |
|---|---|
| `kind` | design_or_experiment | repackaging_or_recovery | reanalysis_or_audit | smoke_or_setup | support |
| `canonical` | version id this entry is a copy, recovery or re-analysis of (itself when distinct) |
| `referenced_versions` | earlier versions named by this version's package (dependency evidence, not a strict parent claim) |
| `status` | execution state recorded when the version was handled (reported, needs_user, blocked, waiting_runs, unknown) |
| `decision` | PROCEED / STOP / INCONCLUSIVE line recorded with the result |
| `files` | original relative path -> content objects: source/<sha256>.<ext> in this archive, or ../campaigns/... when the identical file is already published in a repo campaign folder |
| `records` | compact result records (scalar metrics only) under records/ |
| `repo_campaign` | existing campaign folder in this repository with the published package and results |
| `ACCT1 / ACCT2` | first / second execution account (generic labels) |
| `TT` | typical corner; every TI112 result is TT only |
| `stage`、`jobs`、`decision` | 該版本執行時記錄的批次說明、Slurm job ID 與 PROCEED／STOP／INCONCLUSIVE 結論 |
| `evidence_gaps` | 已知缺口：沒有可公開原始碼、沒有結論紀錄、結果未回收、缺案或受阻 |
| `private_prerequisites` | 真正重跑模擬還需要的授權資產 |

## 判讀注意

- `referenced_versions` 是套件內提到的早期版本（相依與控制組的線索），不是嚴格的父節點宣告；確認過的父子與對照關係以各版本的 `DESIGN_zh_TW.md`、`HANDOFF_zh_TW.md`、`AUTHORIZATION.json`（`*_base_array`、`*_base_pins`、`control_*`）和 [ITERATION_HISTORY.md](../ITERATION_HISTORY.md) 為準。
- `status` 為 `unknown` 或 `evidence_gaps` 不是空的版本，表示結果不完整、受阻、沒有保存，或只在 repo 的 campaign 資料夾裡；不要把它們當成通過。
- TI112 的 `stage_frontend_pass`、`full_112gs_adc_pass` 至今都是 null；「三歷史全過」都只是含理想或診斷元件的診斷候選。
- 原始碼物件是公開用的版本：私有識別字已換成中性別名（例如 `nmos_lvt`、`pmos_lvt`、`pdk_toplevel.scs`、`<PDK_ROOT>`；模型分段名稱換成 `macro_mos_section`、`_res_bip_dio_section`），所以這裡的 SHA-256 是公開檔的雜湊；原始執行時的雜湊仍記在各版本自己的 `SHA256SUMS.txt`、`AUTHORIZATION.json` 裡，供有授權副本的人比對。

## 重跑需要的授權資產（不在 repo）

- 28 nm 私有模型套件，用 `PAM4_PDK_ROOT` 指定；網表（`*.scs`）由各版本的產生器在執行時產生，不公開。
- Cadence Spectre classic（IC 23.1 環境，`+mt=1`、`SPECTRE_DEFAULTS=-E`），Python 3.11，Slurm（每案 1 CPU；記憶體與時間依各版本 sbatch）。
- 各版本 `DEPENDENCIES.md` 列出的上游版本：用 `materialize` 還原到同一個父目錄，並把文件中的 `$HOME/ecen720_28nm/runs` 換成你的目錄。原生結果（study_report、paired_comparison、量測）不在 repo，需要授權副本。
- 沒有這些資產時仍可做的事：`verify`、`timeline`、`show`、`record`、`materialize`，以及不需要上游套件的單元測試。

## 沒有公開的內容

模型與 PDK、網表、批次 ZIP、RAW／PSF／SRF 與波形資料、原始 CSV／TXT、log、提交與受理收據、帳號與主機資訊、本機路徑，以及使用者提供的論文。
