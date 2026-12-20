# PROJECT_STATE — management-system

唯一的動態狀態入口。**本檔只描述狀態（描述性、動態），不是規範來源**：不能用來新增、修改、核准或啟用需求；與 `docs/SAI.md` 或 `docs/SAI_ACTIVE.yaml` 不一致時以它們為準，並更正本檔（`docs/SAI.md` 第 20.6 節）。生效的規格版本與 SHA 只看 `docs/SAI_ACTIVE.yaml`。每次實作、審核、整合、Owner 決定後更新。

標記：
- 【已驗證】最後更新者用 git、`gh api` 或讀檔親自核對過（時間見第 14 項）。
- 【開發者回報】實作代理、工作者或審核員的報告，沒有重跑。
- 【假設】未證實的前提。【提議】未經 Owner 核准。【未知】沒有資料。

沒有證據的項目不寫 PASS。

## 1. 規格

- SAI 版本：`SAI-MS v1.2.0-rc.3`，狀態 **ACTIVE（生效）**。Owner 2026-12-16T12:27:31Z 以自己的話核准版本號＋完整 SHA `1c3e5b94a941291919fe5b96908f50423b86e34b`（原話與證據在 `docs/SAI_ACTIVE.yaml` 的 `approval_record`）；`active_version` = `SAI-MS v1.2.0-rc.3`。啟用前在候選 commit 上重算 7 個規範引用的 blob 與 sha256 全部相符，`tools/sai_check/check.py --record-diff --activation-diff` RESULT: PASS。所有未決決定（PX、K、SI 待決部分、OC-1～OC-8）仍「未生效」。Owner 指示 N-1 Medium 列為 MS-BE-046 實作前必修。`SAI-MS v1.2.0-rc.2` 改 **SUPERSEDED（從未啟用）**（最終審查 95.25 分通過，但 Chief Auditor 2026-12-15 指示啟用前先修 2 項 Medium；內容、凍結清單與審查紀錄保留不改）。`SAI-MS v1.2.0-rc.1` 是 **FAILED**（最終審查未通過，內容與凍結清單保留不改）；`SAI-MS v1.1.0` 是 SUPERSEDED（從未啟用）；`v1.0.0` 是 WITHDRAWN。【已驗證】（`docs/SAI_ACTIVE.yaml`）
- rc.1 最終審查（MS-FINAL，2026-12-14）：**87.5 分，不通過**。F-1 High（rc.1 改寫 S-023 時誤刪 S-051、S-053～S-056 五個 Must 畫面規格且未揭露）、F-2～F-4 Medium、F-5～F-11 Low。報告：審核紀錄資料夾 `sai-review/MS-FINAL.md`（repo 外）。受審：內容 commit `300b5de747ceda3f3738e5b73fcf74e26bf78a63`、紀錄 commit `f9c16bcdda350d1f0cf71250f895440681a74d91`。【分數：開發者回報（審核員報告）；SHA：已驗證】
- 2026-12-14 依 MS-FINAL 與 Chief Auditor 2026-12-14 定點修正指示發 `v1.2.0-rc.2`（`docs/SAI.md` 第 19.6 節）：從 `7d625bc` 還原五個畫面規格與 S-023 的兩項說明／驗收；repo 內新增回歸檢查器 `tools/sai_check/`（對照 `7d625bc`）與 Owner 授權檔 `docs/sai-owner-authorizations.json`（空，沒有任何授權）；P11 加出口授權票證、DNS 交接、正面對照與分層獨立測試 OB-T18～T23、現有不安全路徑的暫行不可用；`docs/SAI.md` 第 20.2 節分出延後的架構決定、延後的產品功能、安全不變式 SI-1～SI-6；修 MS-FINAL 其餘全部發現。需求仍是 139 條。逐項對照在審核紀錄資料夾 `sai-review/MS-RC2-fixes.md`，檢查器輸出在 `sai-review/ms-rc2-checks/`（repo 外）。【已驗證：本檔所在分支】
- rc.2 最終審查（MS-RC2-REVIEW，2026-12-14）：**95.25 分，六項提議的啟用條件 PASS**；Critical 0、High 0、Medium 2（F-1 已知裝置 cookie 沒有寫進 session 契約、畫面與端點，且沒有帳號復原；F-2 P11 第 5.7 節自架欄與 SI-5 衝突、OB-P03 角色限制與程式不符）、Low 8（F-3～F-10）。受審內容 `b17a81c2d7efa2ff20457d7f17e84c14a42a5e09`。報告：審核紀錄資料夾 `sai-review/MS-RC2-REVIEW.md`（repo 外）。【分數：開發者回報（審核員報告）；SHA：已驗證】
- 2026-12-15 依 MS-RC2-REVIEW 與 Chief Auditor 2026-12-15 定點收斂指示發 `v1.2.0-rc.3`（`docs/SAI.md` 第 19.7 節）：附錄 P 新增 P6.6.1（已知裝置 cookie 規則）與 P6.14（帳號復原，含只有一位 ADMIN 的情況），新增需求 MS-BE-046（需求 139 → 140 條，M1 31 → 32 條）與安全不變式 SI-7；P11 第 5.7 節改依正式環境區分（自架正式環境不再「照現況可用」，OB-P02 全部正式環境關閉，OB-P03 只給 ADMIN）、新增第 5.8 節（HTTPS CONNECT 通道下憑證範圍由憑證注入點執行，代理只驗主機＋埠、SNI 與票證範圍綁定）、第 5.9 節（正式環境出站 fail closed）、OB-T24～OB-T26；檢查器加 rc.2 內容 `65946e2` 為第二個比較基準、數字門檻與新規則鎖定、禁止說法、必要 ID，rc.1／rc.2 凍結清單、SHA 對照表與 `docs/evidence/` 列為保留檔；F-3、F-5～F-10 能安全處理的已處理，F-4 與 F-6、F-7 的放寬部分留給 Owner（OC-6～OC-8）。逐項對照在審核紀錄資料夾 `sai-review/MS-RC3-fixes.md`，檢查器輸出在 `sai-review/ms-rc3-checks/`（repo 外）。【已驗證：本檔所在分支】
- 審核迴圈（v1.1.0，分數保留不改）：第 1 輪 MS-R1 65 分（受審 `b77974d71f2c84e6efee6daaf1c1fc95adee3dad`）、第 2 輪 MS-R2 82 分（`fa3e6526442ed8770965dd276e7b219b23b7373f`）、第 3 輪 MS-R3 86.5 分（`2377877add35221e54557f1c75831c2e9ce5a9c5`）、第 4 輪 MS-R4 **92 分**（`7d625bc1e07719f865ecf4f46b2f390e91a64fdc`，4 項 Medium、8 項 Low、無 High／Critical）。【分數：開發者回報（審核員報告，未由第三方重算）；SHA：已驗證】
- （歷史）2026-12-14 依 MS-R4 與 Owner／Chief Auditor 2026-12-13 整合審查做一次定點修正，發新版本號 v1.2.0-rc.1（`docs/SAI.md` 第 19.5 節）：新增出站連線安全契約 `docs/sai-p/P11_Outbound_Connection_Security.md`、MS-BE-045 compose 埠綁定、S-023A～D、MS-PRD-017、MS-NFR-014、治理第 20 節；附錄 P 125 → 139 條。逐項對照在審核紀錄資料夾的 `MS-final-mapping.md`（repo 外）。【已驗證：本檔所在分支】
- 凍結清單（rc.3）：`docs/sai-freeze/SAI-MS-v1.2.0-rc.3.freeze.yaml`（parent `bd44ea165493e1787d8115327976a7a2dab439d5`）。**rc.3 候選 commit（內容）：`1c3e5b94a941291919fe5b96908f50423b86e34b`**（由只改凍結清單與本檔的紀錄 commit 填入；`docs/SAI.md` 第 20.9 節）。Owner 要核准的是這個完整 SHA。【已驗證】
- （歷史）凍結清單（rc.2，SUPERSEDED，原封保留）：`docs/sai-freeze/SAI-MS-v1.2.0-rc.2.freeze.yaml`（版本、候選 commit 完整 SHA、每個規範引用與檢查器檔案的 git blob＋sha256、檢查指令與預期輸出、驗收清單、未決決定與安全不變式登記、提議的啟用條件）。**rc.2 候選 commit（內容）：`65946e2876d271a71c04954d9c318b4934eda362`**（2026-12-14 commit 作者改寫後重新紀錄；最終獨立審核 MS-RC2-REVIEW 95.25 分審的內容是 `b17a81c2d7efa2ff20457d7f17e84c14a42a5e09`（改寫前 `85fc5a6`），與本候選 commit 的差異只有 commit 識別碼、一行文字與雜湊，見凍結清單 author_rewrite 與 `docs/sai-freeze/SHA-REWRITE-2026-12-14.tsv`）（由只改凍結清單與本檔的紀錄 commit 填入；`docs/SAI.md` 第 20.9 節）。rc.2 已由 rc.3 取代，不能再啟用。【已驗證】
- rc.1 凍結清單 `docs/sai-freeze/SAI-MS-v1.2.0-rc.1.freeze.yaml`（候選 `300b5de747ceda3f3738e5b73fcf74e26bf78a63`）原封保留，不再修改。【已驗證】
- rc.3 最終審查（MS-RC3-REVIEW，2026-12-15）：**97.5 分，六項啟用條件 PASS**；剩 N-1 Medium、N-2～N-5 Low。報告：審核紀錄資料夾 `sai-review/MS-RC3-REVIEW.md`（repo 外）。【分數：開發者回報（審核員報告）；SHA：已驗證】
- 2026-12-16 依 Owner 核准 rc.3 時的指示（N-1 列為 MS-BE-046 實作前必修）發 `SAI-MS v1.2.1-rc.1`（`docs/SAI.md` 第 19.8 節）：只修 MS-RC3-REVIEW N-1。附錄 P 新增第 P6.14.1 節「復原綁定登入許可」（`__Host-ms_recovery_login`：只在復原完成時發給完成復原的那台瀏覽器、30 分鐘【假設】、成功 1 次或失敗 3 次即作廢、仍要新密碼與 MFA、不建立 session）；復原完成時清除未知來源計數與來源鎖；更正 P6.6「最長 24 小時」（原文保留）；新增驗收 P6.6 第 13 項、P6.14 第 10～13 項、S-010 第 14 項；需求數不變（140 條）。檢查器改為接受恰好一個 ACTIVE 版本（= Owner 核准的 rc.3），核對 rc.3 的核准紀錄、生效雜湊與版本區塊逐字不變，並把 rc.3 內容 `1c3e5b9` 加為第三個比較基準；rc.2 的負向對照全部保留。狀態 FINAL_ACTIVATION_CANDIDATE，**未核准、未啟用**；生效版本仍是 rc.3。N-2～N-5（Low）本版不處理。【已驗證：本檔所在分支】
- 凍結清單（v1.2.1-rc.1）：`docs/sai-freeze/SAI-MS-v1.2.1-rc.1.freeze.yaml`（parent `a4892d246090d3107e3b3164934e469c5221cbe5`）。**v1.2.1-rc.1 候選 commit（內容）：`239bee0226179db45e31f91a18e37bec28899866`**（由只改凍結清單與本檔的紀錄 commit 填入；`docs/SAI.md` 第 20.9 節）。Owner 要核准的是這個完整 SHA。【已驗證】
- 下一步：依生效的 rc.3 實作；先做 N-1（MS-BE-046 實作前必修）。（2026-12-16 更新）N-1 的規格修正已發 `SAI-MS v1.2.1-rc.1`，待獨立審查與 Owner 核准版本號＋完整候選 SHA；在 v1.2.1 啟用前 MS-BE-046 不開始實作。`docs/SAI.md` 第 19.7 節的 OC-1～OC-8 仍待 Owner 逐項確認（未生效）。rc.1、rc.2 都不能再啟用。【已驗證：Owner 2026-12-16 核准】
- 啟用的規格 SHA：**`1c3e5b94a941291919fe5b96908f50423b86e34b`**（`SAI-MS v1.2.0-rc.3`，Owner 2026-12-16 核准）。【已驗證】
- 啟用前有拘束力的：計劃書 §25（Owner 2026-12-12 核准）、凍結的 `docs/M0_Acceptance_Matrix.md`、`docs/SAI.md` 第 13 節的 Owner 決定。【已驗證】

