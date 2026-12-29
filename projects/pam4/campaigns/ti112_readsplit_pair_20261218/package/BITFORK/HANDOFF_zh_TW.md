# 第二臂 BITFORK｜第 0 路 TT

先讀 [設計與事先判準](DESIGN_zh_TW.md)。只做本臂六案。由 857240 還原 857603，保留單份交叉 P、b4 成對移載與兩側獨立預充，b0 不接 X、Y 間等化。只縮小 b0 輸出反相器的 P，成對 NOR 接同側兩級解碼輸出。原四抽頭 [0.8772218133768814, -0.07197928136351546, -0.016046249771764883, 0.0038607646801859705]，b5、b2、b1、b0 的 P/Q 維持 1/9、6/4、4/6、8.3/1.7 aF。舊案 2 全數排除，不重讀或重送。

## 路徑與權限

本帳號只在 ~/ecen720_28nm/runs/incoming_readsplit_pair_20261218/ 核對本輪 ZIP 與旁檔。從該目錄依 [相依環境](DEPENDENCIES.md) 的指令順序載入及核對。不得跨帳號取檔。原生控制指紋與同槽直接對照指紋分開。先查 857597、857603 終止狀態。兩者案 2 未核實，舊資料一概不動。先核對受理紀錄，已送過就用原編號。若額滿依現行排程排隊，不更動其他作業。

確認 cross44_base_array=857044、cross44_base_pins 六案全符，tapshift_base_array=857240、tapshift_base_pins 六案全符，localreset_base_array=857603、localreset_base_pins 六案全符，prior_input_count=3765，b0_buffer_p_nm=240、b0_buffer_n_nm=240、b0_nor_source=decode，b0_cross_p_units_per_side=1、b4_nor_source=decode、b0_xy_equalizer_units=0，history_vectors.json 指紋一致。matched_1p2_array=856804 僅作原生歷史重建的驗證。兩臂最後皆回到同一交叉回路。只執行 BITFORK。前批已終止，案 2 仍 blocked，不掛相依、不改舊檔。兩臂分開核對與提交，無須等待另一臂跑完。若已有提交指紋、意圖或同名工作，先核對，禁止重複送出。禁止調升時間例外數。

## 驗證與提交

~~~bash
assert_readsplit_root || exit 1
cd "$pkg"
bash -n study.sbatch
python3.11 -B -m unittest discover -v
python3.11 -B study_run.py verify > /dev/null
mkdir -p -- "$root"
python3.11 -B study_run.py approval-template --root "$root"
~~~

測試紀錄請放在套件目錄外，避免多餘檔案使清單檢查失敗。核對第二帳號、固定目錄、TT、852260 控制指紋及 6 個新輸入。確認 AUTHORIZATION.json 的 reference_span_scale 為 1.02、control_reference_span_scale 為 1.02、參考共模為 0.45 V，保留原清除時序和輸入歸零停用設定。核對 study_modes 為 BITFORK，track_assist_ohm 為 null、intervention_bank 為 0、active_bank_clocked_tg_units、active_bank_parked_tg_units、active_bank_replica_units 均為 0，active_bank_parked_nmos_units 為 0、active_bank_clocked_pmos_units 與 active_bank_pmos_replica_units 都為 2、hold_dummy_nmos_units 為 2、hold_dummy_nmos_width_nm 為 1500、hold_dummy_nmos_gate 為 clock，fir_base_array 為 855931、fir_ui_s 為 1/112e9，fir_taps 與本頁首段相符，decision_base_array 為 855954、decision_base_pins 對應 FIR4 原六案，center_base_array 為 856046、center_base_pins 對應 BIT20 原六案，coarse_base_array 為 856102、coarse_base_pins 對應 COARSE 原六案，single_base_array 為 856171、single_base_pins 對應 RETURN 原六案，trim_bits 為 [5,2,1,0]、trim_pq_aF 依本頁首段，shunt_ohm 為 null，buffer_differential_gain 為 0.9209035362153427。primary_tg_parallel 及 cross_replica_units 記錄其餘七個 bank 的原設定。核對 input_unilateral 為 false、unilateral_gain 與 unilateral_bank 均為 null，drive_limit_mV 為 null、extra_hold_fF 為 0.0、fir_scale 為 6/7。retx2_base_array 為 856592、retx2_base_pins 對應 RETX2 原六案、bridge_connection 為 cross、bridge_fF 為 4.4，delayed_bank 為 4、open_delay_ps 為 1.5。先查提交意圖、既有收據及重複工作，若提交狀態不明，以原標記查核，勿再次送件。依既有授權只把 approval.json 的 approved 改成 true。若已有受理收據，沿用既有作業編號。先檢查目前 PAM4 排程、受理收據與帳號負載，前批已結束執行，不附相依。每案 1 CPU、8 GiB、3 小時，單次求解上限 9,000 秒。使用既定 QoS，陣列 0–5%6，若其他工作佔用增加，依剩餘空間降低併行數。每帳號總計至多 6 CPU。回報實際陣列與作業編號、批准與受理指紋。提交前依查核結果設定 lanes 為 1 至 6 的整數，未設定不可送出。

