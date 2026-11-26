# 執行依賴與收據

本包在第二個 Olympus 帳號重用原已核對的 SAR7 執行環境。第一帳號的背景工作保持原排程。使用 2026-11-21 16:21 的整合授權；SAR7 的 TT_PASSED 記號保留作為設計依據。只在手上的 OneDrive／Olympus 位置交換整合腳本及必要收據。

| 依賴 | 核對依據 |
|---|---|
| SAR7 b0 等總負載設計包 | manifest `8536536f9d049baaf03e5f119ae344183709f9599f068d7534d344530f8de644` |
| 個案 3 的固定輸入 | `c31b89fd50406dbff7e9b5a97167b3a42d981f87209886cf5d8cbf7a7f68cf6e` |
| SAR7 成功收據 | `2eaa3f2a41e16d3426fe1aa7ba01a4889a04e8101355026f1d35269febc9a398` |
| 個案 3 完整收據 | `b1e9069c95dfaccf4b7b55ac02bd58614ed1a4f7a17ee8307a69acdc1bdd3b0a`，陣列 769731 的元素 3，作業 769735 |
| 歷史核准檔 | `23f321a709d417b4a843c16edec1e4c94a4f596742c44d26a752b435b5343c41` |
| r5 前端輸入資產 | 沿用原依賴組中已校驗的 r5 資產，含 `c9f576a9dbfb1afd6f8fdcb39a52039329231c3696bed01368c335c49b35e6d3` |
| 整合計畫 | OneDrive 的 ECEN721_112GSPS_ADC_INTEGRATION_PLAN_20261116.md，SHA-256 `0826a3b0d4c14529e7d82ef173a9595c22fc969cb3dcdf7ecddfa83fac7cb7f4` |

在第二帳號的新 staging 解壓本包。下列設定沿用 10:04 與 10:42 成功執行的原位置。若搬遷相依套件，只更新路徑並重核原檔 SHA。僅在本帳號載入已設置的私有模擬環境。若前序依賴曾移除，以原先導包的 DEPENDENCIES.md 及 near_dependencies.py 的 inventory / stage / verify 還原審核清單，不複製私人模型。

```bash
runs="$HOME/ecen720_28nm/runs"
transfer_stage="$runs/pam4_sar7_transfer_pkg_20261121.R8cuNt"
source "$transfer_stage/env_transfer.sh"
export PAM4_SAR7_TRANSFER_PACKAGE="$transfer_stage/PAM4_SAR7_TRANSFER_DIAGNOSTIC_TT_20261121"
export PAM4_SAR7_FINE_PACKAGE="$runs/pam4_sar7_b0_balanced_pkg_20261121.zd6vgn/PAM4_SAR7_B0_BALANCED_TT_20261121"
export PAM4_SAR7_B0_BALANCED_ROOT="$runs/pam4_sar7_b0_balanced_tt_20261121.dhrAO6"
```

沿用環境中的 PAM4_SAR7_NEAR_PACKAGE、PAM4_SAR7_POOL_PACKAGE、PAM4_C0_R5_ORIGINAL 及三天搜尋的依賴位置。PAM4_C0_R5_ORIGINAL 指向已核對的 r5 原始輸入目錄。原始模型以本帳號的 PAM4_PDK_ROOT 解析。初次核對、生成核准模板、執行及回報命令見 HANDOFF_zh_TW.md。收據驗證或解析失敗時，保留該相位既有資料，連同失敗項目回報。