## 2. Phase、分支、SHA

| 項目 | 值 | 標記 |
| --- | --- | --- |
| 目前 phase | M1（租戶隔離、身分、憑證治理、歸屬修正、最小穩定資源契約），隔離分支；M0 已由 Owner 2026-12-20 正式驗收 | 【已驗證】 |
| 目前 milestone | M1 規劃與第一批（隔離分支，從 `m0-followup-round11` `ed77c1e` 開出） | 【已驗證】 |
| M0 正式驗收 | **通過（Owner 2026-12-20T09:29:08Z）**：驗收 `9f7f1433b178769e0f5aaf6c9d7da3043f197e2e`（第 11 輪 U 100、V 100）。Owner 原話「照建議」，回答「要驗收 MS M0（9f7f143），並授權 LIB 那 7 個權限修正嗎？」，建議選項是「兩個都做：M0 過關、開始 M1；16 字元以上可猜的密碼放到 M1 處理」。訊息 id `cmsg_01JJtoMumTNjpimziKYtpt8v38YDEEv72G47TWMgii311J`。驗收不授權合併 `main` 或部署 | 【已驗證】 |
| 實作分支 | `m0-engineering-foundation` | 【已驗證】 |
| 實作分支遠端 HEAD | `13b5fd496b83f67f7b5816292520108e8342fa5b`：`5691a3e` 的紀錄型後繼 commit（parent = `5691a3e`），只改 `.gitleaksignore` 與 `docs/Known_Defects.md` 的 SHA 引用，程式、測試、compose 與腳本都和 `5691a3e` 相同（2026-12-15 `git ls-remote` 與 `git diff 5691a3e 13b5fd4 --stat` 核對） | 【已驗證】 |
| M0 實作基準（程式內容） | 受審最終 SHA：分支 `m0-root-cause` 的 `9f7f1433b178769e0f5aaf6c9d7da3043f197e2e`（CI run 50496847893，13 jobs success）。第 11 輪 3 個 Low 的修正在另一分支 `m0-followup-round11` 的 `ed77c1e6b5cc1266c4cc3659f6afbc267ce15b79`（CI run 50519442437 success），未審核、不在受審 SHA 內。M0 仍 **NOT PASSED**（待 Owner 驗收） | 【已驗證】 |
| 保留的已審 SHA | `54230e0`（第 3 輪）、`9c2540e`（第 4 輪）、`6a9ed40`（第 5 輪）、`5691a3e`（第 6 輪） | 【已驗證】 |
| 文件分支（規格分支） | `arch-contract-v2`（docs only，從 `54230e0` 開出）。v1.1.0：首次提議 `b77974d`（parent `b76d677`）、MS-R1 後 `fa3e652`、MS-R2 後 `2377877`、MS-R3 後 `7d625bc1e07719f865ecf4f46b2f390e91a64fdc`（MS-R4 受審）。v1.2.0-rc.1（FAILED）：候選（內容）commit `300b5de747ceda3f3738e5b73fcf74e26bf78a63`（parent `7d625bc`）、紀錄 commit `f9c16bcdda350d1f0cf71250f895440681a74d91`。v1.2.0-rc.2：受審內容 commit `b17a81c2d7efa2ff20457d7f17e84c14a42a5e09`（parent `f9c16bc`）與其紀錄 commit `2c7bc8e`；2026-12-14 作者改寫後的候選（內容）commit `65946e2876d271a71c04954d9c318b4934eda362`（parent `2c7bc8e`），其後一個只改凍結清單與本檔的紀錄 commit `bd44ea165493e1787d8115327976a7a2dab439d5`。v1.2.0-rc.3：候選（內容）commit `1c3e5b94a941291919fe5b96908f50423b86e34b`（parent `bd44ea1`），其後一個只改凍結清單與本檔的紀錄 commit（`8c9ccfae292b1a2257a9454cdf4526463e6f3cc1`）與啟用 commit `a4892d246090d3107e3b3164934e469c5221cbe5`。v1.2.1-rc.1：候選（內容）commit `239bee0226179db45e31f91a18e37bec28899866`（parent `a4892d2`），其後一個只改凍結清單與本檔的紀錄 commit | 【已驗證】 |
| 分支角色 | 規格只看 `arch-contract-v2` 的 `docs/SAI_ACTIVE.yaml`；`m0-engineering-foundation` 是實作分支，它的 `docs/` 可能是舊規格副本，不能當規格；`main` 不是規格（`docs/SAI.md` 第 20.4 節） | 【已驗證】 |
| `main` | `3b9fc18`（M0 基準，未變） | 【已驗證】 |