~~~bash
assert_readsplit_root || exit 1
python3.11 -B submit_study.py --root "$root" --max-parallel "$lanes"
~~~

## 終止後先取逐位診斷

先確認兩個舊陣列已終止、核對新陣列受理號碼與 0–5 的最終狀態、無活動工作或分析鎖。一般回收前先做這一步。只有因釋放時間格被拒的案可在不重跑的情況下列為缺案，其餘案必須通過原有完整核對。不得取用被拒案的連續資料、補分、提高例外數或更動時間。其他異常停止該臂，回報已核對部分。若兩臂的缺案不同，配對只取共同已核實槽，逐臂保留獨立核對。若有任何缺案，不執行下節完整回收，不退休該臂的剩餘資料。

在該臂套件載入的環境中設定 job 為本臂的新陣列 ID。選用核准目錄下全新、無連結、權限 700 的私有目錄 dest，位於 root 及 pkg 之外。若已存在輸出，先核對其收據與指紋，禁止覆寫。每一步核對退出碼。

~~~bash
set -e -o pipefail
set -C
umask 077
assert_readsplit_root || exit 1
cd "$pkg"
sha256sum -c SHA256SUMS.txt
python3.11 -B readsplit_read.py collect "$root" "$job" > "$dest/observations.json" || exit 1
(cd "$dest" && sha256sum observations.json > observations.json.sha256 && sha256sum -c observations.json.sha256)
~~~

逐項核對 missing 與實際中斷的案號、case 數、收據指紋。程式在記憶體呼叫原有完整性檢查，只輸出已核實案的診斷。將這兩檔原始位元組帶回各自 OneDrive 套件名加 _RESULTS 下 readsplit_新陣列號，重新核對傳回指紋。不要在兩臂之間傳送資料。兩邊都完成上述核對才在 OneDrive 配對，即使有時間格缺案也保留可核對列。使用第一臂套件的 readsplit_read.py 作為 reader，順序為 SLIMBUF、BITFORK，傳入各自檔案路徑與原端核實的 SHA-256。寫入第一臂結果子目錄的全新檔 pair_readsplit.json。

~~~powershell
$pair = python -I -B $reader join $firstFile $firstSHA $secondFile $secondSHA
if ($LASTEXITCODE -ne 0) { throw 'Invalid pair' }
$pair | Out-File -LiteralPath $newReport -NoClobber -Encoding utf8 -ErrorAction Stop
Get-FileHash -LiteralPath $newReport -Algorithm SHA256
~~~

依 DESIGN 逐項回報原判、首缺與後續缺位、三處 b0 分別對 857603 及兩臂之間的讀點、解碼、方向與暫存差異，案 5 碼 42 的 b4、其餘 57 個已決對照及原過案的判讀、指紋及資料位置。兩臂都完整時也做下節。若一臂受阻，另一完整臂可獨立做下節。


## 完整六案回收

只分析新案 0–5。release_witness 取 12 個槽、各九個時點。沿用 0.25 ps 時基與原窗，正常端點距格點小於 1 as。每案所有釋放觀測窗合計最多一個唯一偏移格點，容許絕對偏移 1–6.8 as，兩個相鄰格點各須小於 1 as。索引、原始軸長、時距、兩側電壓、共享端點、時脈與可用獨立量測必須一致。使用實際記錄的時間和電壓插值，重播核對 grid_exception。列每案出現次數、轉換、目標、索引、偏移、兩鄰點與受影響區間。未更動讀窗、時序或原判分。超界、鄰點異常、多個偏移或獨立量測不一致都停止該臂並保留資料回報，不重算波形。

報告、配對、直接對照若已存在先核對，勿覆寫。以下產生首份報告的命令限未收集時使用。

每案在原 root 執行分析。只限已求解、無時間格或其他驗證異常而量測中斷時，以同一個 root 執行 study_run.py recover --root "$root" --index N。核對完整性後產生報告與配對。

~~~bash
assert_readsplit_root || exit 1
cd "$pkg"
for file in study_report.tmp study_report.json study_report.sha256 paired_comparison.json bridge_contrasts.json; do test ! -e "$root/$file" && test ! -L "$root/$file" || exit 1; done
python3.11 -B study_run.py report --root "$root" > "$root/study_report.tmp"
python3.11 -B -c 'import json,sys; r=json.load(open(sys.argv[1])); assert r["status"]=="complete" and r["completed_cases"]==6 and r["stage_frontend_pass"] is None and r["full_112gs_adc_pass"] is None' "$root/study_report.tmp"
mv -- "$root/study_report.tmp" "$root/study_report.json"
(cd "$root" && sha256sum study_report.json > study_report.sha256)
trial_sha=$(cut -d' ' -f1 "$root/study_report.sha256")
python3.11 -B compare_study.py --control "$PAM4_CONTROL_REPORT" --report "$root/study_report.json" --trial-sha256 "$trial_sha" --output "$root/paired_comparison.json"
python3.11 -B bridge_direct.py --report "$root/study_report.json" --trial-sha256 "$trial_sha" --output "$root/bridge_contrasts.json"
~~~