## 3. 已完成與已驗證的交付

| 交付 | 證據 | 標記 |
| --- | --- | --- |
| M0 工程地基程式到 `54230e0`（CI、鎖定依賴、設定檢查、已知缺陷重現、威脅模型） | CI run 48825409451：push、attempt 1、success、13/13 jobs success | 【已驗證】 |
| 兩位獨立審核員 E、F 對 `54230e0` 各給 100/100，所有閘門 PASS | 審核報告（第 7 項） | 【開發者回報】 |
| 但 `54230e0` **不能作為 M0 正式驗收**：之後判定 `?password=` 繞過屬 S1 必過項缺陷（第 6 項）；Owner 也要求完整審核證據 | 第 6、8 項 | 【開發者回報】 |
| 架構契約 v2（計劃書 §25），Owner 2026-12-12 核准 | commit `18a8ada`、`36069bb` | 【已驗證】 |
| SAI 入口、版本登記、本檔 | commit `2e32661`（v1.0.0，已 WITHDRAWN） | 【已驗證】 |
| `SAI-MS v1.1.0` 提議（附錄 P） | commit `b77974d`（首次提議）；`fa3e652`（MS-R1 後修訂）；`2377877`（MS-R2 後修訂）；`7d625bc`（MS-R3 後修訂，MS-R4 受審）。已 SUPERSEDED，從未核准、從未啟用 | 【已驗證】 |
| `SAI-MS v1.2.0-rc.1` 最終啟用候選版（**FAILED**，MS-FINAL 87.5 分） | 候選 commit `300b5de747ceda3f3738e5b73fcf74e26bf78a63`；凍結清單 `docs/sai-freeze/SAI-MS-v1.2.0-rc.1.freeze.yaml`（保留不改） | 【已驗證】 |
| `SAI-MS v1.2.0-rc.2` 最終啟用候選版（**SUPERSEDED**，從未啟用；MS-RC2-REVIEW 95.25 分） | 候選 commit `65946e2876d271a71c04954d9c318b4934eda362`、紀錄 commit `bd44ea165493e1787d8115327976a7a2dab439d5`；凍結清單 `docs/sai-freeze/SAI-MS-v1.2.0-rc.2.freeze.yaml`（保留不改） | 【已驗證】 |
| `SAI-MS v1.2.0-rc.3` 最終啟用候選版 | 候選 commit `1c3e5b94a941291919fe5b96908f50423b86e34b`；凍結清單 `docs/sai-freeze/SAI-MS-v1.2.0-rc.3.freeze.yaml`；檢查器 `tools/sai_check/`。未核准、未啟用、HOLD；**SAI 品質審核不等於實作驗收**（`docs/SAI.md` 第 20.7 節）。（2026-12-16 更新：Owner 已核准並啟用，狀態 ACTIVE，見第 1 項） | 【已驗證】 |
| `SAI-MS v1.2.1-rc.1` 最終啟用候選版（只修 N-1） | 候選 commit `239bee0226179db45e31f91a18e37bec28899866`；凍結清單 `docs/sai-freeze/SAI-MS-v1.2.1-rc.1.freeze.yaml`；修正紀錄 `docs/SAI.md` 第 19.8 節。未核准、未啟用；生效版本仍是 rc.3 | 【已驗證】 |