另以獨立清單匯出 bridge_contrasts.json，套件內的 bridge_direct.json 為參考輸入。保存批准、受理、報告、配對與逐案量測、相位、求解及波形清理收據到本包的 OneDrive _RESULTS，分列原生與遮蔽版指紋。先核對必要輸出再依既有程序退休本批暫存波形。對殘留的成功案響應檔盤點相對路徑、大小、硬連結數和 SHA-256，暫移至同一個私有目錄。在原 root 以另外檔名重播報告、配對和一組 RETX2 直接對照，確認三者逐位元組一致並核對匯出清單後才退休已核對的暫移檔，否則還原。回報檔數、總大小及殘留數。

環境載入腳本可能改寫 root 和 pkg。每次重新載入時依 [相依環境](DEPENDENCIES.md) 順序重新設定目錄。提交、匯出、暫移或重播前皆須通過 assert_readsplit_root 並核對本包與實際受理 ID，目錄不合時停止。僅處理本帳號的 BITFORK 新案。保留其他工作與共用來源不變。一般受理收據不喚醒 Codex。兩臂完成時合併回報，若只有一臂成功請保留並明列另一臂的問題，勿補送。

核對退休收據日期應為實際執行日，禁止沿用固定範本日期。這次套件不變更先前收據。每案保留原始時間，任何額外異常均保留現況回報。

本輪請把核對過的原生清單、SRF 盤點與退休收據一併存入各自 _RESULTS，使用遮蔽路徑並分列原生與匯出版 SHA-256。

## 判讀

bridge_direct.json 是已核對的 856592 同槽基準。bridge_contrasts.json 應有 matched_slots_per_reference 72、matched_apertures 144，以 paired_comparison.json 另核對原生配對與缺值。逐案列 trial_budget、retx2_budget 的可讀數、錯碼、最大碼差、暫存一致數與原始判分，缺碼時不補餘額。逐槽確認 trial_minus_retx2 和 same_resolved_prefix。注意 42 的 b4、126 的 b0、31 與 96 的 b5，若高位先變，後續差值不可直接歸因於低位。

分負載與歷史比較 hold38_minus_bus_lsb、hold_release_lsb（38→38.75 ps）、hold_off_lsb 和 cml_output_off_lsb（38.75→41 ps），再看 55、65 ps 交接、共模與 565 ps 暫存。另外由 measurements 的 release_witness 取得 37.5 ps 保持減匯流排。分清 38 ps 前後的差異。逐槽將案 1、2、4、5 的保持差動扣掉同負載 plateau（案 0、0、3、3）得到 H。每個動態案在 55、65 ps 分別列 ΔH=H(t)−H(38 ps)，另列同樣計算的汲極輸出、原保持共模、匯流排和兩次交接。逐槽對照 RETX2，以量測原值為準，不可把各案峰值直接相減。對未決槽保留全部類比量，勿補碼。

跨臂判讀只用本包 readsplit_read.py 和 DESIGN。原生配對與舊歷史對照另列。本包不做舊的權重預測，未完成臂一律不出正式報告。若有任何時間格或驗證異常，保留本臂全部未退休資料與響應檔，不清理、不重送。僅當時間格阻擋部分案時，仍可唯讀匯出其餘已核對案。其餘異常停止該臂並回報。

每案確認 bank4_rise 96 個上升緣及每槽九個釋放時點，原交接門檻與八路取樣時脈不變。逐臂按 join_key 回報 72 槽及 144 孔徑，列出缺值、55 和 65 ps 交接、共模、原始與暫存結果。分列 37.5／38 ps 保持減匯流排、兩孔徑保持共模與 plateau 增益。分列 raw_gain_fit、兩孔徑汲極與保持差、交接與汲極差、65 與 55 ps 之差，另列 38 ps 匯流排、保持相對匯流排、41 ps 保持及 67 ps DAC。control_master_V 只屬於本帳號原生對照。依 late_feedthrough 分家族與歷史列 55–65 ps 保持變化對匯流排變化斜率、樣本數和殘差。另列兩極共模變化及首次未決位，不能把上游位元不可讀的槽全歸因於 b0。依 b0_diagnostic 分列碼 31、126 和反向保護 42、96、127 的前六位、504／509 ps 感測差動、552 ps 正負端和兩方向裕度、解碼及 565 ps 暫存。若缺碼，列可讀碼數及其中錯碼數，不補分。

三歷史原門檻全過才列診斷候選，兩個整體欄位仍為 null。不要把分析結果當作硬體通過。回報後停止，不追加確認、調整或其他工作。