## 3a. 第 4～6 輪（2026-12-13 更新）

- 第 4 輪 `9c2540e`：G 94（S1 不通過）、H 98。修正循環 4 → `6a9ed40`。【開發者回報】
- 第 5 輪 `6a9ed40`：I 100、J 98（S1 不通過：開發模式種子的管理員在正式模式仍可用範例密碼登入）。修正循環 5 → `5691a3e`，CI run 48961436134 13/13 success。【CI 已驗證；分數開發者回報】
- 第 6 輪 `5691a3e`：K、L 因額度用完中斷，沒有正式分數。兩人留下的原始證據與主代理 2026-12-13 自己重現（`m0-round6-owner-repro/`）都顯示 S1 缺口：角色寫成 `admin`／` ADMIN` 或非管理員角色的帳號帶範例密碼，正式模式可登入並拿到管理員權限；開發模式用弱但非範例的種子密碼，正式模式仍可登入；改 `DEFAULT_ADMIN_EMAIL` 後正式啟動 exit 3。判定第 6 輪不通過（連續第 3 次），依規則上報 Owner，不自行再修。【已驗證：本機 PG16 重現】

## 3b. 規格凍結後的根因修正（2026-12-18 更新）

Owner 2026-12-16T14:22Z 指示：以 rc.3 為唯一基準、查清 S1 一再失敗的根因、不放寬任何驗收條件。分支 `m0-root-cause`（從 `5691a3e` 的程式開出），說明在該分支 `docs/M0_S1_Root_Cause.md`，缺陷 MS-D58～D107 在 `docs/Known_Defects.md`。

- 第一、二輪根因修正 → `efe857e`、`14e4663`。第 7 輪（`efe857e`）：M 96、N 98，S1 不通過。第 8 輪（`14e4663`）：O 98、P 98，S1 不通過。【審核報告；CI 已驗證】
- 第三輪 → `f945727`（CI run 50079900596，13 jobs success）。第 9 輪（`f945727`）：Q 98、R 98，S1 不通過（中文、拼音、注音的弱管理員密碼；升級前的 token）；其他 19 項與其餘必過項 PASS。【審核報告；CI 已驗證】
- 第四輪 → `8346668`，文件 `0b6b887`、`abc7533`（CI run 50295506023 success）。修 Q9-1～Q9-6、R9-1～R9-8（MS-D91～D99）；量測殘留 MS-D100～D102（產品名加型號、少見姓名加日期、兩個非英文字加年份）未修，交 Owner。**尚未審核。**【CI 已驗證；量測開發者回報】
- 共同根因：凍結驗收表 S1 的「過弱」沒有可量測定義，每輪審核找到新的弱密碼類型。兩位第 9 輪審核者都建議由 Owner 定客觀規則（例如管理員密碼 16 字元以上的隨機值）。程式只留一個掛勾 `config.role_password_issue`。【提議】

- （2026-12-19 更新）Owner 2026-12-18 決定管理員密碼至少 16 字元（原話「改好了，用 16 字元」），作為 S1「過弱」的可量測規則。第五輪 → `fcb84c4`；第 10 輪：S 100（S1 通過）、T 98（T10-1 字元計數多算，S1 不通過）。第六輪 → `9f7f143`；第 11 輪：U 100、V 100，S1 依解讀 A 通過，所有必過項 PASS，沒有 Critical／High／Medium。兩位都寫明：若採解讀 B（16 字元以上但可猜的值仍算過弱），S1 不通過、98 分。【審核報告；CI 已驗證】
- 第 11 輪的 Low（U11-1、U11-3、V11-1）修在 `m0-followup-round11` `ed77c1e`，登記 MS-D118～D126；未審核。【CI 已驗證】
- 獨立性限制：各輪審核者是分開的 session、不同策略，可能是同一個模型。【已驗證】

## 4. 目前工作與寫入所有權

| 範圍 | 擁有者 | 目前工作 | 標記 |
| --- | --- | --- | --- |
| `m0-engineering-foundation` | 本任務的實作工作（task thread） | 停在 Owner Gate：等 Owner 決定第 6 輪不通過後怎麼做。一次只有一個寫入者 | 【已驗證】 |
| `arch-contract-v2` | 同上 | SAI 與本檔（docs only） | 【已驗證】 |
| `main` | 只有 Owner 能核准合併 | 不動 | 【已驗證】 |
| repo 設定、權限、可見度 | Owner | 不動 | 【已驗證】 |

## 5. 待辦與下一個授權動作

（2026-12-20 更新）M0 已正式驗收（見第 2 項）。下一步：在隔離分支做 M1；16 字元以上可猜的管理員密碼殘留（MS-D100～D102、D121、D125）、MS-D122（正式模式 `/docs`）列入 M1。MS-BE-046 仍要先解決 v1.2.1-rc.1 的 V-1 才能實作。M1 結束停在 Owner Gate。原文：（2026-12-19 更新）下一個授權動作：停在 M0 驗收 Owner Gate（P1）：Owner 決定是否正式驗收 `9f7f143`，以及 16 字元以上殘留的處置。驗收後才在隔離分支開始 M1。原文：（2026-12-18 更新）下一個授權動作：停在 Owner Gate：S1「過弱」的可量測定義（P1）。 定案後：實作 → CI → 兩位新審核者審同一最終 SHA（第 10 輪）→ 證據包 → Owner 正式驗收。

MS-BE-046 實作前必修（Owner 2026-12-16 指示；v1.2.1-rc.1 仍未啟用）：獨立審查 MS-V121-REVIEW 96.25 分的 V-1（Medium：復原清除計數後未清除漸進延遲，攻擊者可耗掉 3 次嘗試）與 V-2～V-7（Low）。OC-1～OC-8 仍未生效。【已驗證：審查紀錄在 repo 外】

以下是原文：下一個授權動作：**停在 Owner Gate。** 第 4、5、6 輪審核連續不通過，依「三次失敗後上報」規則，等 Owner 決定修正範圍與下一步。【已驗證】

Owner 決定後才可能的動作：修正循環 6 → CI → 兩位新審核員審同一最終 SHA → 證據包 → Owner 正式驗收 → 隔離分支開始 M1。【提議】

並行、不阻擋上面：`SAI-MS v1.2.0-rc.3` 交新的獨立最終審查（rc.1 已 FAILED、rc.2 已 SUPERSEDED），之後 Owner 決定是否核准版本號＋完整候選 SHA；rc.3 在此之前 HOLD。不恢復實作、不合併 `main`。M0 修正等 SAI 定好再開始（Owner 2026-12-13）。SAI 核准不授權宣告實作完成、上正式環境或合併進 `main`。【已驗證】

（2026-12-16 更新）rc.3 已由 Owner 核准啟用。並行的規格工作改為：`SAI-MS v1.2.1-rc.1`（只修 N-1）交獨立審查，之後由 Owner 決定是否核准版本號＋完整候選 SHA；在此之前它是候選，不啟用，MS-BE-046 不開始實作。M0 仍 NOT PASSED。【已驗證】

## 6. 已知缺陷、風險、外部阻礙

已登記缺陷：權威來源是 `docs/Known_Defects.md`（不在這裡重抄）。

`54230e0` 上未登記的審核發現：

| 來源 | 發現 | 位置（`54230e0`） | 處理 | 標記 |
| --- | --- | --- | --- | --- |
| 審核者 F L-1 | `DATABASE_URL` 的 `?password=` 可繞過資料庫密碼檢查。檢查只讀 userinfo 的密碼；psycopg2 實際用 query 參數的 `llm_finops` 連線。F 評 Low 未扣分；之後判定屬凍結驗收表 S1 必過項的缺陷 | `backend/app/core/config.py:152-156` | M0 修正循環 3 | 位置【已驗證】；重現【開發者回報】（F 的重現紀錄，主代理再次重現） |
| F M-2、E L-E2 | compose 把 backend `18001`、frontend `5173` 綁在所有網路介面；種子管理員密碼公開 | `docker-compose.yml:50`、`:80` | 已登記 MS-D39，M0 修正循環 3 修正（`3ecb018`，是 `5691a3e` 的祖先；`5691a3e` 的 `docker-compose.yml:15`、`:30`、`:50`、`:80` 綁 `127.0.0.1` 或 `COMPOSE_BIND_ADDRESS`，預設 `127.0.0.1`）；規格承接 MS-BE-045（M1 閘門防回歸，`docs/SAI.md` 第 16.6 節）。屬 M0 還是 M1 仍待 Owner（P3） | 位置與祖先關係【已驗證】 |
| F M-1 | MANAGER／FINANCE 可讀所有部門的審批申請 | `backend/app/api/routers/approvals.py:28-29` | 候選版提議 M1，由 MS-BE-011 承接（`docs/SAI.md` 第 16.6 節）；待 Owner（P3） | 位置【已驗證】 |
| E L-E1 | leet／鍵盤序列密碼可過常見字檢查 | `config.py` | 改善 backlog B1 | 【開發者回報】 |
| F L-2 | JWT 與主金鑰強度規則比管理員密碼寬 | `config.py` | backlog B2 | 【開發者回報】 |
| F L-3 | README 只有 PowerShell 指令；沒有一行看正式環境拒絕的指令 | `README.md` | backlog B3 | 【開發者回報】 |
| E I-E1～I-E3 | 非 UTF-8 `.env` 印 traceback；actions 用 tag、pip-audit 無雜湊；compose 拒絕檢查沒驗結束碼 | 見 E 報告 | backlog B4 | 【開發者回報】 |

風險：
- 兩位審核員都是 Opus，獨立性只靠各自全新的 session 與 brief；可能有共同盲點。【開發者回報】
- 審核分數不代表產品可商用；M0 分數只衡量 M0 範圍。【已驗證：凍結驗收表】
- SAI 規格審核（MS-R1～R4）全部由同一模型的不同 session 審核；最終審查也可能有共同盲點（B5）。【開發者回報】
- 規格層剩餘風險（v1.2.0-rc.3 新增）：已知裝置 cookie 與帳號復原是 M1 新機制，實作量增加（MS-BE-046、EP-A13～A16、EP-C6、EP-U10）；平台協助復原的 72 小時冷卻期與身分查核是【假設】；自架部署的復原工具信任主機與資料庫權限持有者（OC-3）；自架正式環境在 OB-P02、OB-P03 閘門前不能用 Ask FinOps 外部模型與 LLM 連線測試（OC-5）；CONNECT 模式下出口代理不能證明通道內的憑證與 Host 標頭，憑證範圍完全依賴憑證注入點（P11 第 5.8 節剩餘風險 4 項）；M0 實作基準 `backend/app/db/seed.py:57-61` 在正式啟動時把種子管理員的公開範例密碼改成 `DEFAULT_ADMIN_PASSWORD`，屬 M0 MS-D52 處置，照 M0 驗收表，M1 起受 SI-7 限制。【已驗證：讀規格與 `13b5fd4`（= `5691a3e` 程式）】
- 規格層剩餘風險（v1.2.0-rc.2）：rc.2 起任何多租戶部署都沒有公開註冊（安全不變式 SI-1，不等 K18）；M1 實作在 Owner 決定 PX-1、PX-2、PX-14 前不能開始（決策相依，`docs/SAI.md` 第 20.2 節）；出口授權票證與分層測試增加 M1 工作量；檢查器只能抓結構性回歸，語意上的放寬仍要靠審查員讀 diff。（rc.1 時的紀錄：）M1 閘門由 18 條增為 31 條（出站安全 11 條＋compose＋探索紀錄），工作量變大；PX-4 價格帶、探索次數、時間差 5 ms 等都是【假設】；現有 3 條出站路徑（OB-P01～P03，含 Ask FinOps 把 Google 金鑰放在網址參數）在 M1 前都要改走受控出站元件。【已驗證：讀規格與 `5691a3e` 程式】

外部阻礙：
- LIB 寫入權限尚未提供（影響 LIB，不影響本 repo）。【開發者回報】
- Fable 審核員需付費，不使用。【開發者回報】
- 真實供應商資料與帳單（M3）需要授權與花費，需 Owner 核准。【已驗證：§25.9、SAI 第 12 節】
- 沒有真實客戶（M6）。【已驗證】

## 7. 最新測試、CI、審核與證據

CI（`gh api repos/SpadesZ/management-system/actions/runs?branch=m0-engineering-foundation&per_page=5`）【已驗證】：

| run | SHA | 結果 |
| --- | --- | --- |
| 48961436134 | `5691a3e` | success（13/13 jobs） |
| 48955906773 | `6a9ed40` | success（13/13 jobs） |
| 48825409451 | `54230e0` | success（13/13 jobs） |
| 48814944718 | `2c1e996` | success |
| 48809782378 | `e0ab796` | failure（compose 啟動競態，修正循環 1 修好並登記 MS-D34） |
| 48794747334 | `58476ba` | success |
| 48794484303 | `e9339e0` | failure（早期 workflow） |

審核分數【開發者回報】：

| 審核員 | 輪次 | SHA | 分數 |
| --- | --- | --- | --- |
| A | 1 | `58476ba` | 100 |
| C、D | 2 | `2c1e996` | 100、100 |
| E、F | 3 | `54230e0` | 100、100 |
| G、H | 4 | `9c2540e` | 94（S1 不通過）、98 |
| I、J | 5 | `6a9ed40` | 100、98（S1 不通過） |
| K、L | 6 | `5691a3e` | 中斷，無分數；S1 缺口已重現 |

證據位置：本任務工作筆記（專案共享資料夾，**不在 repo**）。檔名：
- `audit-m0-A-round1.md`、`audit-m0-C-round2.md`、`audit-m0-D-round2.md`、`audit-m0-E-round3.md`、`audit-m0-F-round3.md`
- 原始輸出資料夾 `audit-m0-A-raw/`、`audit-m0-C-raw/`、`audit-m0-D-raw/`、`audit-m0-E-raw/`、`audit-m0-F-raw/`（F 第 3 輪在 `round3/`；F 資料夾另有一批中斷留下的舊檔，未刪、未採用）
- `m0-repair-cycle1.md`、`m0-repair-cycle2.md` 與 `m0-repair-cycle1-raw/`、`m0-repair-cycle2-raw/`
- `working-notes.md`（交接筆記）

Owner 已要求交出完整證據包；整理中。【開發者回報】

repo 內證據：`docs/evidence/pip-audit-2026-12-11.txt`、`docs/evidence/npm-audit-2026-12-11.txt`。【已驗證】

## 8. Owner 決定

已核准：見 `docs/SAI.md` 第 13 節。【已驗證】

待決：

| # | 待決事項 | 標記 |
| --- | --- | --- |
| P1 | （2026-12-20 已決定：M0 驗收通過，殘留放 M1）原列：（2026-12-19 更新）M0 正式驗收 `9f7f143` 與 16 字元以上殘留（MS-D100～D102、D121、D125）放 M1 或再加規則；16 字元規則已由 Owner 2026-12-18 決定。原列：（2026-12-18 更新）M0 S1「過弱」的可量測定義：例如管理員密碼 16 字元以上的隨機值，或固定弱密碼題庫與接受率門檻。原列：第 6 輪不通過後的下一步（已由 2026-12-16 規格凍結指示處理） | 【提議】 |
| P2 | （2026-12-16 更新）rc.3 已啟用。現在待決的是啟用 `SAI-MS v1.2.1-rc.1`（只修 N-1）：獨立審查後，Owner 以原話核准版本號＋完整候選 SHA，並確認第 19.8 節 OC-9、OC-10。以下是原列：啟用 `SAI-MS v1.2.0-rc.3`：新的獨立最終審查後，Owner 以原話核准**版本號＋完整候選 SHA**（`docs/SAI.md` 第 20.1 節），並確認第 19.7 節 OC-1～OC-8；rc.2 已 SUPERSEDED、rc.1 已 FAILED、v1.1.0 已 SUPERSEDED，都不能再啟用 | 【提議】 |
| P2a | **已決定（Owner 2026-12-20T14:07:22Z）**：PX-1、PX-2、PX-14 都選附錄 P 第 P10 節的建議選項 A（新增 TENANT_OWNER 角色；伺服器端不透明 session cookie＋CSRF，限同站同源；每租戶一個子網域，自架單租戶用單一網域）。Owner 原話「三個都照建議」，回答協調者 2026-12-20T10:28:20Z 的問題「這 3 件事都照規格建議嗎？」，訊息 id `cmsg_01JJtoMumTNjpimziKYtpt8vJ5MjxtuqTCbRCDvqaGQdZf`。規格已依 A 寫定，不需修正案；相依需求（MS-FE-002、MS-BE-013、MS-BE-014、MS-BE-028、MS-BE-031、MS-BE-032、TENANT_OWNER 角色列）可在 M1 隔離分支實作。原列：M1 實作開始前必須個別決定的 PX-1、PX-2、PX-14；決定前相依需求不得實作（`docs/SAI.md` 第 20.2 節） | 【已驗證】 |
| P3 | compose 埠綁定與審批列表範圍屬 M0 還是 M1（`SAI-MS v1.2.0-rc.1` 提議，`docs/SAI.md` 第 16.6 節：審批跨部門可讀由 MS-BE-011、compose 埠綁定由 MS-BE-045 在 M1 承接；`?password=` 留在 M0 S1；M0 驗收表不變） | 【開發者回報】 |
| P4 | `docs/SAI.md` 第 17 節衝突 K1（§25.9 M1 列需修正）與 K7（驗收 2～7、11 逐項編號） | 【提議】 |
| P4a | `docs/SAI.md` 第 17 節 K10～K22（K22：§14 與 §11 的 504 取捨，新增）：RTO 1 小時加嚴、錯誤格式外層、保留期上下限與租戶可調、Cookie 與 §25.10（限同源）、背景工作 Celery 或資料庫輪詢、M1b 是否加進 M1 閘門、§25.7 第 3 步核准者（K16）、§19 路徑與分頁與棄用期（K17）、M1 起關閉公開註冊（K18，M0 不變）、§1 定位字面（K19）、租戶子網域與 §25.10 CORS（K20）、§2 容量讀成全平台總量（K21） | 【提議】 |
| P4b | 附錄 P 第 P10 節 PX-1～PX-16（大型企業與專屬部署 PX-16 新增；PX-4 加【假設】價格帶；每項附選項與代價；含部署型態與資料落地 PX-5、M1b 閘門 PX-6、背景工作 PX-7、RTO PX-9、自助試用 PX-10、逐租戶金鑰 PX-11、第二區域 PX-12、營運與合約數字 PX-13、租戶網址模型 PX-14、商用驗證門檻 PX-15；PX-3 容量已改寫） | 【提議】 |
| P4c | 確認提議的啟用條件（`docs/SAI.md` 第 20.8 節：總分 ≥ 95、每類 ≥ 90%、無未解決 High／Critical、必要閘門通過、無未授權放寬、完整追溯與可重現） | 【提議】 |
| P5 | LIB 寫入權限的實際開通（原則已核准） | 【開發者回報】 |

所有待決事項在 SAI 啟用時都仍是「未生效」（`docs/SAI.md` 第 20.2 節）。

## 9. 研究結果（含負面結果）

| 項目 | 結果 | 標記 |
| --- | --- | --- |
| 市場驗證、客戶訪談、財務節省 | 沒有做；沒有任何證據 | 【已驗證：repo 無相關資料】 |
| 2026-12-11 程式審查：預算只算已結算帳（忽略預留）、API_KEY 額度用部門花費、tokens＝字元÷4、重試不看 retryable、無效主金鑰被推導、不安全預設 | 都以重現腳本重現，已登記為缺陷 | 【開發者回報】 |
| 競品調查（LiteLLM、Portkey、APIM、Kong、Langfuse、Helicone） | 結論：帳本與審批自建；主要供應商自寫 adapter；長尾可用 LiteLLM SDK（釘版本與雜湊） | 【開發者回報；未進 repo，未再核對】 |
| CI run 48809782378 失敗 | 找到既有的啟動競態，修正並登記 MS-D34 | 【已驗證：CI】 |
| 審核者 E 第一次 compose 失敗路徑測試 | 審核員自己的測試設定錯誤，結果作廢後重跑 | 【開發者回報】 |
| 審核者 F 對 `?password=` 的評級 | 原評 Low、未扣分；後改判 S1 缺陷 | 【開發者回報】 |

## 10. 改善 backlog 與未解假設

分類：Hypothesis／Proposed／Under evaluation／Validated／Rejected／Deferred／Approved for implementation／Implemented and verified。

- **B1** leet 與鍵盤序列密碼（E L-E1）。分類 Proposed。版本：`54230e0`。假設：正規化常見替換可擋住。條件：正式環境拒絕矩陣。結果：未評估。理由：README 寫明「不是字典檢查」，不違反驗收表字面。不確定：強度估計套件的依賴成本。重新評估：M1 開始時。
- **B2** JWT 不得包含範例值、主金鑰熵值下限（F L-2）。Proposed。版本：`54230e0`。其餘欄位：未知。重新評估：M1 開始時。
- **B3** README 加 bash 指令與正式環境拒絕示範（F L-3）。Proposed。版本：`54230e0`。其餘欄位：未知。重新評估：下次改 README。
- **B4** 供應鏈與小修：actions 釘 commit SHA、pip-audit 雜湊鎖定、非 UTF-8 `.env` 訊息、compose 拒絕檢查驗結束碼（E I-E1～I-E3）。Proposed。版本：`54230e0`。其餘欄位：未知。重新評估：M5 或更早。
- **B5** 不同模型的審核員以提高獨立性。Deferred。假設：不同模型盲點不同。條件：不額外付費。結果：未執行。不確定：同模型審核的共同盲點大小未知。重新評估：Owner 核准預算，或有免費的不同模型審核員。
- **B6** `APP_ENV` 未設時預設 development（MS-D37）。Deferred 到 M1（已登記）。理由：改預設會改變現有開發與 CI 行為。重新評估：M1。

未解假設：
- 【假設】同模型、不同 session 的審核員足以算「獨立」。
- 【假設】CI 9 格原生加 compose 共 10 格，代表凍結驗收表宣告的支援環境；其他作業系統未測。

## 11. 被否決的方案

- **X1 Fable 審核員**。版本：2026-12-11 M0 第 3 輪前。假設：不同模型提高審核獨立性。條件：需付費 usage credits。結果：未使用。理由：不得額外付費。不確定：見 B5。重新評估：Owner 核准付費或有免費替代。
- **X2 §22 W1～W10 工期表**。版本：計劃書 v1.1.0（2026-05-25）。假設：依週數排程可控。條件：無。結果：2026-12-12 被 §25.9 phase gate 取代，保留為歷史。理由：以證據與審核過關，不以日曆。不確定：無。重新評估：Owner 要求日曆計畫時。
- **X3 保留 PASSWORD／COOKIE 憑證（MS-D31 的單一保管人或禁止多人授權方案）**。版本：`54230e0` 的 `ai_account_credentials`。假設：限制人數可降低風險。條件：供應商條款與產品不得支援帳號共享。結果：Owner 2026-12-12 選選項 A（移除一般用途密碼與 cookie 共享）。理由：限制人數仍是帳號共享。不確定：現有帳號遷移的實際數量【未知】。重新評估：供應商正式授權某種共享方式時。
- **X4 分攤捨入差額全歸 UNATTRIBUTED**。版本：2026-12-11 架構稽核提案。結果：Owner 2026-12-12 選最大餘數法。理由：確定性、守恆、可重算。不確定：未知。重新評估：未知。
- **X5 開發環境 CORS 預設 `*`（凍結計畫原文）**。版本：M0 凍結時。結果：Owner 2026-12-12 核准改為明確 localhost（§25.10）。理由：降低開發環境暴露。不確定：區網開發需手動設定。重新評估：未知。
- **X6 LIB 通用收斂指標（全部 episode 5 輪內 60%／80%）**：屬 LIB，不在本 repo；Owner 2026-12-12 否決。

## 12. 重新評估條件

- B1～B4：M1 開始或下次修改相關檔案。
- B5、X1：Owner 核准預算，或出現免付費的不同模型審核員。
- K1～K22 衝突（處置、類別與必須決定的閘門見 `docs/SAI.md` 第 20.3 節）、PX-1～PX-16（第 20.2 節）：Owner 審閱 `SAI-MS v1.2.0-rc.3` 時，最晚在各自列出的閘門前。
- 不得在沒有新假設或條件改變時重跑失敗的實驗。

## 13. 交接（新代理照做）

1. 讀規格：在 `arch-contract-v2` 最新遠端 commit 讀 `docs/SAI.md` 第 0 節與第 20.4 節、`docs/SAI_ACTIVE.yaml`，再讀它們規範引用的章節。不要把聊天摘要、審核報告裡的舊 SHA、或實作分支上的 `docs/` 當規格。
   - `active_version` 是 null：沒有生效的 SAI，附錄 P 全部只是提議；工作照 Owner 已核准的計劃書與 M0 凍結驗收表。
   - 有生效版本：在 `approval_record.candidate_commit` 上核對每個規範引用（`git show <SHA>:<路徑> | git hash-object --stdin`、`| sha256sum`），與 `docs/SAI_ACTIVE.yaml` 及凍結清單相符才算讀對版本；不符就回報並停止。
   - WITHDRAWN、SUPERSEDED、FINAL_ACTIVATION_CANDIDATE 都不是生效規格。
2. 讀本檔。
3. 驗證分支與 SHA：
   ```bash
   git clone https://github.com/SpadesZ/management-system.git && cd management-system
   git fetch origin
   git ls-remote origin            # 比對第 2 項的 SHA
   git switch m0-engineering-foundation   # 預設分支 main 沒有 M0 的工作
   git log -1 --format=%H
   gh api "repos/SpadesZ/management-system/actions/runs?branch=m0-engineering-foundation&per_page=5" \
     --jq '.workflow_runs[] | [.id,.head_sha,.conclusion] | @tsv'
   ```
   和本檔不一致時：回報，並用證據對齊本檔。
4. 查待決 Owner 決定與寫入所有權：第 4、8 項。不要寫入別人擁有的分支。
5. 檢查程式、測試、證據（指令來自 README 與 `.github/workflows/ci.yml`）：
   ```bash
   # 以下每段都從 repo 根目錄開始
   # 後端，不需服務
   (cd backend && python -m venv .venv && . .venv/bin/activate \
     && pip install --require-hashes --only-binary=:all: -r requirements-dev.lock \
     && python -m pytest tests/unit tests/contract tests/known_defects/test_kd_unit.py)
   # 後端，需要整套服務在跑（先 docker compose up -d --build，見 README）
   (cd backend && . .venv/bin/activate \
     && python -m pytest tests/test_*_live.py tests/known_defects/test_kd_live.py)
   # 一次完整乾淨安裝：原生（需要 PYTHON、POSTGRES_HOST/PORT/DB/USER/PASSWORD、REDIS_URL；資料庫必須是空的）
   scripts/ci/native_install_check.sh
   # 一次完整乾淨安裝：compose
   scripts/ci/compose_check.sh
   # 前端
   (cd frontend && npm ci && npm run type-check && npm test && npm run build \
     && node ../scripts/ci/check_frontend_dist.mjs dist)
   ```
   程式與 SAI 不一致時，當作缺陷或待實作需求，除非有核准的例外。
6. 找出下一個授權任務：第 5 項。停在 Owner Gate，不要越過。

## 14. 最後驗證更新

- 時間：2026-12-16（UTC）。`SAI-MS v1.2.1-rc.1` 內容 commit `239bee0226179db45e31f91a18e37bec28899866` 推到遠端 `arch-contract-v2`（parent `a4892d2`，rc.3 啟用 commit）；紀錄 commit 只改 v1.2.1-rc.1 凍結清單與本檔。
- 方法：`python3 tools/sai_check/check.py`、`python3 tools/sai_check/check.py --record-diff <A> --activation-diff <A>`（在紀錄 commit 上）與 `python3 -m unittest discover -s tools/sai_check -p 'test_*.py'`；`git diff 1c3e5b9 <A>` 逐檔確認只有新增文字（第 0 節版本列除外，第 19.8 節 N1-10）。

以下是 2026-12-15 的紀錄（保留）：

- 時間：2026-12-15（UTC）。rc.3 內容 commit `1c3e5b94a941291919fe5b96908f50423b86e34b` 推到遠端 `arch-contract-v2`（parent `bd44ea1`）；推送結果記在審核紀錄 `sai-review/MS-RC3-fixes.md`（紀錄 commit 無法記載自己的推送結果）。紀錄 commit 只改 rc.3 凍結清單與本檔。
- 方法：`git ls-remote origin`（`arch-contract-v2` = `bd44ea1` 起點、`m0-engineering-foundation` = `13b5fd4`、`main` = `3b9fc18`）；`git diff 5691a3e 13b5fd4 --stat`（只有 `.gitleaksignore`、`docs/Known_Defects.md`）；讀 `13b5fd4` 的 `backend/app/api/routers/lava.py:706-711`、`:765-770`、`:939-940`（仍只要求 `CurrentUserDep`）、`backend/app/api/routers/auth.py`（沒有密碼重設或復原）、`backend/app/db/seed.py:34-66`；`python3 tools/sai_check/check.py --record-diff <A> --activation-diff <A>` 與單元測試（輸出存在審核紀錄資料夾 `sai-review/ms-rc3-checks/`）。

以下是 2026-12-14 的紀錄（保留）：

- 時間：2026-12-14（UTC）。rc.2 候選 commit `b17a81c2d7efa2ff20457d7f17e84c14a42a5e09` 推到遠端 `arch-contract-v2`；推送結果記在審核紀錄 `sai-review/MS-RC2-fixes.md`（紀錄 commit 無法記載自己的推送結果）。本次紀錄 commit 只改 rc.2 凍結清單與本檔。
- 方法：`git diff 7d625bc` 逐檔比對需求列、畫面規格、驗收、規範引用與閘門（回歸比對）；`python3 tools/sai_check/check.py` 與 `python3 -m unittest discover -s tools/sai_check -p 'test_*.py'`（輸出存在審核紀錄資料夾 `sai-review/ms-rc2-checks/`）；讀 `5691a3e` 程式查證出站路徑現況（`backend/app/api/routers/lava.py`、`backend/app/services/assistant.py`、`backend/app/services/gateway_provider.py`、`backend/app/db/seed.py`）。前一版本檔把種子路徑寫成 `backend/app/seed.py`（不存在），已更正為 `backend/app/db/seed.py`（MS-FINAL F-5）。M0 部分沿用 2026-12-13T07:40:00Z 的驗證。
- 更新者：本任務的規格修正代理（`arch-contract-v2`）。

## 2026-12-14 commit 作者改寫（Owner 要求 GitHub 上不得有 AI 署名）

- `arch-contract-v2` 與 `m0-engineering-foundation` 共 48 個 commit 的作者與提交者改為 SpadesZ，舊簽章移除，兩個分支強制推送。每個 commit 的 tree 逐位元組相同。
- 舊 SHA → 新 SHA 對照：`docs/sai-freeze/SHA-REWRITE-2026-12-14.tsv`。文件內的舊 SHA 已換成新 SHA；`docs/evidence/` 原始輸出與 rc.1 凍結清單原封不改，裡面的舊 SHA 依對照表解讀。
- rc.2 候選 commit 改為 `65946e2876d271a71c04954d9c318b4934eda362`；與受審內容的差異見凍結清單 `author_rewrite`。M0 仍 NOT PASSED；沒有啟用任何版本。【已驗證】

