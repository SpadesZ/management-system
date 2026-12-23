# M1 計畫（management-system）

- 分支：`m1-foundation`（從 `m0-followup-round11` `ed77c1e6b5cc1266c4cc3659f6afbc267ce15b79` 開出；隔離分支，不合併 `main`、不部署）。
- 規格：只依生效的 `SAI-MS v1.2.0-rc.3`（內容 commit `1c3e5b94a941291919fe5b96908f50423b86e34b`，啟用 commit `a4892d246090d3107e3b3164934e469c5221cbe5`，分支 `arch-contract-v2`）。本檔是工作計畫，**不是規範來源**：不新增、不放寬任何需求；與 SAI 不一致時以 SAI 為準並更正本檔（`docs/SAI.md` 第 0 節、第 20.6 節）。
- 不在本計畫實作範圍：`SAI-MS v1.2.1-rc.1`（未啟用）、OC-1～OC-8（未確認）、所有未決 PX／K（`docs/SAI.md` 第 20.2 節）。MS-BE-046 在 v1.2.1-rc.1 審查發現 V-1（Medium）解決前不實作（Owner 2026-12-16 指示，`PROJECT_STATE.md` 第 5 項）。
- M0 已由 Owner 2026-12-20 驗收（`9f7f143`）；驗收不授權合併 `main` 或部署（`PROJECT_STATE.md` 第 2 項）。
- Owner 2026-12-20T14:07:22Z「三個都照建議」：PX-1、PX-2、PX-14 都選建議的選項 A（P10：新增 TENANT_OWNER；伺服器端不透明 session cookie＋CSRF；每租戶一個子網域，自架單租戶用單一網域）。第 0 節的限制因此解除，相依需求的狀態在第 2 節改為 ready。

## 0. 先講清楚的限制：§20.2 總規則 2（2026-12-20 Owner 決定 PX-1、PX-2、PX-14 後解除）

`docs/SAI.md` 第 20.2 節總規則 2：PX-1、PX-2、PX-14 的相依需求「Owner 決定前**不得開始實作**該機制」，並寫「這會讓 M1 實作在這三項決定前無法開始，這是刻意的」；三項的「必須決定的閘門」都是「M1 實作開始前」（同節 (a) 表）。`PROJECT_STATE.md` 第 6 項也寫「M1 實作在 Owner 決定 PX-1、PX-2、PX-14 前不能開始」。

本計畫的讀法：總規則 2 的禁止對象是**相依的機制**（同節 (a) 表「相依需求」欄：P2.1 角色表、P4.3、MS-BE-013、MS-BE-028、MS-UX-054 的 TENANT_OWNER 核准、MS-FE-002、MS-BE-014、P5.1、MS-BE-032、MS-BE-031、P6.13）。不碰這些機制的 M1 工作（例如 §25.9 M1 列的「先修」項）照做；所有相依機制標「blocked-by-Owner-decision」，一行都不實作。若 Owner 的讀法是「三項決定前任何 M1 程式都不能寫」，第一批（第 3 節 S1）只留在隔離分支，可整批丟棄，沒有合併或部署。→ 列為 Owner 決定 **O0**（第 6 節）。

更新（2026-12-20T14:07:22Z）：Owner 對 PX-1、PX-2、PX-14 選 A，總規則 2 擋的相依機制可以開始實作；O0 不再擋任何批次。S3、S4 只實作 MS-BE-010（P6.10）與 MS-BE-027 的資料庫角色部分，沒有實作 PX-14 的網址模型（MS-BE-031、MS-BE-032 是之後的批次）。

## 1. 狀態定義

- **ready**：規格已定、沒有未決的 Owner 決定擋住；可能還要等前一批（「依賴」欄）。
- **blocked-by-Owner-decision（X）**：需要 Owner 對 X 做決定；決定前照 `docs/SAI.md` 第 20.2 節「決定前的暫行做法」（一律是不提供或維持較嚴的現行規則）。
- **blocked-by-spec-gate（X）**：要先有新的 SAI 版本或規格修正案才能做。
- **done（S1，未審）**／**done（S3／S4，未審）**：本分支已實作、有測試，尚未經獨立審核；不是 PASS。

## 2. M1 需求總表

來源：`docs/sai-p/P9_Traceability.md` 第 1、3 節（Phase 欄第一個標記為 `M1` 的 32 條）；每條的需求與驗收原文在附錄 P（`docs/SAI_Product_Experience_and_Engineering.md`，出站安全在 `docs/sai-p/P11_Outbound_Connection_Security.md`）。`M1b` 的 65 條不在 M1 閘門（PX-6 決定前，`docs/SAI.md` 第 17 節 K15、第 20.2 節 (a)）。

### 2.1 附錄 P 的 32 條 M1 需求

| ID | 一行摘要 | 驗收（位置） | 依賴 | 狀態 |
| --- | --- | --- | --- | --- |
| MS-PRD-001 | 多租戶，租戶間資料、設定隔離 | P1.6 表：2 租戶各 50 人，A 的每個角色讀寫 B → 全 403／404、0 筆外洩；威脅模型加租戶一節 | MS-BE-010、MS-BE-031 | ready（PX-14、PX-2 已決定（Owner 2026-12-20 選 A））；資料層與資料庫 RLS **done（S3／S4，未審）**；P1.6 的「2 租戶各 50 人、以 A 的每個角色呼叫所有 API」要 API 能服務第二個租戶，依 MS-BE-031；威脅模型租戶一節已加（`docs/Threat_Model_and_Boundaries.md` 第 6 節） |
| MS-PRD-012 | 只有平台營運能建立租戶（API＋CLI），送擁有者邀請 | P1.6 表 4 項 auto | MS-BE-027、MS-BE-028 | ready（PX-1、PX-14 已決定（Owner 2026-12-20 選 A））；依 MS-BE-027、028；試用流程 M5、PX-10 |
| MS-PRD-017（Should） | 每個閘門前 ≥ 5 場客戶探索紀錄 `docs/discovery/M1/` | P1.6 表 review | — | blocked-by-Owner-decision（PX-6／OC-7；接觸對象與任何花費須 Owner 事先核准；Should 可由 Owner 書面豁免，P0.3） |
| MS-UX-010 | 登入與首次使用 S-010（含「找到你的組織」） | `docs/sai-p/P4_Screen_Specs.md` S-010 驗收門檻 | MS-BE-031、MS-BE-032 | ready（PX-14、PX-2 已決定（Owner 2026-12-20 選 A））；依 MS-BE-031、032 |
| MS-UX-054 | 憑證治理遷移畫面 S-054（§25.7 第 1～5 步，第 3 步 Owner 核准） | S-054 驗收門檻 | C1（2.2 節） | ready（第 3 步每個帳號由 Owner 在執行時核准，K16 已解決；TENANT_OWNER 核准：PX-1 已決定 A，隨 TENANT_OWNER 角色實作） |
| MS-FE-002 | 單一認證模型：伺服器端不透明 session、無 JWT | P5.1、MS-FE-002 驗收 | — | ready（PX-2 已決定（Owner 2026-12-20 選 A））；SI-4 照樣生效 |
| MS-BE-010 | 資料庫層 RLS、DB 角色、Redis／檔案租戶前綴、P6.10 遷移 | MS-BE-010 驗收 4 項＋P6.10 驗收表 7 項 | MS-BE-020 | **done（S3／S4，未審）**：P6.10 步驟 0～7 與步驟 6 的唯一鍵（加含 `tenant_id` 的唯一索引，舊的全域唯一鍵照規格暫留）；Redis 鍵 `t:{tenant_id}:`、匯出檔 `tenants/{tenant_id}/`（第 4b 節）。未做：步驟 8（下一個 release，要等 MS-BE-031 以網址找租戶後才移除全域唯一鍵）、步驟 3 的「交易未設 `app.tenant_id`」計數指標（O20）、日誌每行帶 `tenant_id`（MS-BE-023，M1b）、物件路徑下載檢查（沒有下載端點，EP-N3 上線時套用 `path_belongs_to_tenant`） |
| MS-BE-011 | 細粒度權限碼＋資料範圍；角色正規化與 CHECK；F M-1 審批範圍回歸 | MS-BE-011 驗收 3 項 | — | F M-1 部分：**done（S1，未審）**；角色 CHECK 在 M0 已有（migration `5b7e2c9d4a13`、`6f1d3b8a2c57`），M1 閘門要重驗；權限碼矩陣：ready（TENANT_OWNER 列：PX-1 已決定 A） |
| MS-BE-012 | 正式啟動與每次登入檢查範例或已知弱密碼 | ≥ 24 組（角色 × 大小寫 × 停用再啟用）→ 100% | — | ready（M0 S1 已有大部分，M1 閘門重驗 24 組）；16 字元以上可猜殘留（MS-D100～D102、D121、D125）的處置 blocked-by-Owner-decision（可量測規則，O9） |
| MS-BE-013 | OIDC SSO＋本機帳號；ADMIN／SECURITY／FINANCE／TENANT_OWNER 必要 MFA | MS-BE-013 驗收 | MS-BE-031 | ready（PX-1 已決定（Owner 2026-12-20 選 A）；OIDC redirect 與 session 依 MS-BE-031、014） |
| MS-BE-014 | session 模型（輪替、閒置、撤銷、Redis 快取） | MS-BE-014 驗收 7 項 | — | ready（PX-2 已決定（Owner 2026-12-20 選 A））；現況 JWT 只限單一公司 M0 基準（SI-1、SI-4），換成 session 前不得有多租戶部署 |
| MS-BE-016 | 登入防暴力破解 P6.6、已知裝置 cookie P6.6.1 | P6.6 驗收 1～6 | MS-BE-014 | blocked-by-Owner-decision（OC-1 鎖定語意）；PX-2 已決定（A），已知裝置 cookie 依 MS-BE-014 |
| MS-BE-017 | 停用的連鎖撤銷 P6.7 | P6.7 驗收 | MS-BE-014 | ready（PX-2 已決定（Owner 2026-12-20 選 A）；依 MS-BE-014）；暫行：M0 的 `credential_version` 撤銷（MS-D64）保留 |
| MS-BE-019 | 看他人個人資料時寫存取紀錄 | 3 次查看 → 3 筆；未授權 → 403＋拒絕紀錄 | S3（新表要帶 `tenant_id`，Owner 決定 2） | ready |
| MS-BE-020 | 遷移 expand／contract；不改歷史遷移 | 空庫＋10 萬列庫 upgrade → downgrade → upgrade | — | **done（S3／S4 的 5 個 migration，未審）**：每個新 migration 在空庫與 10 萬列庫各跑 upgrade → downgrade → upgrade、筆數不變（`backend/tests/test_m1_tenant_migration_live.py`）；之後每個新 migration 都要套用 |
| MS-BE-027 | 平台身分與租戶身分分離、`ms_platform` 角色、支援 session | MS-BE-027 驗收 5 項 | MS-BE-010 | `ms_platform` 角色與「0 列」測試：**done（S4，未審）**；`/platform/v1` 獨立網域、平台 IdP、支援 session：ready（PX-14 已決定（Owner 2026-12-20 選 A）），之後的批次 |
| MS-BE-028 | 帳號只能由租戶授權建立；關閉公開註冊 | MS-BE-028 驗收 5 項 | MS-BE-013 | ready（PX-1 已決定（Owner 2026-12-20 選 A））；K18（單一公司部署何時移除 `/auth/register`）仍 blocked-by-Owner-decision；SI-1 照樣生效 |
| MS-BE-031 | 認證前的租戶解析（`auth_index`、`SECURITY DEFINER` 函式） | P6.10「認證前的租戶解析」驗收 11 項 | MS-BE-010 | ready（PX-14 已決定（Owner 2026-12-20 選 A）；依 MS-BE-010，S4 已做） |
| MS-BE-032 | 租戶網址模型（子網域） | P6.13 驗收表 | — | ready（PX-14 已決定（Owner 2026-12-20 選 A）） |
| MS-BE-034 | 受控出站元件：唯一的 HTTP／SDK 出口，`trust_env` 關閉，必帶路徑 ID 與租戶 | OB-T16 | 租戶 id 部分依 S3 | ready |
| MS-BE-035 | 目的地允許清單（PLATFORM_OFFICIAL／DEPLOYMENT_PRIVATE／TENANT_PUBLIC） | OB-T01～T11、T18、T21 | MS-BE-034 | ready |
| MS-BE-036 | 嚴格 URL 解析、拒絕網段、IPv4／IPv6 變形 | OB-T01～T04、T10、T11 | MS-BE-034 | ready |
| MS-BE-037 | DNS 一次解析、釘選、連線當下強制 | OB-T05、T06、T20、T22 | MS-BE-036 | ready（應用層）；代理層隨 MS-BE-040 |
| MS-BE-038 | 預設不跟隨重新導向 | OB-T07 | MS-BE-034 | ready |
| MS-BE-039 | 憑證隔離（來源＋租戶綁定；金鑰不放網址，Google 改標頭） | OB-T12 | MS-BE-034 | ready |
| MS-BE-040 | 網路層出口代理（mTLS、出站授權票證） | P11 第 5.6、5.8 節對應測試 | MS-BE-034～037 | ready（M1 只到部署設定與預備環境；正式環境證明 M5）；工作量大、需新的代理元件 |
| MS-BE-041 | 協定、埠、大小、逾時、標頭限制 | OB-T08、T09、T13 | MS-BE-034 | ready |
| MS-BE-042 | 企業私網與本機模型只能由部署擁有者登記 | P11 第 5.5 節 | MS-BE-035 | ready（M1 是契約；私網連接器 M3） |
| MS-BE-043 | 出站路徑登記檔與對抗驗收；未通過的路徑以旗標關閉 | OB-T16、T23 | MS-BE-034 | ready；自架正式環境 OB-P02、OB-P03 改為關閉的部分 blocked-by-Owner-decision（OC-5）；SI-2 的其他部分（多租戶不開放、OB-P03 只給 ADMIN、正式環境 fail closed）不等決定 |
| MS-BE-044 | 出站稽核、安全事件、告警 | OB-T17 | MS-BE-034、S3 | ready |
| MS-BE-045 | compose 埠綁定只綁迴環；CI 防回歸 | 3 個 auto＋review（受審 SHA 的輸出） | — | **done（S1，未審）** |
| MS-BE-046 | 帳號復原（含只有一位 ADMIN） | P6.14 驗收 | MS-BE-014 | blocked-by-spec-gate（v1.2.1-rc.1 V-1 未解決、未啟用；Owner 2026-12-16 指示）；另待 OC-2、OC-3、OC-4 |

計數（2026-12-20 Owner 決定 PX-1、PX-2、PX-14 後）：ready 或 done 29 條（S1 已實作 MS-BE-011 的 F M-1 部分與 MS-BE-045；S3／S4 已實作 MS-BE-010、MS-BE-020 的 5 個 migration、MS-BE-027 的資料庫角色部分；都未審）、blocked-by-Owner-decision 2 條（MS-PRD-017、MS-BE-016）、blocked-by-spec-gate 1 條（MS-BE-046），共 32 條。計為 ready 但有一部分被擋的（MS-BE-011、012、028、043）在狀態欄寫明。決定前的計數是 ready 18、blocked 13、spec-gate 1。

### 2.2 §25.9 M1 列的契約項目與每個 phase 都要的需求

| ID | 一行摘要 | 驗收（位置） | 依賴 | 狀態 |
| --- | --- | --- | --- | --- |
| C1 | 憑證治理 §25.7 第 1～5 步（MS-D31，Owner 2026-12-12 選項 A） | §25.7；MS-UX-054／S-054 | — | ready（第 3 步逐帳號 Owner 核准是執行時的核准，不是規格決定） |
| C2 | 歸屬修正：MS-D30 程式修正＋§25.4 歷史分類與計數報告 | §25.4「MS-D30 修正與歷史資料遷移」1～4 | S3（`resource_usage_events` 加欄位屬依賴租戶的 schema，Owner 決定 2） | **done（S7，未審）**（第 4f 節）；第 3 步「分攤時視為 UNATTRIBUTED」隨 M2 分攤 |
| C3 | 最小穩定資源契約：受控登記、`ai_accounts`／grants／`api_keys` 擴充 | §25.2、§25.3「受控登記」「擴充既有表」 | S3 | 資料庫契約 **done（S8，未審）**（第 4g 節）；登記與核准的平台端點、租戶選用的端點：等 MS-BE-027 平台身分與 SAI 重評 HOLD（H-1） |
| 驗收 1 | 新增計量維度與單位價格規則不改通用帳務程式 | §25.9 M1；`docs/SAI.md` 第 16.2 節 | C3 | blocked-by-Owner-decision（O36：單位價格規則放哪裡；計量維度的登記已可用） |
| 驗收 10 | 未授權者看不到個人用量、產出、品質評估 | §25.9 M1；`docs/SAI.md` 第 16.2 節 | MS-BE-010、MS-BE-019 | ready（M1 只能驗已存在的資料：個人用量、`work_outputs`；品質評估表 M4 才建） |
| 先修 3 項 | 審批跨部門可讀 → MS-BE-011；compose → MS-BE-045；`?password=` 屬 M0 S1，M1 閘門只重跑回歸 | `docs/SAI.md` 第 16.6 節、K1 | — | 前兩項 done（S1，未審）；第三項在 M1 閘門重跑 M0 S1 回歸 |
| MS-PRD-005 | 對外文件與介面沒有無證據的市場、節省說法 | review 抽查 | — | ready（閘門 review） |
| MS-QA-001 | 每條需求追到程式、測試、證據 | review 抽查 | — | ready（本檔第 2 節擴充「測試位置」「證據」欄）；在 `docs/sai-p/P9_Traceability.md` 加欄要改規範檔 → blocked-by-spec-gate（O13） |
| MS-QA-002 | CI 9 類：型別、lint、單元、契約、e2e、遷移、安全掃描、Lighthouse、axe | CI 設定缺 0 類、受審 SHA 全 success | — | ready（現缺 lint、e2e、Lighthouse、axe） |
| MS-QA-006 | 兩位獨立審核員依該 phase 驗收表打分（規則同 `docs/SAI.md` 第 11 節） | 兩份報告、同一 SHA | — | blocked-by-Owner-decision（O10：M1 沒有像 M0 那樣凍結的計分表；第 11 節的「每類 ≥ 90%」需要分類） |

### 2.3 Known_Defects 中 phase 為 M1 的缺陷

來源：`docs/Known_Defects.md`（權威）。只列修正 phase 含 M1、尚未修好的列，加本批新登記的 MS-D127。

| 缺陷 | 嚴重度／擋上線 | 承接需求 | 狀態 |
| --- | --- | --- | --- |
| MS-D08 公開自助註冊 | High／是 | MS-BE-028（K18） | blocked-by-Owner-decision（K18；PX-1 已決定 A） |
| MS-D09 沒有主管時自己核准自己 | High／是 | MS-BE-011 範圍外；MS-BE-026（M1b）「不得核准自己的申請」 | ready（S5：暫行拒絕自我核准、交 ADMIN；完整審核鏈 M1b） |
| MS-D11 LAVA 端點只要求登入 | High／是 | P11 OB-P01、OB-P03；SI-2「OB-P03 只給 ADMIN」 | ready（S10） |
| MS-D14 沒有租戶實體 | High／是 | MS-BE-010 | **done（S3／S4，未審）**（第 4b 節） |
| MS-D15 沒有虛擬 gateway key | High／是 | P6.10 `msk_{租戶標記}_…`（MS-BE-031） | ready（PX-14 已決定 A；經 MS-BE-031） |
| MS-D18 LAVA 解密失敗當明文 | Medium／是 | MS-BE-039（憑證隔離） | **done（S2，未審）** |
| MS-D19 稽核 `ip_address` 空、沒有讀取介面 | Medium／否 | MS-BE-023、024（M1b）、S-020 | `ip_address`：**done（S2，未審）**；讀取介面隨 M1b |
| MS-D24 前端路由守衛不看角色 | Low／否 | MS-FE-003（M1b） | ready（S12，前端） |
| MS-D25 登入頁預填管理員帳密 | Low／否 | S-010（MS-UX-010） | **done（S2，未審）**（只拿掉預填；S-010 整頁依 PX-14、PX-2） |
| MS-D27 後端依賴已公告漏洞 18 筆 | High／是（「M1 開始時，任何客戶資料進入前」） | MS-QA-002 安全掃描 | starlette、python-multipart、orjson：**done（S2，未審）**；python-jose／ecdsa 無修正版：PX-2 已決定 A（伺服器端 session、不用 JWT），隨 MS-FE-002／MS-BE-014 移除，ready |
| MS-D28 echarts 5.x XSS | Medium／是 | MS-FE-011（M1b） | ready（S12，大版本升級） |
| MS-D30 匯入者被填成使用者 | High／是 | C2 | **done（S7，未審）**（第 4f 節） |
| MS-D31 可存密碼與 cookie 共享 | High／是 | C1 | ready（S6） |
| MS-D33 pytest 8.4.2 公告 | Low／否 | MS-QA-002 | **done（S2，未審）** |
| MS-D35 登入無次數限制；註冊 409 洩漏 | Medium／是 | MS-BE-016、MS-BE-028 | blocked-by-Owner-decision（OC-1；註冊部分 K18）；PX-1、PX-2 已決定 A |
| MS-D36 Redis 無密碼、正式檢查不看 `REDIS_URL` | Medium／是 | M0 S1 設定檢查的延伸 | **done（S2，未審）** |
| MS-D37 未設 `APP_ENV` 預設 development（fail open） | Medium／是 | 同上 | **done（S2，未審）**（會改啟動行為，改成必須明確設定，屬加嚴） |
| MS-D40 MANAGER／FINANCE 看得到所有部門的審批 | Medium／是 | MS-BE-011 F M-1 | **done（S1，未審）**；審核者 W 找到兩條同類繞過，S1 補修後再 done（第 4c 節，MS-D128、D129） |
| MS-D47 剩下的「外洩密碼清單」部分 | Medium／否 | MS-BE-012 | blocked-by-Owner-decision（O9，與 16 字元以上殘留同一個規則） |
| MS-D78、D79 | Info／否 | MS-BE-012；D79 隨 MS-D08、D35 | D78 文件已更新；D79 隨 D08、D35 |
| MS-D100～D102、D121、D125 16 字元以上可猜殘留 | Low／Info，否 | MS-BE-012 | blocked-by-Owner-decision（O9：Owner 已把它放 M1，但用什麼可量測規則擋，沒有定） |
| MS-D103 staging 寫入的憑證在 production 被信任 | Info／否 | MS-BE-012 | ready（S5） |
| MS-D106 正式模式不驗 `JWT_ALGORITHM` | Info／否 | M0 S1 設定檢查延伸 | **done（S2，未審）**（PX-2 後 JWT 可能整個移除） |
| MS-D117 證明與環境無關 | Info／否 | MS-BE-012 | ready（S5） |
| MS-D122 正式模式開著 `/docs`、`/redoc` | Low／否 | — | **done（S2，未審）**（正式類環境關閉，屬加嚴） |
| MS-D127 部門 `parent_id` 可成環，範圍查詢 `UNION ALL` 不會結束（本批新登記） | Low／否 | MS-BE-011 資料範圍 | 查詢端 **done（S1，未審）**；寫入端拒絕成環 **done（S1 補修，未審，第 4c 節）** |
| MS-D128 Ask FinOps 審批上下文不看範圍、id oracle（審核者 W H-2） | High／是 | MS-BE-011 F M-1 | **done（S1 補修，未審）** |
| MS-D129 MANAGER 能改任何部門的上層、主管、預算（審核者 W H-1） | High／是 | MS-BE-011 資料範圍、S-023B `department.write` | **done（S1 補修，未審）** |
| MS-D130 body 裡未知／別的租戶的 id 回 500（審核者 W M-1） | Medium／否 | MS-BE-031 前 | 部門與助理 **done（S1 補修，未審）**；其他端點 ready |
| MS-D131 遷移者帳密在 API／worker 程序（審核者 W M-2、O16） | Medium／否 | P6.10 `ms_migrator`、MS-BE-010 | **done（審核補修，未審）**（第 4d 節）；遷移帳號停用由 DBA 做（O24） |
| MS-D132 `ssl_check_hostname=false` 被接受（審核者 X N1） | Low／否 | MS-D36 延伸 | **done（審核補修，未審）** |
| MS-D133 LAVA 金鑰加密失敗存明文（審核者 X N4） | Low／否 | MS-BE-039 | **done（審核補修，未審）** |
| MS-D134 SI-3 只在啟動時檢查（審核者 W L-1） | Low／否 | SI-3、MS-BE-031 前 | **done（審核補修，未審）**（O25） |
| MS-D135 執行期帳號的其他角色成員資格（審核者 W L-2） | Low／否 | P6.10 角色 | **done（審核補修，未審）** |
| MS-D136 分區保留期由呼叫者決定（審核者 W L-3） | Low／否 | P6.10 `ms_maintenance`、P7.2 | **done（審核補修，未審）**（O26） |
| MS-D137 存活變異 W01、W02、W06、W08（審核者 W L-4） | Low／否 | MS-BE-010 | **done（審核補修，未審）** |
| MS-D138 `IF NOT EXISTS` 沿用同名非唯一索引（審核者 W L-5） | Low／否 | P6.10 步驟 6、O19 | **done（審核補修，未審）**（只用新 migration） |
| MS-D139 Ask FinOps 對話與訊息不限本人（審核者 Y N-1；N1 區塊，原 MS-D131，合併時改號） | High／是 | EP-R1「本人」、§25.9 M1 驗收 10、MS-BE-011 F M-1 | **done（S1 補修二，未審）**（第 4e 節） |
| MS-D140 對話訊息端點 404／403 oracle（審核者 Y N-6） | Low／否 | EP-R1 | **done（S1 補修二，未審）** |
| MS-D141 助理稽核列存回答前 300 字（審核者 Y N-1 另記） | Low／否 | EP-O1（M1b）前 | **done（S1 補修二，未審）**（O31） |
| MS-D142 body id 回 500 的剩餘端點（審核者 Y N-3＋本批掃描） | Medium／否 | MS-BE-031 前 | **done（S1 補修二，未審）**；專案歸屬（N-4）M1b |
| MS-D143 既有單元測試的隨機密碼約 1.6% 被前面的規則擋下（CI 不穩定，S7 推送時 run 51139030789 一格紅） | Low／否 | MS-QA-002 | **done（S8 的 commit，未審）** |
| MS-D144 MANAGER 能改別部門的專案、在任何部門建專案（審核者 Z Z-0 = 審核者 Y N-2） | Medium／否 | S-023B `project.write`、EP-C4 | **done（審核 Z 補修，未審）**（第 4h 節；O23） |
| MS-D145 執行期帳號的 REPLICATION／CREATEROLE／CREATEDB 屬性與 ADMIN OPTION（審核者 Z Z-1） | Low／否 | P6.10 角色 | **done（審核 Z 補修，未審）** |
| MS-D146 啟動檢查函式回答任何租戶 id 是否存在（審核者 Z Z-3） | Info／否 | P6.10、MS-BE-031 前 | **done（審核 Z 補修，未審）**（新 migration `e9c2f5a1b890`；殘留同 RLS 對 `app.tenant_id` 的信任） |
| MS-D147 `ms_platform` 帳號被拒時訊息說 schema 太舊（審核者 Z Z-5） | Info／否 | — | **done（審核 Z 補修，未審）** |
| MS-D148 存活變異 Z18、Z05（審核者 Z Z-2、Z-4） | Low／否 | MS-BE-010、MS-D142 | **done（審核 Z 補修，未審）** |
| MS-D149 superuser 遷移時 S7 分類與計數報告不分租戶（審核者 AA F2） | Medium／否 | §25.4 第 2、4 步、P6.10 | **done（審核 AA 補修，未審）**（新 migration `ea1d4b7c2f01`；第 4i 節） |
| MS-D150 執行期角色能改寫或偽造歸屬（審核者 AA F1） | Medium／否 | 不變式 25.1-4、§25.4 | **done（審核 AA 補修，未審）**（`ea1d4b7c2f01`） |
| MS-D151 登記表不改不刪只靠 trigger、沒有雜湊重算（審核者 AA F3） | Low／否 | §25.3 受控登記 | **done（文件更正與偵測，未審）**（`eb2e5c8d3a12`；預防屬 MS-BE-027） |
| MS-D152 空白檢查只去 ASCII 空白（審核者 AA F4） | Low／否 | §25.3 受控登記、擴充既有表 | **done（審核 AA 補修，未審）**（`eb2e5c8d3a12`；O38 仍待 Owner） |
| MS-D153 存活變異 MA、MB、ME、MC、MI、MK（審核者 AA F5） | Low／否 | MS-D30、§25.3 | **done（審核 AA 補修，未審）** |
| MS-D154 資源池主體指向別租戶、SERVICE_ACCOUNT 授權帶使用者（審核者 AA F7） | Low／否 | §25.2、§25.3、P6.10 | **done 到規格允許的範圍（未審）**（`eb2e5c8d3a12`；格式仍是 O37） |
| MS-D155 大表遷移的停機、磁碟、VACUUM 沒寫（審核者 AA F6） | Low／否 | 營運 | **done（文件，未審）**（runbook 第 7 節） |

## 3. 批次順序（slices）

順序依 §25.9 M1 列（「另外**先修** M0 最終審核找到的 3 項」）、Owner 決定 2（先租戶隔離，依賴租戶的資源與帳務 schema 在隔離之後建）、MS-D27「M1 開始時」。每批：測試（含對抗與反向對照）→ CI 全綠 → 才開下一批。只用新 migration。

| 批 | 內容 | 需求／缺陷 | 狀態 |
| --- | --- | --- | --- |
| S1 | M1 先修項：審批範圍（F M-1）、compose 埠綁定靜態檢查、部門成環 | MS-BE-011（F M-1）、MS-BE-045、MS-D40、MS-D127 | **本分支已做** |
| S2 | M1 開始時的安全小修：依賴升級（不含 python-jose）、`APP_ENV` 必須明確、Redis 正式檢查、`JWT_ALGORITHM` 白名單、正式模式關 `/docs`、稽核 IP、LAVA 解密、登入頁不預填 | MS-D27（部分）、D33、D36、D37、D106、D122、D19（IP）、D18、D25 | **已做**（分支 `m1-s2-hardening`，從 `cec588a` 開出，已以 merge commit 合併進 `m1-foundation`；內容見 `docs/Known_Defects.md` 各列的「M1 第二批」說明） |
| S3 | 租戶資料層：`tenants`＋預設租戶、每張租戶表加 `tenant_id`（expand）、程式帶 `app.tenant_id`、分批回填、快照比對；遷移測試框架（空庫＋10 萬列） | MS-BE-010（P6.10 步驟 0～5）、MS-BE-020、MS-D14 | **done（未審）**，第 4b 節 |
| S4 | 資料庫角色與 RLS：`ms_migrator`／`ms_app`／`ms_worker`／`ms_maintenance`／`ms_platform`，`FORCE ROW LEVEL SECURITY`、分區權限、維運函式；Redis 與檔案路徑租戶前綴 | MS-BE-010（步驟 7、8）、MS-BE-027（DB 角色部分）、SI-3 | **done（未審）**，第 4b 節；Redis 與檔案前綴已做 |
| S5 | 身分的非相依部分：MS-BE-012 24 組重驗、staging／證明與環境綁定、沒有主管時不得自我核准 | MS-BE-012、MS-D103、D117、D09 | ready |
| S6 | 憑證治理 §25.7 第 1～5 步：凍結 PASSWORD／COOKIE、盤點報告、遷移紀錄、DEACTIVATED、輪替建議；S-054 | C1、MS-UX-054、MS-D31 | ready（依 S3） |
| S7 | 歸屬修正：MS-D30、`recording_actor_id`、`attribution_status`、歷史分類與計數報告 | C2、MS-D30 | **done（未審）**，第 4f 節 |
| S8 | 最小資源契約：受控登記、`ai_accounts`／grants／`api_keys` 擴充 | C3、驗收 1 | 資料庫契約 **done（未審）**，第 4g 節；驗收 1 等 O36 |
| S9 | 個人資料存取紀錄與驗收 10 | MS-BE-019、驗收 10 | ready（依 S4） |
| S10 | 出站：受控元件、登記檔、URL／位址／DNS／重新導向／協定規則、憑證隔離、稽核與告警；LAVA 端點權限 | MS-BE-034～039、041～044、MS-D11 | ready（租戶 id 依 S3） |
| S11 | 出口代理（預備環境） | MS-BE-040 | ready（依 S10） |
| S12 | CI 補齊（lint、e2e、Lighthouse、axe）與前端缺陷 | MS-QA-002、MS-D24、D28 | ready |
| — | 等 Owner 決定才開始（2026-12-20 PX-1、PX-2、PX-14 決定後） | MS-PRD-017（PX-6／OC-7）、MS-BE-016、MS-D35（OC-1）、MS-BE-028 的 K18 部分、MS-D08（K18）、MS-D47、D100～D102、D121、D125（O9） | blocked-by-Owner-decision |
| — | 等規格版本 | MS-BE-046 | blocked-by-spec-gate |

## 4. S1 的內容（本分支第一批）

- 審批範圍（`backend/app/api/routers/approvals.py`）：列表與核准、拒絕、退回都只限呼叫者的範圍——本人提出的一律看得到；ADMIN 全部；MANAGER 是申請人目前部門落在自己部門或其子部門（MS-BE-011 的資料範圍「部門含子部門」）；FINANCE 只看有指派給自己的那一層；其他角色只看自己的。範圍外與不存在的 id 給同一個 403（不回申請內容，也不能用來探測 id）；ADMIN 對不存在的 id 照舊 404。
  - 較嚴的讀法（列 O11 請 Owner 確認）：指派給範圍外 MANAGER 的那一層，不會讓該 MANAGER 看得到或能決定（只能由 ADMIN 決定）；部門以申請人**目前**的部門判斷（申請當下的部門快照屬審核鏈引擎 MS-BE-026，M1b）。
  - 沒有新增端點：EP-D2 `GET /approval-requests/{id}` 是 M1b（P6.9.2），所以 MS-BE-011 驗收中的「直接網址讀取」在 M1 只能驗「沒有任何讀取路徑回傳內容」；EP-D2 上線時要加同一組測試。
- 部門範圍查詢改用 `UNION`（`backend/app/services/scope_filter.py`），部門成環時查詢會結束（MS-D127）。影響所有用部門範圍的端點（成本、使用者、Ask FinOps），樹狀資料的結果不變。
- compose 靜態檢查（`scripts/ci/compose_ports_check.py`，CI compose job）：對版本庫中每個 compose 檔跑 `docker compose config --format json`，三種情境（不設任何變數；`.env.example` 當 `.env`；`COMPOSE_BIND_ADDRESS=0.0.0.0` 時 PostgreSQL、Redis 仍是迴環）；`--self-test` 用 4 種改壞的 compose 證明檢查會失敗（MS-BE-045 驗收第 3 項）。
- 測試：`backend/tests/test_m1_approval_scope_live.py`（7 個，真實 PostgreSQL）。MS-D40 的 known-defect 測試移出並改成回歸測試（§25.9 末段；原測試在 `ed77c1e` 的 `backend/tests/known_defects/test_kd_live.py`）。
- 反向對照（拿掉修正，新測試必須失敗；本機 PostgreSQL 16.15）：
  - 換回 `ed77c1e` 的 `approvals.py`：7 個中 5 個失敗（另 2 個測的是原本就只看自己的角色與成環查詢，不依賴這段修正）。
  - 只拿掉核准、拒絕、退回的範圍檢查（列表仍過濾）：5 個失敗。
  - MANAGER 範圍改成只看自己部門、不含子部門：2 個失敗（子部門、成環）。
  - 換回 `UNION ALL`：成環測試失敗（請求逾時；資料庫那條查詢跑了近 5 分鐘，手動終止）。
  - compose 檢查：`--self-test` 的 4 種改壞的 compose 全部被拒。

## 4b. S3、S4 的內容（租戶資料層、資料庫角色與 RLS）

依 `docs/SAI_Product_Experience_and_Engineering.md` P6.10（MS-BE-010、MS-BE-020）、MS-BE-027（資料庫角色部分）、`docs/SAI.md` 第 20.2 節 SI-3。隔離在資料庫強制（`FORCE ROW LEVEL SECURITY`），不是只靠程式過濾。

- migration（都是新的，歷史 migration 一個字沒改；測試逐檔比對 `9f7f143` 的 SHA-256）：
  - `e1a4c7d2b901`（步驟 0、1）：遷移前快照（每張租戶表列數、`cost_ledger` 各幣別筆數與總額、`usage_events` 每月列數）連同 SHA-256 存進 `tenant_migration_snapshots`；`tenants` 與固定 UUID 的預設租戶（名稱取自 `DEFAULT_TENANT_NAME`）；建立 `ms_app`、`ms_worker`、`ms_maintenance`、`ms_platform`（NOLOGIN、NOSUPERUSER、NOBYPASSRLS；已存在就檢查，遷移者不能建角色時拒絕並說明要 DBA 執行的指令）；平台表 `platform_audit_logs`、`tenant_backfill_progress`。步驟 0 的 PITR 還原點與完整備份是營運步驟（`docs/Runbook_Backup_Restore.md` 第 6 節）。
  - `e2b5d8e3c012`（步驟 2）：每張租戶表加可為空的 `tenant_id`（外鍵到 `tenants`），預設值是預設租戶（加完欄位才設，舊列保持 NULL 給步驟 4），加 `(tenant_id, 主鍵)` 索引；分批回填函式 `tenant_backfill_batch`。
  - `e3c6e9f4d123`（步驟 4、5）：分批回填（每批 10,000 列、依主鍵範圍、分區表逐分區，進度存在 `tenant_backfill_progress`，可中斷續跑；大庫可在這個 migration 前先跑 `python -m app.db.tenant_backfill`）；`tenant_migration_verify()` 重算快照並要求完全相等、`tenant_id` NULL 0 列，否則「Refusing to migrate」，步驟 4～7 都不會 commit。
  - `e4d7f0a5e234`（步驟 6）：`tenant_id` NOT NULL（`CHECK … NOT VALID` → `VALIDATE` → `SET NOT NULL`）；租戶表之間每個外鍵改成 `(tenant_id, 欄位) → (tenant_id, id)`；每個不含 `tenant_id` 的唯一鍵加一個含 `tenant_id` 的唯一索引（`…_per_tenant`），舊的全域唯一鍵照規格暫留到步驟 8。
  - `e5e8a1b6f345`（步驟 7）：每張租戶表 `ENABLE`＋`FORCE ROW LEVEL SECURITY`，政策 `tenant_isolation` 的 `USING` 與 `WITH CHECK` 都是 `tenant_id = current_setting('app.tenant_id')::uuid`（規格原文）；`usage_events` 每個分區也開 RLS、四個角色沒有分區的直接權限；`tenant_id` 預設值改成交易的租戶；權限照 P6.10 角色表（`audit_logs` 只有 INSERT；DELETE 只給 M0 程式真的會刪的 3 張表，O15）；`maint_create_partition`、`maint_drop_expired_partitions`（`SECURITY DEFINER`、固定 `search_path`、每次呼叫寫 1 筆平台稽核含影響列數與執行者，O17）；`worker_active_tenants()` 只回租戶 id 給 `ms_worker`；`platform_audit_logs` 只增不改（trigger 擋 UPDATE、DELETE、TRUNCATE）；收回 `PUBLIC` 在 `public` schema 的 CREATE。
- 程式：
  - `backend/app/db/tenancy.py`：每個交易開頭 `SET LOCAL app.tenant_id`（SQLAlchemy `begin` 事件）。API、CLI、seed 用部署租戶（`DEPLOYMENT_TENANT_ID`，PX-14 選 A 的自架單租戶；認證前以網址找租戶是 MS-BE-031，O21）；worker 用每個工作的租戶，沒有工作租戶的交易什麼都不設、查任何租戶表都失敗（fail closed）。Redis 鍵 `t:{tenant_id}:…`（`redis_key`）；匯出檔 `{EXPORT_DIR}/tenants/{tenant_id}/`；`path_belongs_to_tenant` 給之後的下載端點用（現在沒有下載端點）。
  - `backend/app/db/session.py`：三個 engine：遷移者（`DATABASE_URL`，只給 migration、分區維護、seed）、API（`APP_DATABASE_URL`，`ms_app`）、worker（`WORKER_DATABASE_URL`，`ms_worker`）；連線時 `SET ROLE`。
  - `backend/app/db/runtime_roles.py`、`backend/app/db/init_db.py`：正式類環境啟動時，執行期連線若是 superuser、有 BYPASSRLS、擁有表或 schema（或能用擁有者的權限）、沒有另設 URL、或 session 不是該角色，拒絕啟動（結束碼 1，不印密碼）；存在第二個租戶或部署租戶不存在也拒絕（SI-3），這個檢查在 migration 之後、seed 之前。開發環境只記 warning（測試要建第二個租戶）。
  - `backend/app/worker.py`：以 `worker_active_tenants()` 找租戶，每個租戶在自己的交易裡跑；工作的 `tenant_id` 不是交易的租戶就不執行、標 FAILED／`DEAD_LETTER` 並寫稽核。
- 偏離規格（照實記錄，請 Owner 確認，O19）：規格寫 `CREATE INDEX CONCURRENTLY`／`CREATE UNIQUE INDEX CONCURRENTLY`；`init_db` 在啟動鎖下用一個交易跑所有 migration（MS-D34），不能 CONCURRENTLY，所以索引在 migration 的交易裡建。大表的營運者可以先用同樣的名稱 CONCURRENTLY 建好，migration 會沿用（`IF NOT EXISTS`）。規格說每一步是可單獨部署的 release、步驟 3 的指標連續 7 天為 0 才進步驟 6：現在 5 個 migration 會在下次啟動一起套用；營運者要分步時用 `alembic upgrade <revision>`（O20）。
- 測試（真實 PostgreSQL 16.15，本機；CI 9 格 PostgreSQL 15／16／17）：
  - `backend/tests/test_m1_tenant_isolation_live.py`（18 個）：租戶 A、B 在每張租戶表都有資料；以 `ms_app`、`ms_worker` 直接下 SQL 讀每張表 0 列（含用 B 的 id 查）；沿每個外鍵 FULL JOIN 0 列；不設、設成空字串、設成非 UUID 的 `app.tenant_id` 一律報錯；跨租戶 INSERT（WITH CHECK）、參照 B 的列（複合外鍵 23503）、把自己的列改成 B、以 id UPDATE／DELETE B 的列（0 列）、`INSERT … SELECT` 複製 B 的列（0 列）、沒有權限的 DELETE／TRUNCATE，B 的每一列 md5 不變；序列能 `nextval` 不能 `setval`／`ALTER`；`tenant_id` 預設是交易的租戶；每個唯一鍵有含 `tenant_id` 的對應；四個角色的權限與屬性（MS-BE-031 驗收 1、2）；平台表、分區、維運函式、`SET ROLE`、DDL 一律被拒；`ms_maintenance` 讀任何租戶表權限錯誤，每個維運函式寫 1 筆含影響列數的平台稽核；`ms_platform` 讀得到 `tenants`、讀不到任何租戶列；worker 4 種工作 × 2 租戶的每個交易都設了 `app.tenant_id`、角色是 `ms_worker`、匯出檔只含自己租戶的列；沒有 `tenant_id` 的工作不能排入（每種工作都試），別的租戶的工作進死信；API（`ms_app`，租戶 A）逐一呼叫 openapi 的每個 GET 與每個帶 id 的方法、用 B 的 id：沒有 2xx、沒有 500、沒有 B 的資料、B 的列不變；B 的使用者在 A 的 API 登入 401（同樣憑證的 A 使用者 200）。
  - `backend/tests/test_m1_tenant_migration_live.py`（6 個）：從 M0 schema（`b5e7d2c4a961`，逐檔比對 `9f7f143`）＋10 萬列（每張租戶表、3 個月分區、USD 與 TWD）以實際啟動路徑升級：測試自己算的列數、帳本各幣別總額、每月列數與快照完全相等，`tenant_id` NULL 0 列、全部屬於預設租戶，原有分區有 RLS、沒有角色權限；回填中斷兩次再續跑與一次跑完逐表 md5 相同；步驟 2、4、6 各 downgrade → upgrade，步驟 5 比對仍一致，downgrade 到步驟 1 時資料與 M0 完全相同；5 個新 migration 在空庫與 10 萬列庫各 upgrade → downgrade → upgrade、數字不變；遺失一列、金額改 0.000001、usage event 換月、快照被改，各自讓遷移拒絕並停在 `e2b5d8e3c012`。
  - `backend/tests/test_m1_runtime_roles_live.py`（11 個）：非 superuser 的表擁有者部署；正式啟動在角色正確時成功，在沒設 URL、superuser、BYPASSRLS、能用擁有者權限、擁有者本身、角色錯誤（API 用 worker 帳號、反之）時拒絕；第二個租戶、部署租戶不存在時拒絕；表擁有者沒有租戶時讀不到、在別的租戶讀 0 列（FORCE）。
  - `backend/tests/unit/test_m1_tenancy.py`（12 個）：租戶 context、fail closed、Redis 鍵建構點的靜態掃描（每個 Redis 指令的鍵都來自 `redis_key`）、檔案前綴與路徑跳脫、程式與 migration 的平台表與預設租戶一致、正式模式檢查執行期 URL。
  - CI（`scripts/ci/native_install_check.sh`）：API 以 `ms_app` 的登入帳號跑；live profile 期間以 Redis MONITOR 記下每個被碰到的鍵，結束後檢查全部有 `t:{tenant_id}:`（`scripts/ci/redis_tenant_prefix_check.py`；結束時才 SCAN 會因鍵 120 秒過期而什麼都看不到）。
  - 既有測試的修改只有：head 改成 `e5e8a1b6f345`、線上與離線升級結果比對前設 `app.tenant_id`（FORCE RLS 對擁有者也生效）、正式啟動測試加執行期 URL、啟動鎖測試多兩個步驟；斷言沒有放寬。
- 實際的 M0 程式升級（證據，不在 CI）：在 `9f7f143` 的 worktree 用 M0 程式建庫與 seed，加 100,002 列，再用本分支啟動：每張表列數不變，帳本 TWD 1,191 筆／USD 1,190 筆總額相等，3 個月列數相等，`tenant_id` NULL 0、別的租戶 0，兩份快照雜湊相同。
- 反向對照（拿掉一個防護，對應的測試必須失敗；本機 PostgreSQL 16.15，原始輸出在任務筆記 `m1-raw/s3s4/`）：

| # | 拿掉什麼 | 結果 |
| --- | --- | --- |
| NC01 | 租戶表的 RLS（ENABLE、FORCE、政策） | 隔離測試 11 個失敗 |
| NC02 | 只拿掉 FORCE | 隔離測試 2 個失敗；表擁有者測試失敗（擁有者看得到全部） |
| NC03 | 複合外鍵（保留單欄外鍵） | 2 個失敗（參照 B 的列被接受） |
| NC04 | `tenant_id` 預設改回固定的預設租戶 | 1 個失敗（B 的交易寫入被 WITH CHECK 拒絕） |
| NC05 | 把 `tenants` 給 `ms_app` 讀 | 2 個失敗 |
| NC06 | worker 不設工作租戶 | worker 測試失敗 |
| NC07 | worker 不檢查工作的租戶 | 死信測試失敗 |
| NC08 | 匯出檔不放租戶目錄 | worker 測試失敗 |
| NC09 | 速率限制鍵改回 M0 的 `ratelimit:…` | 靜態掃描失敗；Redis 檢查腳本對沒有前綴的鍵結束碼 1、沒有鍵也結束碼 1 |
| NC10 | 執行期角色檢查 | 8 個失敗（7 種錯誤帳號、擁有者帳號都被接受） |
| NC11 | SI-3 第二個租戶檢查 | 1 個失敗 |
| NC12 | 步驟 5 的快照比對 | 遷移拒絕測試失敗（快照被改仍由雜湊擋下） |
| NC13 | 建立分區的平台稽核 | 維運測試失敗 |
| NC14 | 遷移時把既有分區給 `ms_app` 讀 | 隔離測試**沒有**失敗（新庫遷移時還沒有分區）→ 在升級測試加分區權限檢查後失敗 |
| NC15 | 唯一鍵的租戶對應 | 1 個失敗 |
| NC16 | API 的交易不設租戶 | API 測試失敗（fail closed） |

## 4c. S1 補修（審核者 W 的 H-1、H-2、M-1；MS-D128～D130）

審核者 W 審 `3989ecf`（`m1-foundation`）找到 MS-BE-011 F M-1 修正的兩條繞過與一個 500。依類別修，不只修被探測的那一點：

- 一條審批範圍規則：`app/services/scope_filter.py` 的 `approval_scope_condition`、`load_approval_in_scope`（規則與第 4 節相同）。`/approval-requests` 的列表與核准、拒絕、退回，以及 Ask FinOps 的審批上下文、助理對話連結都只走這條規則。`grep` 過 `app/`：依 id 讀審批申請的只有 `approvals.py`、`services/assistant.py`（`my.py` 只讀本人的）；匯出、報表沒有讀審批申請。
- H-2／MS-D128：`POST /assistant/chat` 在寫任何對話、訊息、稽核之前先檢查（`context_type` 為 `approval_request` 或 `auto`）；不存在、別的租戶與範圍外的 id 同一個 403 `Request not found or outside your approval scope`（ADMIN 不存在是 404），不回內容、不開對話。
- H-1／MS-D129：`PATCH /departments` 只給 ADMIN。依據：SAI-MS v1.2.0-rc.3 S-023B「給誰」（`department.write` 是 ADMIN、TENANT_OWNER；MANAGER 唯讀）與 EP-C3。本系統沒有 TENANT_OWNER 角色（O22）。
- MS-D127 寫入端：搬到自己或子部門底下回 422 `DEPARTMENT_CYCLE`（S-023B 文案）；檢查前取交易層 advisory lock，避免兩個同時的搬移一起成環。
- M-1／MS-D130：`POST`／`PATCH /departments` 的 `parent_id`、`manager_user_id` 在租戶 RLS 下先查，不存在或別的租戶回 400；助理同上。其他接受 body id 的端點未逐一檢查（MS-BE-031 前）。
- 同類但沒改：`POST`／`PATCH /projects` 仍給 MANAGER（S-023B 的 `project.write` 也只給 ADMIN、TENANT_OWNER）。專案不決定部門範圍，不會擴大可見範圍，但與規格不符（O23）。[2026-12-22 補記：審核者 Z 重現 MANAGER 把別部門的專案搬到自己部門後看得到它，「不擴大可見範圍」對專案不成立；已改成只給 ADMIN，MS-D144、第 4h 節]助理對話列表 FINANCE、SECURITY 看得到所有人的對話（含對話裡的回答），屬既有行為，未改（O23 一起看）。
- 測試：`backend/tests/test_m1_scope_followup_live.py`（7 個，真實 PostgreSQL），重現審核者 W 的 `department-reparent-probe.txt`、`assistant-approval-probe.txt`、`body-id-probe.txt`。`test_m1_approval_scope_live.py` 的成環測試改成直接寫資料庫造環（API 已拒絕成環），斷言不變。
- 反向對照（negative control）：把新測試放到修正前的 `54e7bed` 原樣跑（本機 PostgreSQL 16.15，原生安裝流程）：**5 failed、9 passed**。失敗的 5 個就是這次的缺陷：MANAGER 改別的部門 `parent_id` 200（應 403）；ADMIN 成環 200（應 422）；`POST /departments` 未知 `parent_id` 500（應 400）；Ask FinOps 範圍外 200、不存在 500（兩種 context_type）。通過的 9 個：第 4 節原有 7 個（含改寫後的成環測試）與 2 個對照（FINANCE 等角色本來就不能改部門；範圍內 MANAGER 照常取得上下文）。原始輸出在任務筆記 `m1-raw/h1h2/`。

## 4d. 審核補修（審核者 W 的 M-2、L-1～L-5，審核者 X 的 N1、N4；MS-D131～D138）

依 SAI-MS v1.2.0-rc.3 附錄 P P6.10（資料庫角色、`ms_migrator` 只在遷移工作）、P7.2（保留下限）、SAI 20.2 SI-3。只加一個新 migration `e6f9b2c7a456`，歷史 migration 沒改（測試比對 `e6ee10f` 的 SHA-256）。

- M-2／MS-D131（O16 的建議做法）：
  - 遷移工作 `python -m app.migrate`（`init_db.run_migration_job`）：migration、SI-3 人數檢查、分區（往後 3 個月）與 12 個月保留、seed，advisory lock 下一次一個。Docker Compose 一次性服務 `migrate`，`backend`、`worker` 用 `service_completed_successfully` 等它。
  - 執行期程序（API、worker、新的 `python -m app.maintenance`）：入口先宣告程序種類（`config.declare_process`），正式類環境的設定檢查對執行期程序改成「不能有 `DATABASE_URL`、`POSTGRES_PASSWORD`，要有自己的 `APP_DATABASE_URL`／`WORKER_DATABASE_URL`／`MAINTENANCE_DATABASE_URL`」，在任何連線之前拒絕；遷移工作、Alembic、CLI 的 `DATABASE_URL` 檢查照舊。遷移者 engine 改成用到才建，執行期程序要就拋錯。`runtime_roles.start_runtime`：以執行期帳號呼叫 `ms_runtime_start_facts(部署租戶)`（`SECURITY DEFINER`，只回 `alembic_version` 的 revision、部署租戶是否存在、SI-3 索引是否在），revision 不是本版 head 就拒絕（任何環境）；部署租戶不存在或沒有 SI-3 索引，正式類環境拒絕；再做原本的角色檢查與 L-2；API、worker 在正式類環境再以自己的帳號做 seed 的拒絕檢查（`seed.verify_account_safety`：角色 CHECK constraint、`credential_version` trigger、角色權限、公開範例密碼；只寫拒絕稽核），所以遷移工作被拒時直接啟動 API 也會被拒。
  - 開發環境：執行期程序也不跑 migration；只保留「沒設執行期 URL 時沿用 `DATABASE_URL`＋`SET ROLE`」（記 warning）。
  - 分區維護原本在每次啟動時做，現在由遷移工作與 `python -m app.maintenance`（`ms_maintenance`，經兩個已稽核的維運函式）做，要排程（README、runbook 第 6 節 6a）。
  - CI：`native_install_check.sh` 跑遷移工作兩次，以 `ms_maintenance` 帳號跑分區維護，API 以 `env -u DATABASE_URL -u POSTGRES_PASSWORD` 啟動並檢查 log 沒有 migration；`compose_check.sh` 檢查 `migrate` 結束碼 0、backend 沒跑 migration，正式模式的 `DATABASE_URL` 拒絕測試改在 `migrate` 服務跑，backend、worker 帶遷移者帳密被拒。
  - 既有測試的修改：啟動系統的共用 helper（`tests/test_admin_seed_production_live.py::_start_api`）改成「遷移工作 → API（正式類環境去掉 `DATABASE_URL`、`POSTGRES_PASSWORD`）」，遷移工作被拒時以它的結束碼與輸出當這次啟動的結果；原本呼叫 `init_db()` 建庫的地方改呼叫遷移工作；head 常數改成 `e6f9b2c7a456`；`test_init_db_lock.py` 的步驟清單去掉「執行期檢查」（它已不在遷移工作裡，由 `start_runtime` 的 live 測試涵蓋）；`test_m1_runtime_roles_live.py` 的啟動檢查改成執行期入口的啟動。斷言沒有放寬或刪除。
- L-1／MS-D134：`tenants_si3_single_tenant`（`tenants ((true))` 唯一索引），任何角色新增第二個租戶都失敗；已有兩個租戶時 migration 拒絕。`test_m1_tenant_isolation_live.py` 是 SI-3 要求的跨租戶測試，它在自己的暫存資料庫先移除索引再建租戶 B。
- L-2／MS-D135：登入帳號是自己與目標角色以外任何角色的成員（含間接）→ 問題。
- L-3／MS-D136：`maint_drop_expired_partitions` 下限 12 個月（P7.2）。
- L-4／MS-D137：見下表變異。
- L-5／MS-D138：新 migration 的唯一鍵自我檢查。
- X N1／MS-D132：`ssl_check_hostname` 只接受 `true`。X N4／MS-D133：加密失敗不存、回 500。
- 照指示沒改：X N2（遠端明文 `redis://`，Owner）、python-jose 替換（Owner）、O15、O20。
- 反向對照（拿掉修正，對應測試必須失敗；本機 PostgreSQL 16、Python 3.13；原始輸出在任務筆記 `m1-raw/mediums/`）：見下表（NC17 起接續第 4b 節的編號）。

| # | 拿掉的修正 | 結果（修正在時全部通過：基準 119 passed） |
| --- | --- | --- |
| NC17 | 執行期程序的設定檢查（`find_insecure_settings` 對 API、worker、維運工作改回只做遷移者的 `DATABASE_URL` 檢查） | 單元 16 個失敗（9 組帶遷移者帳密被接受、空白 `DATABASE_URL`、3 個入口在連線前不拒絕等） |
| NC18 | `start_runtime` 的 schema revision 比對（只看函式在不在） | `test_a_runtime_start_refuses_a_schema_that_is_not_at_its_revision_in_every_environment` 失敗 |
| NC19 | `get_migrator_engine` 對執行期程序的拒絕 | `test_a_runtime_process_never_opens_the_migrators_connection` 失敗 |
| NC20 | `ssl_check_hostname` 檢查（含 redis-py 解析結果的檢查） | 單元 26 個失敗（13 種寫法 × `redis`、`rediss`） |
| NC21 | LAVA 加密失敗改回存明文 | 單元 2 個失敗（拋錯、更新不保存） |
| NC22 | SI-3 常數唯一索引（migration 不建） | 3 個失敗（任何角色能新增第二個租戶、正式啟動不拒絕、升級測試） |
| NC23 | 執行期帳號的其他角色成員資格檢查 | 3 個失敗（`ms_app`＋`ms_platform`、`ms_app`＋`ms_maintenance`、`ms_worker`＋`ms_platform` 被接受） |
| NC24 | 保留下限 12 → 1（即 W08 對新 migration） | 2 個失敗（下限測試、升級測試的函式定義） |
| NC25 | W01：`set_config(…, true)` → `false`（session 層級） | 1 個失敗：下一個沒有租戶的 worker 交易仍帶租戶 B |
| NC26 | W02：worker engine 沒有工作租戶時用部署租戶 | 1 個失敗 |
| NC27 | W06：`worker_active_tenants()` 也回 PURGING／PURGED | 2 個失敗（PURGING、PURGED） |
| NC28 | 唯一鍵自我檢查（migration 不跑） | 6 個失敗（非唯一、其他欄位、順序不同、部分索引、運算式、第 6 步後換掉的索引） |

每個反向對照都在 `0ea2cee` 的獨立 worktree 改一處、跑對應測試、`git checkout` 還原並確認工作樹乾淨（輸出 `restored_clean=yes`）。完整檢查（`scripts/ci/native_install_check.sh`，本機 PG 16.15、Python 3.13、`APP_ENV=development`）：unit／contract 1011 passed、live 192 passed、Redis 4 個鍵都有租戶前綴、`native install check passed`。

## 4e. S1 補修二（審核者 Y 的 N-1、N-6、N-3；MS-D139～D142；N1 區塊）

分支 `m1-assistant-scope`，從 `e6ee10f` 開出，與 `m1-foundation` 上另一位工程師的工作分開；本節、2.3 表的 MS-D139～D142 列與 O29～O31 是同一個區塊。合併進 `m1-foundation` 時（2026-12-22）與對方的第 4d 節、MS-D131～D138、O24～O28 撞號，整段順延：原第 4d 節→4e、MS-D131～D134→MS-D139～D142、O24～O26→O29～O31（commit `4d83a1b` 訊息與任務筆記 `m1-raw/n1/` 仍用舊號）。

- 規格讀法：SAI-MS v1.2.0-rc.3 附錄 P EP-R1 的三個助理端點範圍都是「本人（資料依 scope filter）」；S-022「只看得到自己權限內的資料」；計劃書 §25.9 M1 驗收 10「未授權者看不到個人用量、產出、品質評估」。規格沒有給任何角色讀別人的對話，所以採最嚴讀法：**所有角色（含 ADMIN、AUDITOR、SECURITY）只看得到自己的對話**。若要讓稽核或調查讀別人的對話，列 Owner 問題 O29（建議走 MS-BE-019 有原因、有紀錄、本人看得到的路徑，且讀審批相關訊息前套 `approval_scope_condition`）。
- N-1／MS-D139：`GET /assistant/conversations` 與 `GET /assistant/conversations/{id}/messages` 都以 `user_id = 目前使用者` 查（`backend/app/api/routers/assistant.py` `_own_conversations`）；拿掉 `privileged_roles = {ADMIN, FINANCE, SECURITY}`。這同時關掉 O23 的「助理對話」那一半（專案那一半未動，見 N-2）。
- N-6／MS-D140：訊息端點對不存在、別人的、別的租戶的（RLS）、`0`、負數同一個 404 `Conversation not found`。
- MS-D141：`POST /assistant/chat` 的稽核列不再存回答前 300 字（`answer_summary`），改存 `answer_chars`；不存雜湊，避免從模板化的回答猜回短的 `reason`（O31）。
- N-3／MS-D142：所有接受 body id 的端點逐一掃描（`m1-raw/n1/probe-e6ee10f.txt`：`e6ee10f` 上 11 個 500）。修正：`app/services/reference_check.py` `require_reference` 在租戶 RLS 下先查，不存在與別的租戶同一個 400 `Invalid {欄位}`：`/projects` 的 `department_id`、`owner_user_id`；`/work-outputs` 的 `project_id`；`/resource-usage-events` 的 `project_id`、`actor_user_id`、`department_id`；`/models` 的 `provider_id`（另：價格的模型不存在 404、重複模型代碼 409）；`/gateway/chat` 的 `project_id` 回 400 `INVALID_PROJECT_ID`，在預留與呼叫供應商之前。部門欄位的檢查放在範圍檢查之後，MANAGER 對範圍外的部門不論存不存在都是 403。防線 `app/core/reference_errors.py`：漏到 API 的 `*_fkey_tenant` 外鍵違反一律 400 `Invalid reference`，其他完整性錯誤仍是 500。
- 匯出與報表：`export_service.process_export_job` 只匯 `cost_ledger`，不含對話或訊息；沒有其他端點讀 `assistant_conversations`／`assistant_messages`（`grep`）；稽核列見 MS-D141；worker 的 180 天遮罩不讀出內容。
- 沒改（範圍外）：專案寫入的角色（審核者 Y N-2，O23）、專案歸屬（N-4，M1b）、匯出不看範圍（N-5，M1b）、advisory lock 鍵（N-7）、W01／W02 存活變異（N-8；合併註：`m1-foundation` 的 MS-D137 另加了殺 W01、W02 的測試，本區塊沒改）。
- 測試：`backend/tests/test_m1_assistant_scope_live.py`（6 個，真實 PostgreSQL；租戶 B 的列以超級使用者寫入、結束時刪除）、`backend/tests/unit/test_m1_reference_errors.py`（3 個）。
- 反向對照：新 live 測試放到 `e6ee10f` 原樣跑：**5 failed、1 passed**（通過的是 `test_out_of_scope_departments_stay_403_whatever_the_id`，它守的是「新檢查不新增 oracle」，修正前本來就成立）。變異 N1-01～N1-12（每次重啟 API、結束還原並比對）全部被抓到，含審核者 Y 的 Y15。
- 原始輸出：task notes `m1-raw/n1/`。

## 4f. S7 的內容（歸屬修正，MS-D30；2026-12-22）

依 SAI-MS v1.2.0-rc.3 計劃書 §25.3「擴充既有表」（`resource_usage_events`：`recording_actor_id`、`attribution_status`）、§25.4「MS-D30 修正與歷史資料遷移」第 1～4 步、不變式 25.1-4（未知歸屬保持未知）。分支 `m1-foundation`，從 `dbfdf55` 往上加 commit。

- 規格 HOLD 的檢查（`sai-rescore-2026-12-22/SAI-rescore-decision-record.md`）：H-1～H-4、M-2、M-5、M-6 與粗體的 M-1、M-10 都不碰 `resource_usage_events` 的歸屬欄位與 §25.4；本批沒有改登入、MFA、雙人覆核、邀請、復原、寄信、session 撤銷、SSO、Gateway 去重或對帳。沒有因 HOLD 而略過的部分。
- 第 1 步（程式）：`POST /resource-usage-events` 的 `actor_user_id = actor_user_id or actor.id` 改成照原樣存；沒給使用者 → NULL、UNKNOWN；ADMIN／FINANCE 指定 → REPORTED（MANAGER 指定照舊 403）；記錄者存在 `recording_actor_id`；這條匯入路徑不寫 VERIFIED（它證明不了是誰用的，O33）；用戶端送 `recording_actor_id` 或 `attribution_status` 回 422；稽核列多記 `actor_user_id`、`recording_actor_id`、`attribution_status`。讀取模型多這兩欄（OpenAPI 快照只多這兩欄）；前端列表顯示「歸屬」與「記錄者」。
- 第 2 步（新 migration `e7a0c3d8b567`，歷史 migration 未改，`e6f9b2c7a456` 已加進逐檔 SHA-256 比對）：
  - 欄位＋記錄者的租戶複合外鍵 `(tenant_id, recording_actor_id) → users (tenant_id, id)`（名稱 `…_fkey_tenant`，漏到 API 時同 MS-D142 回 400）。
  - 逐租戶分類（表擁有者在 FORCE RLS 下，所以每個租戶在自己的 `app.tenant_id` 下分類，結束後還原原本的設定）：記錄者 = 該事件 RESOURCE_USAGE_EVENT_CREATE 稽核列（`resource_type` = `resource_usage_events`、`resource_id` = 事件 id，多筆取最早）的 actor；使用者 NULL → UNKNOWN；使用者 ≠ 記錄者 → REPORTED；相同 → LEGACY_UNVERIFIED。規格只寫了有稽核列的兩種情況；**沒有稽核列、或稽核列沒有 actor → LEGACY_UNVERIFIED、記錄者 NULL**（較嚴讀法，O32）。
  - 加外鍵時，非 superuser 的表擁有者驗證外鍵的查詢也受 FORCE RLS 管，沒有 `app.tenant_id` 會報錯（測試第一次跑就在「表擁有者」情境失敗才發現）；新欄位當下每列都是 NULL，所以那一句以 nil UUID 執行再還原，沒有要驗證的值。
- 第 3 步：不刪任何列，`actor_user_id` 原值保留。資料庫 CHECK：狀態只能是四個值；UNKNOWN 若且唯若沒有使用者；REPORTED 必有記錄者；新寫入與更新的列必有記錄者（`CHECK … NOT VALID`：PostgreSQL 對新列與被更新的列檢查、不回頭檢查第 2 步分類的舊列，O34）。「分攤時視為 UNATTRIBUTED」要等 M2 的分攤；M1 沒有任何依人彙總 `resource_usage_events` 的報表或分攤（靜態測試 `test_no_report_attributes_resource_usage_events_to_a_person` 在新讀取者出現時失敗）。
- 第 4 步（計數報告）：報告含每個租戶的筆數與金額，所以 migration 先檢查報告表 `tenant_migration_snapshots` 在平台表清單裡、且四個執行期角色對它沒有任何權限，否則拒絕、什麼都不改。`public.usage_attribution_counts()`（只有擁有者能執行）算交易租戶每個狀態的筆數、`total_tokens`、各幣別 `estimated_cost_usd` 精確合計（0 也列）。分類前後每個租戶的筆數與各幣別總額必須相等、每個狀態加總等於全表，否則「Refusing to migrate」、整批不 commit。每個租戶的報告連同 SHA-256 存進 `tenant_migration_snapshots`（revision `e7a0c3d8b567`，平台表，執行期角色讀不到）。`python -m app.cli attribution-report` 印出報告、雜湊是否相符、部署租戶現在的重算（README）。實際數字要在有資料的部署跑完 migration 後由 Owner 檢查；本分支的測試資料不是正式資料。
- 測試（本機 PostgreSQL 16.15、Python 3.13）：
  - `tests/unit/test_m1_attribution.py`（9 個）：MS-D30 原 known-defect 測試反轉斷言（原測試在 `dbfdf55` 通過＝重現證據，本分支從 `tests/known_defects/test_kd_unit.py` 移除）；ADMIN、FINANCE 指定 → REPORTED；指定自己也只是 REPORTED；用戶端不能設記錄者或狀態；匯入路徑沒有 VERIFIED；四個狀態；沒有依人讀取的程式。
  - `tests/test_m1_attribution_live.py`（10 個，真實 PostgreSQL）：API：ADMIN、FINANCE、MANAGER 不給使用者 → NULL、UNKNOWN、記錄者是自己，資料庫列與稽核列一致；ADMIN、FINANCE 指定 → REPORTED；MANAGER 指定 → 403 且沒有寫入；送狀態或記錄者 → 422 且沒有寫入。資料庫（`ms_app`）：有使用者卻 UNKNOWN、沒有使用者卻 REPORTED／VERIFIED／LEGACY、規格外的狀態、沒有記錄者、REPORTED 沒有記錄者都 23514；NULL 狀態 23502；別的租戶或不存在的記錄者 23503；既有列改成不一致也被擋；計數函式與報告表執行期角色 42501。歷史分類：在 `e6f9b2c7a456` 寫 10 種情境（含兩筆稽核取最早、別的 action、別的 resource_type、同 id 文字的無關稽核列、USD 與 TWD、6 位小數），分別以 superuser 與非 superuser 表擁有者遷移：每種情境的狀態與記錄者正確；原有欄位逐列 md5 不變；報告與測試自己的計數完全相等、SHA-256 相符；downgrade 後整張表 md5 與遷移前相同、報告列刪除；再 upgrade 報告相同；CLI 印出同一份報告、竄改報告後結束碼 1；執行期角色對報告表有權限時 migration 拒絕且沒有改任何東西。
  - 既有測試的修改（沒有放寬斷言）：head 常數改 `e7a0c3d8b567`（`test_round3_live`、`test_credential_lifecycle_live`、`test_m1_runtime_roles_live`、`unit/test_startup_round3` 多一條 down_revision 檢查）；`test_m1_tenant_migration_live` 的 `NEW_REVISIONS` 加本 revision（空庫與 10 萬列庫各 up/down/up）、快照列數 2 → 3 並檢查第三列是涵蓋全部 M0 事件的計數報告；`m1_tenant_fixtures.FIXED_VALUES` 給 `attribution_status` 一個符合 CHECK 的值；`init_db.LEGACY_SCHEMA_MARKERS` 加本 revision 的標記。
- 反向對照（NC29～NC39 在 `2be0d4b`、NC40 在加上報告表檢查的 commit 的獨立 worktree 改一處、跑對應測試、還原並確認工作樹乾淨；原始輸出在任務筆記 `m1-raw/s7s8/nc/`）：

| # | 拿掉的修正 | 結果 |
| --- | --- | --- |
| NC29 | 改回 `actor_user_id or actor.id`（狀態一律 REPORTED） | 單元 2 個失敗（MS-D30 回歸、匯入路徑檢查） |
| NC30 | CHECK「UNKNOWN 若且唯若沒有使用者」 | 資料庫限制測試失敗 |
| NC31 | 記錄者的外鍵改回單欄 `users (id)` | 資料庫限制測試失敗（別的租戶的記錄者被接受） |
| NC32 | 分類時不設每個租戶的 `app.tenant_id` | 「表擁有者」情境失敗（superuser 情境照常通過，所以兩個情境都要） |
| NC33 | 有稽核列就標 REPORTED（不比對使用者與記錄者） | 兩個歷史分類情境都失敗 |
| NC34 | 多筆稽核列取最新而不是最早 | 兩個歷史分類情境都失敗 |
| NC35 | 不過濾稽核列的 action 與 resource_type | 兩個歷史分類情境都失敗 |
| NC36 | 用戶端可送 `attribution_status`、`recording_actor_id` | 單元 2 個失敗 |
| NC37 | CHECK「新列必有記錄者」 | 資料庫限制測試失敗 |
| NC38 | 報告不列 0 筆的狀態 | migration 自己的守恆檢查拒絕（空庫也拒絕），4 個測試失敗或錯誤 |
| NC39 | 沒有稽核列的舊列標 REPORTED | 兩個歷史分類情境都失敗（另被 CHECK「REPORTED 必有記錄者」擋下） |
| NC40 | 寫報告前「報告表沒有執行期角色的權限」檢查 | 「報告不寫到執行期角色讀得到的地方」測試失敗 |

## 4g. S8 的內容（受控登記與最小資源契約，資料庫層；2026-12-22）

依 SAI-MS v1.2.0-rc.3 計劃書 §25.2（契約 → 承載位置）、§25.3「受控登記」「擴充既有表」（`ai_accounts`、`ai_account_access_grants`、`api_keys`）、§25.9 M1「最小且穩定的資源契約」。新 migration `e8b1d4f0a789`（歷史 migration 未改；`e7a0c3d8b567` 已加進逐檔 SHA-256 比對）。

- 規格 HOLD 的檢查：本批**只做資料庫契約**，沒有任何端點讀寫新欄位或登記項目。原因兩個：(1) 提出與核准登記項目的是「平台層的管理角色」與「Owner 或 Owner 指定的平台審核者」，平台身分（MS-BE-027 的 `/platform/v1`、平台 IdP）還沒建；(2) 舊的 `ai-accounts`（憑證與授權）、`api-keys` 寫入端點在 SAI 重評的 H-1 修法裡要關閉（未啟用的候選版第 P6.9.5 節），HOLD 期間不在這些端點加欄位。因 HOLD 略過：租戶在 `POST`／`PATCH /ai-accounts`、`/api-keys`、授權端點選用資源類型、資源池、歸屬能力、授權主體與期間的 API 與畫面。M-1（同一把 key 的 Gateway 外用量）會用到 `api_keys.ai_account_id`、`attribution_capability`，本批只建欄位，不改去重行為。
- 登記表 `resource_registry_entries`（平台表；§25.3 讓建表的 phase 決定一張共用表或各自一張，這裡用一張）：欄位照 §25.3（`registry_kind`、`code`、`version_no`、`status`、`definition_json`、`definition_hash`、`implementation_ref`、`proposed_by`、`approved_by`、`approved_at`；UNIQUE(`registry_kind`,`code`,`version_no`)）；計量維度的 `unit`、`value_kind`、`aggregation` 放在 `definition_json`，以 CHECK 限定規格的值。規則以 CHECK 與 trigger 在資料庫強制，對所有角色的一般 SQL（含擁有者與 superuser）［2026-12-23 更正（審核者 AA F3，MS-D151）：原文「對所有角色（含擁有者與 superuser）」寫過頭了：trigger 的規則（不改、不刪、只能 PROPOSED 新增、狀態轉換）superuser 以 `session_replication_role = replica`、擁有者以 `DISABLE TRIGGER` 可以關掉；CHECK 的規則不受影響。`eb2e5c8d3a12` 加 `resource_registry_verify()` 由維運工作偵測，見第 4i 節］：
  - 只能以 PROPOSED 新增、新增時不能帶核准；`definition_hash` 必須是 `definition_json` 的 SHA-256（沒給就算、給錯拒絕）。
  - PROPOSED → ACTIVE 要有核准者，核准者不能是提出者（忽略大小寫與前後空白）；ACTIVE → DEPRECATED；其他轉換都拒絕。
  - 類型、代碼、版本、定義、雜湊、`implementation_ref`、提出者、核准紀錄一旦寫入就不改（「語意改變就發新 `version_no`」）；不能刪、不能 TRUNCATE（用 DEPRECATED）。
  - `implementation_ref` 只有計價策略有，而且計價策略一定要有（「程式實作加登記項目才能使用」）。
  - 執行期角色（`ms_app`、`ms_worker`、`ms_maintenance`、`ms_platform`）對這張表沒有任何權限（P6.10：沒有執行期角色讀得到的全域表；migration 寫入前檢查，有就拒絕）；`ms_app`、`ms_worker` 只能經 `registry_active_entries(kind)`（SECURITY DEFINER）讀 ACTIVE 項目（「租戶只能選用 ACTIVE 項目，不能自行登記」）。
- 初始項目：§25.2 的 6 個資源類型 API、SUBSCRIPTION、SEAT_PLAN、CREDIT_PACK、COMPUTE、MEDIA，版本 1、ACTIVE；提出者記「規格 §25.2」、核准者記「Owner 2026-12-12 核准 §25」（O35）。規格沒有列初始的計量維度或計價策略，所以沒有。
- 擴充既有表：`ai_accounts`：`resource_kind_code`／`resource_kind_version`、`pool_kind`（INDIVIDUAL／SHARED）、`owner_subject`、`payer_subject`、`attribution_capability`（PER_USER／PER_KEY／AGGREGATE_ONLY）；`ai_account_access_grants`：`subject_type`（USER／SERVICE_ACCOUNT）、`is_named_seat`、`valid_from`／`valid_to`（`valid_to > valid_from`）；`api_keys`：`ai_account_id`（租戶複合外鍵到 `ai_accounts`）、`attribution_capability`、`resource_kind_code`／`resource_kind_version`。新的或改過的資源類型引用必須是 ACTIVE 的 RESOURCE_KIND 項目（23503）；項目改成 DEPRECATED 後，已經引用的列保留、改那一列的其他欄位照常，新的引用被拒（「只禁止新引用」）；只給代碼或只給版本被 CHECK 拒絕。
- 步驟 0 的快照函式：`tenant_migration_snapshot()`（`e1a4c7d2b901`）把 `public` 裡不在**它那份**平台表清單的表都當租戶表數列；本 revision 之後呼叫 `tenant_migration_verify()`（遷移測試會）就把登記表算進去、和存下的步驟 0 快照不符。完整 native 檢查第一次跑（`d93a85b`）兩個遷移測試因此失敗（`m1-raw/s7s8/native-run3-d93a85b-before-snapshot-fix.log`）；本 revision 以自己的平台表清單重新定義這個函式，downgrade 放回 `e1a4c7d2b901` 的定義（歷史檔沒改）。
- 既有資料：M0 的資料沒有任何東西說明一列是哪種資源、哪種資源池、誰付款、能歸屬到多細，不變式 25.1-12 不准捏造，所以都留 NULL（未知）；只有授權的 `subject_type` 是 USER（每一筆授權都有 NOT NULL 的 `user_id`，是事實）。`owner_subject`、`payer_subject` 的格式規格沒寫，只擋空白（O37）。
- 沒做（列 Owner 問題或之後的批次）：驗收 1（O36）；登記、核准、選用的端點與畫面（MS-BE-027、HOLD）；計價策略的程式登記（M1 沒有計價策略項目，`implementation_ref` 指到的程式要等第一個策略）；平台核准者的身分（現在是文字，提出者 ≠ 核准者只比字串，O38）。
- 測試（本機 PostgreSQL 16.15）：`tests/test_m1_registry_live.py`（20 個，真實 PostgreSQL，兩個租戶、以遷移工作建庫）：初始 6 個項目；14 種不合規的新增（含新增就 ACTIVE 且帶核准、雜湊不符、重複、規格外的類型、版本 0、代碼含空白、非計價策略帶 `implementation_ref`、計價策略沒有、計量維度缺單位或用規格外的彙總、數值類型、定義不是物件）對 superuser 也拒絕；核准與生命週期（自己核准、換大小寫自己核准、沒有核准者、未核准就 DEPRECATED、核准卻留 PROPOSED、改定義／雜湊／版本／代碼／類型／提出者／核准者、退回 PROPOSED、刪除、TRUNCATE、DEPRECATED 再 ACTIVE 都拒絕；新版本可以）；四個執行期角色讀寫刪都 42501、只有 `ms_app`、`ms_worker` 能呼叫 `registry_active_entries` 而且看不到 PROPOSED；租戶列的引用規則（不存在的版本、不存在的代碼、PROPOSED、ACTIVE 的計量維度當資源類型都 23503；DEPRECATED 保留舊引用）；新欄位的值（規格外的值 23514、空白主體、反向期間、NULL 主體類型 23502、別的租戶或不存在的資源池 23503）；既有列留 NULL。
  - 既有測試的修改（沒有放寬斷言）：head 常數改 `e8b1d4f0a789`；`NEW_REVISIONS` 加本 revision；平台表清單加 `resource_registry_entries`（`app/db/tenancy.py`、`tests/m1_tenant_fixtures.py`）；`unit/test_m1_tenancy.py` 的「同一份平台表清單」改成「每個 M1 revision 列的是**那個 revision 當下**存在的平台表，最新的 revision 列的等於程式的清單」（歷史 migration 不能改，所以舊 revision 的清單不會有新表；仍是逐字完全相等的比對）；`init_db.LEGACY_SCHEMA_MARKERS` 加本 revision 的標記。
- 反向對照（在本批 commit 的獨立 worktree 改一處、跑 `tests/test_m1_registry_live.py`、還原並確認工作樹乾淨；原始輸出在任務筆記 `m1-raw/s7s8/nc/`）：

| # | 拿掉的修正 | 結果 |
| --- | --- | --- |
| NC41 | trigger 的「項目不改」檢查 | 1 個失敗（生命週期） |
| NC42 | CHECK「核准者不是提出者」 | 1 個失敗 |
| NC43 | `registry_active_entries` 也回 PROPOSED／DEPRECATED | 1 個失敗 |
| NC44 | 寫入前的執行期角色權限檢查，並給 `ms_app` SELECT | 1 個失敗（執行期角色讀得到） |
| NC45 | 引用檢查不看 ACTIVE | 1 個失敗 |
| NC46 | `api_keys.ai_account_id` 外鍵改成單欄 | 1 個失敗（別的租戶的資源池被接受） |
| NC47 | 計量維度 CHECK 不加 `coalesce`（缺 key 時 CHECK 是 NULL、會通過） | 1 個失敗。這是第一次跑測試時就找到的錯（缺單位的計量維度被接受），修好後保留成反向對照 |
| NC48 | trigger 的「只能以 PROPOSED 新增」檢查 | **第一次沒有抓到**（CHECK 已擋「ACTIVE 沒有核准者」，沒有測「ACTIVE 且自己帶核准」）；補一個情境後 1 個失敗（`nc48-first-run-not-caught.txt`、`nc48.txt`） |
| NC49 | 不重新定義步驟 0 的快照函式（即修正前的 `d93a85b`） | 完整 native 檢查 2 個遷移測試失敗（`test_backfill_interrupted_and_resumed_gives_the_same_result`、`test_steps_2_4_and_6_downgrade_and_upgrade_again_and_step_5_still_holds`：「the data differs from the pre-migration snapshot」） |

## 4h. 審核 Z 補修（審核者 Z 審 `dbfdf55` 的 Z-0～Z-5；MS-D144～D148；2026-12-22）

依 SAI-MS v1.2.0-rc.3 P4 S-023B（`department.write`、`project.write` 只給 ADMIN、TENANT_OWNER）、附錄 P EP-C4、MS-BE-011、P6.10（資料庫角色、認證前函式不收租戶參數）。從 `1ce9c28` 接著加 commit；只加一個新 migration `e9c2f5a1b890`（歷史 migration 沒改；`e8b1d4f0a789` 加進逐檔 SHA-256 比對）。規格 HOLD 的功能（登入／MFA／舊 API、邀請、復原、寄信、撤銷、雙人覆核、SSO）沒碰。

- Z-0／MS-D144（Medium，= 審核者 Y N-2）：`POST`／`PATCH /projects` 改 `require_roles(ADMIN)`，與部門（MS-D129）相同。角色檢查在讀專案與查 body id 之前，MANAGER 對任何 id 都是同一個 403，`owner_user_id` 的存在 oracle 隨之消失。O23 更新。
- Z-1／MS-D145（Low）：執行期登入帳號、目標角色與它能切換到的每個角色不得有 SUPERUSER、BYPASSRLS、REPLICATION、CREATEROLE、CREATEDB；帳號對任何角色不得有 ADMIN OPTION。README、runbook 第 6 節、威脅模型同步。
- Z-2／MS-D148（測試）：只擁有一張表的 `ms_app` 成員的啟動測試（殺 Z18）。
- Z-3／MS-D146（Info）：新 migration `e9c2f5a1b890`：`ms_runtime_tenant_start_facts()` 不收參數，只回答目前交易的租戶（`app.tenant_id`），而且只對 `ms_app`、`ms_worker` 的帳號；舊的 `ms_runtime_start_facts(uuid)` 收回執行期角色的 EXECUTE（保留當 `e6f9b2c7a456` 的 schema 標記）。`init_db.LEGACY_SCHEMA_MARKERS` 加新標記。殘留見 MS-D146（與 RLS 同樣信任 `app.tenant_id`，MS-BE-031 前）。
- Z-4／MS-D148（測試）：外鍵兜底 handler 在真正的 `app.main.app` 上的單元與 live 測試（殺 Z05）。
- Z-5／MS-D147（Info）：不能執行啟動檢查函式（42501）的帳號以角色問題拒絕，不再說 schema 太舊。
- 照指示沒改：Z-6（CLI 擁有者帳密 O28、compose 單一 `.env` O24，已補記）、Z-7（`approval_requests.target_id` 不是外鍵，審核者 Y N-4，M1b）。
- 既有測試的修改（沒有放寬斷言）：head 常數改 `e9c2f5a1b890`（`test_startup_round3`、`test_round3_live`、`test_credential_lifecycle_live`、`test_m1_runtime_roles_live` 兩處）；`NEW_REVISIONS` 加本 revision；`test_m1_runtime_roles_live.py` 的參數化表加 8 組、每組多斷言訊息不含「older schema」。
- 反向對照（本機 PostgreSQL 16.15、Python 3.13；原始輸出在任務筆記 `m1-raw/z/`）：

| # | 拿掉的修正 | 結果 |
| --- | --- | --- |
| NC50 | 專案寫入改回 ADMIN＋MANAGER（＝ `1ce9c28`） | `test_m1_project_write_live.py` 2 個失敗（MANAGER 改名 200；11 種答案而不是 1 種） |
| NC51 | 角色屬性檢查 | 9 個失敗（REPLICATION、CREATEROLE、CREATEDB、worker REPLICATION、經中間群組、維運帳號 CREATEROLE、`ms_app` 本身 3 種） |
| NC52 | ADMIN OPTION 檢查 | 1 個失敗 |
| NC53 | 新函式不限 `ms_app`／`ms_worker` 帳號 | 1 個失敗（維運帳號得到租戶答案） |
| NC54 | 不收回舊函式的 EXECUTE | 1 個失敗（執行期帳號仍能問任意 id） |
| NC55 | 新函式不看 `app.tenant_id`（有任何租戶就 true） | 1 個失敗（不存在的租戶得 true） |
| NC56 | 啟動檢查不設交易租戶 | 1 個失敗（部署租戶不存在時沒有拒絕） |
| NC57 | 42501 與 42883 同樣處理（Z-5 修正前） | 1 個失敗（`ms_platform` 帳號訊息） |
| NC58 | 變異 Z18（拿掉「擁有資料表」檢查） | 1 個失敗（`tableowner` 組） |
| NC59 | 變異 Z05（`app/main.py` 不註冊外鍵兜底 handler） | 2 個失敗（單元、live） |

另以 `1ce9c28` 原樣跑新的測試檔：`test_m1_project_write_live.py` 2 failed／1 passed；`test_m1_runtime_roles_live.py` 13 failed／27 passed（Z-1 的 10 組、Z-3、Z-5 各 1，另 1 個是 head 常數；`tableowner` 組在 `1ce9c28` 本來就通過，它保護的是 Z18 這種回歸）。

## 4i. 審核 AA 補修（審核者 AA 審 `1ce9c28` 的 F1～F7；MS-D149～D155；2026-12-23）

依 SAI-MS v1.2.0-rc.3 計劃書 §25.1（不變式 4、12）、§25.2、§25.3「受控登記」「擴充既有表」、§25.4「MS-D30 修正與歷史資料遷移」第 2、4 步、附錄 P P6.10。從 `e6377c0` 接著加 commit；兩個新 migration `ea1d4b7c2f01`、`eb2e5c8d3a12`，歷史 migration 一個都沒改（`e7a0c3d8b567`、`e8b1d4f0a789`、`e9c2f5a1b890` 照舊；`e9c2f5a1b890` 加進逐檔 SHA-256 比對）。規格 HOLD 的功能（`sai-rescore-2026-12-22`：舊 API、登入／MFA、復原、邀請、寄信、撤銷、雙人覆核、SSO、Gateway 去重）沒碰，也沒有加任何端點。

- F2／MS-D149（Medium）：`ea1d4b7c2f01`。
  - 計數函式明寫租戶：`usage_attribution_counts(p_tenant uuid)`（必給租戶；為了非 superuser 擁有者，查詢時把 `app.tenant_id` 設成同一個租戶）、`usage_attribution_counts_scope(p_tenant, p_as_of)`（`tenant_id = p_tenant` 與 `created_at <= p_as_of`；NULL 租戶只用來辨認 superuser 的舊報告）；`e7a0c3d8b567` 的無參數函式保留名稱與權限，改成明確只算交易的租戶、沒有租戶就 22004。三個都只有擁有者能執行。
  - 重新驗證 `e7a0c3d8b567`（每一句都明寫租戶）：舊報告必須恰好一列且 SHA-256 相符；每個租戶重算 `e7a0c3d8b567` 分類過的列（`created_at <=` 舊報告的 `taken_at`），存下的值必須等於「該租戶的重算」（擁有者或單一租戶跑的，`MATCHES_THE_TENANT`）或「全部租戶的重算」（superuser 的缺陷，`COUNTED_ALL_TENANTS`），都不是就拒絕；舊報告沒有的租戶不能有那時的列。
  - 以租戶自己的稽核列（寫於 `taken_at` 之前）重新套用 §25.4 第 2 步：superuser 缺陷唯一會默默留下的錯（最早的配對稽核列是別租戶、沒有 actor 的列，所以沒有記錄者）改正；其他不一致（例如記錄者被換成別人）拒絕。superuser 遇到別租戶「有 actor」的稽核列時，`e7a0c3d8b567` 本身在外鍵中止、什麼都沒改（那一版不能改，路徑見 runbook 第 7 節）。
  - 守恆：改正前後每個租戶的列數與各幣別精確合計直接從表算，必須彼此相等、也等於新報告各狀態的加總（這個檢查能失敗：測試用 trigger 移動金額時拒絕）。
  - 新報告（revision `ea1d4b7c2f01`，含 SHA-256，寫入前同樣檢查四個執行期角色對報告表沒有權限）每個租戶記 `at_e7a0c3d8b567`（改正後）、`now`（含之後寫入的列）、舊報告是哪一種、改正的列（id、原值、新值）；`e7a0c3d8b567` 的報告原樣保留當證據。downgrade 依新報告把改正的列放回原值（之後被改過就拒絕）、刪新報告、還原 `e5e8a1b6f345` 的權限與 `e7a0c3d8b567` 的函式。
  - CLI `attribution-report`：重算改成自己的 SQL、每個 FROM 明寫部署租戶（`e7a0c3d8b567` 的資料庫上也能跑），多印 `verified`（新報告與雜湊是否相符）。
- F1／MS-D150（Medium）：`ea1d4b7c2f01`：收回 `ms_app`、`ms_worker` 的表 UPDATE，再對三個歸屬欄位以外的欄位授 UPDATE；trigger 讓擁有者與 superuser 以外的角色只能新增 UNKNOWN、REPORTED，不能改三欄（42501）。兩道各自有測試（暫時把欄位權限加回時 trigger 仍擋）。
- F3／MS-D151（Low）：文件更正（上面 4g、威脅模型、測試檔開頭）；`eb2e5c8d3a12` 的 `resource_registry_verify()`（只讀、`ms_maintenance`）由 `python -m app.maintenance` 在分區維護後執行，有發現就結束碼 1。這是偵測：能關 trigger 的人也能改函式；非初始項目被退回 PROPOSED 查不出來（核准一併清掉時 CHECK 允許）。預防（登記表擁有者與遷移者分開、核准進平台稽核）屬 MS-BE-027。
- F4／MS-D152（Low）：`eb2e5c8d3a12`：`ms_text_normalized()`、`ms_text_is_blank()`（Unicode White_Space 與 Default_Ignorable_Code_Point；IMMUTABLE；資料庫必須是 UTF8，否則拒絕升級）；提出者、核准者、`implementation_ref`、計量維度 `unit`、`owner_subject`、`payer_subject` 的空白檢查與「正規化後核准者 ≠ 提出者」都是新 CHECK（驗證既有列）。O38 不變（同一人兩個名字、全形或相似字）。
- F5／MS-D153（Low）：`eb2e5c8d3a12` 加 CHECK `approved_at >= proposed_at`；新測試殺 AA 的 6 個存活變異（MA、MB、ME、MC、MI、MK），變異重跑紀錄在任務筆記 `m1-raw/aa/mutation/`。ME 在新列上與「必有記錄者」重複，測試改從「已分類的舊列」證明它不是多餘的。
- F7／MS-D154（Low）：`eb2e5c8d3a12`：`TENANT[:<uuid>]`、`USER:<id>`、`DEPARTMENT:<id>` 形式的主體必須屬於這一列的租戶（23503）；SERVICE_ACCOUNT 授權不能帶 `user_id`，而 `user_id` 是 NOT NULL，所以在 O37 之前寫不出 SERVICE_ACCOUNT 授權（O37 更新）。
- F6／MS-D155（Low）：runbook 第 7 節（停機估計、磁碟、遷移後 VACUUM；本批 100 萬列重跑的數字）。
- 既有測試的修改（沒有放寬斷言）：head 常數改 `eb2e5c8d3a12`（`test_startup_round3` 多兩條 down_revision 檢查、`test_round3_live`、`test_credential_lifecycle_live`、`test_m1_runtime_roles_live` 三處）；`NEW_REVISIONS` 加兩個新 revision；`M1_S3S4_MIGRATIONS` 加 `e9c2f5a1b890`；`test_m1_tenant_migration_live` 快照 3 → 4 列並檢查新報告；`test_m1_attribution_live.py::test_the_database_refuses_fabricated_or_hidden_attribution`：`ms_app` 寫 VERIFIED、LEGACY 與改三欄改成 42501（更嚴），原本以 `ms_app` 證明的 CHECK 改以 superuser 證明（仍 23514）；`test_m1_registry_live.py::test_the_new_columns_keep_the_spec_values_and_the_pool_reference_stays_in_the_tenant`：`DEPARTMENT:1` 改成本租戶真的部門 id、SERVICE_ACCOUNT 授權移到拒絕清單（更嚴）；`init_db.LEGACY_SCHEMA_MARKERS` 加兩個標記。
- 在 `e6377c0` 的重現：`m1-raw/aa/repro-e6377c0-vs-new.txt`（F1、F2、F3、F4、F5、F7 的每一種攻擊在 `e6377c0` 成功、修正後被拒）；三個新測試檔放到 `e6377c0` 上跑：25 failed、4 errors、10 passed（通過的 10 個是測歷史 migration、殺變異用的測試，它們在 `e6377c0` 本來就該通過，證據是變異重跑）。
- 反向對照（在本批 commit 的獨立 worktree 改一處、跑對應測試、還原並確認工作樹乾淨；原始輸出在任務筆記 `m1-raw/aa/nc/`）：

| # | 拿掉的修正 | 結果 |
| --- | --- | --- |
| NC60 | 重新分類也配對別租戶的稽核列 | 兩個租戶的測試失敗（superuser 情境） |
| NC61 | 計數函式不帶租戶條件 | 1 個失敗、1 個錯誤 |
| NC62 | 不改正 superuser 分錯的列 | 1 個失敗 |
| NC63 | 接受任何舊報告 | 1 個失敗（金額被改後仍升級） |
| NC64 | 逐幣別守恆檢查不拒絕 | 1 個失敗。第一次的改法（`IF false AND …`）測試照常通過：那是改錯了（SQL 優先順序讓其他條件照算），不是檢查失效；改成把 RAISE 換成 NOTICE 後失敗（`nc/NC64.txt` 有記） |
| NC65 | downgrade 不放回改正的列 | 1 個失敗（表的 md5 不同） |
| NC66 | 不收回三欄的 UPDATE | 3 個失敗（欄位權限測試；攻擊測試仍被 trigger 擋住的部分照常） |
| NC67 | 不建歸屬 trigger | 3 個失敗 |
| NC68 | CLI 重算不帶租戶 | 1 個失敗 |
| NC69 | 正規化不去 Default_Ignorable | 6 個失敗 |
| NC70 | White_Space 只有 ASCII | 8 個失敗 |
| NC71 | 拿掉 `approved_at >= proposed_at` | 2 個失敗 |
| NC72 | 不建主體 trigger | 2 個失敗 |
| NC73 | 拿掉 SERVICE_ACCOUNT 的 CHECK | 2 個失敗 |
| NC74 | 登記檢查不重算雜湊 | 1 個失敗 |
| NC75 | 維運工作不跑登記檢查 | 1 個失敗 |

## 5. M1 結束的證據（exit evidence）

對照 SAI 的驗收項與凍結的閘門規則：

1. §25.9 M1 驗收 1、驗收 10 的 auto 測試在受審 SHA 上 PASS（`docs/SAI.md` 第 16.2 節）。
2. 先修 3 項（第 16.6 節）：MS-BE-011 F M-1 回歸測試 PASS；MS-BE-045 三個 auto 的輸出附在閘門報告（review）；M0 S1 `?password=` 回歸重跑 PASS。
3. 附錄 P 第 P0.3 節：M1 所有 Must＋Should 的驗收 PASS（Should 只能由 Owner 書面豁免）；沒有未登記的 Critical／High；門檻沒有在觀察到失敗後調低（第 14 節第 8 條）。
4. 安全不變式 SI-1～SI-7 成立（第 20.2 節 (c)）：特別是 SI-1（沒有任何多租戶部署）、SI-3（RLS 與跨租戶負面測試 PASS 前不存在第二個租戶）。
5. MS-QA-002：受審 SHA 的 CI 9 類 job 全部 success。
6. MS-QA-006 與第 11 節：兩位新的獨立審核員審同一個不可變的最終 SHA，依 Owner 凍結的 M1 計分表（O10）打分；沒有大量 xfail、skip、刪測試或放寬斷言（第 14 節第 7、8 條）。
7. MS-QA-001：本檔第 2 節每條標完成的需求都有測試路徑與證據。
8. MS-PRD-005 抽查；MS-PRD-017 的探索紀錄或 Owner 書面豁免。
9. `docs/Known_Defects.md`：phase 為 M1 的列都已修（有回歸測試與反向對照），或由 Owner 明確改期。
10. 停在 Owner Gate：不合併 `main`、不部署（第 9、12 節）。

## 6. Owner 要做的決定（M1 結束前）

| # | 決定 | 擋住什麼 | 必須決定的時點（SAI） |
| --- | --- | --- | --- |
| O0 | §20.2 總規則 2 的讀法 | — | 不再擋（PX-1、PX-2、PX-14 已決定）；S1 的讀法仍請 Owner 在審 S1 時確認 |
| O1 | PX-1 TENANT_OWNER 角色 | — | **已決定 A**（Owner 2026-12-20T14:07:22Z「三個都照建議」） |
| O2 | PX-2 瀏覽器認證方式 | — | **已決定 A**（同上） |
| O3 | PX-14 租戶網址模型 | — | **已決定 A**（同上；自架單租戶用單一網域） |
| O4 | v1.2.1-rc.1：修 V-1 → 新候選 → 審查 → 核准版本號＋完整 SHA；並確認 OC-2、OC-3、OC-4 | MS-BE-046 | M1 閘門前 |
| O5 | OC-1（P6.6「帳號＋來源」鎖定語意） | MS-BE-016、MS-D35 | M1 閘門前 |
| O6 | OC-5（自架正式環境 OB-P02、OB-P03 閘門前關閉） | MS-BE-043 的自架部分 | M1 閘門前 |
| O7 | PX-6／OC-7（M1b 放哪個閘門；MS-PRD-017 是否擋 M1 技術驗收），以及探索的接觸對象與花費，或書面豁免 | MS-PRD-017、M1 閘門範圍 | M1 閘門審查前 |
| O8 | K18：現有單一公司部署何時移除 `/auth/register` | MS-BE-028、MS-D08 | M1 閘門（MS-BE-028 驗收） |
| O9 | 16 字元以上可猜殘留與外洩清單的可量測規則（例如只收產生的密碼、或固定題庫＋接受率門檻） | MS-BE-012 殘留、MS-D47、D100～D102、D121、D125 | M1 閘門前（Owner 2026-12-20 已決定放 M1） |
| O10 | 凍結 M1 計分表（分類、分數、必過項），第 11 節的規則才能套用 | MS-QA-006、M1 閘門 | M1 閘門審查前 |
| O11 | S1 審批範圍的讀法：範圍外的指派不擴大範圍；FINANCE 也看得到自己提出的申請；以申請人目前部門判斷 | S1 行為 | 審 S1 時 |
| O12 | K22：504 不盲重送（§11 較嚴讀法） | Gateway 契約 | M1 閘門前（第 20.2 節 (a)） |
| O13 | MS-QA-001 的「測試位置」「證據」欄放在哪：改 `docs/sai-p/P9_Traceability.md`（要 SAI 修正案）或留在本檔 | MS-QA-001 | M1 閘門前 |
| O14 | 角色、權限、供應商、模型、價格等目錄表現在是**租戶表**（每個租戶自己一份、RLS），不是平台共用目錄。較嚴；代價是每個新租戶要自己的 seed，平台不能統一更新官方模型目錄。另一個選項是平台目錄表（`ms_app` 只讀、不含租戶資料），要規格寫明哪些表 | 新租戶的建立（MS-PRD-012）、PLATFORM_OFFICIAL 目錄 | 第二個租戶出現前（MS-BE-031） |
| O15 | 規格的 `ms_app`／`ms_worker` 權限是 SELECT、INSERT、UPDATE；M0 程式會 DELETE `lava_task_bindings`、`lava_connections`（API）與 `usage_daily_summary`（worker 重建）。現在只對這 3 張表給 DELETE（保持 M0 行為的最小權限）。另一個選項是改成軟刪除、完全不給 DELETE | 權限表 | M1 閘門前 |
| O16 | ~~規格說 `ms_migrator` 只在遷移工作中連線、之後停用；現在 API 與 worker 啟動時自己跑 migration（MS-D34 的啟動鎖），所以遷移者的帳密也在 API、worker 程序裡。建議：另開「遷移工作」（compose 的一次性服務或 CLI），API、worker 只拿執行期帳號；會改部署方式~~ [2026-12-21：已照建議做，MS-D131、第 4d 節；剩下的營運部分見 O24] | 部署、`docs/Runbook_Backup_Restore.md` | M1 閘門前 |
| O17 | 規格說維運函式「第一行寫一筆平台稽核」；現在稽核寫在函式最後（同一個交易，才能記影響列數），函式失敗時稽核與動作一起回滾，沒有「做了沒記」的情況 | P6.10 維運函式 | 審 S4 時 |
| O18 | 「沒有 `tenant_id` 的工作拒絕執行並進死信」：現在這種工作根本寫不進去（NOT NULL＋RLS），所以執行 0 次、也沒有死信列；死信只發生在工作的租戶與交易不符時 | P6.10 驗收「每種背景工作投遞 1 個沒有 `tenant_id` 的工作」 | 審 S4 時 |
| O19 | 索引不用 CONCURRENTLY（第 4b 節） | 大表升級時的鎖 | 第一個有大量資料的正式升級前 |
| O20 | 規格要求每一步單獨 release、步驟 3 的「交易未設 `app.tenant_id`」指標連續 7 天為 0 才進步驟 6、先在預備環境跑完 e2e 才開 RLS；現在 5 個 migration 一次套用，指標沒有做（沒有指標系統，MS-BE-023 在 M1b） | 現有部署的升級流程 | 任何有正式資料的部署升級前 |
| O21 | API 與 CLI 在 MS-BE-031 之前一律用部署租戶（`DEPLOYMENT_TENANT_ID`）；SI-3 讓這等於唯一的租戶 | MS-BE-031 前的行為 | 審 S4 時 |
| O22 | `department.write` 依規格是 ADMIN、TENANT_OWNER；本系統還沒有 TENANT_OWNER，所以部門寫入只給 ADMIN（第 4c 節）。有 TENANT_OWNER 角色時是否補上 | 無（較嚴） | 新增 TENANT_OWNER 角色時 |
| O23 | ~~`POST`／`PATCH /projects` 仍給 MANAGER（規格 `project.write` 只給 ADMIN、TENANT_OWNER）；助理對話列表 FINANCE、SECURITY 看得到所有人的對話。是否在 M1 收緊~~ [2026-12-22：助理對話那一半已改（MS-D139，第 4e 節）。2026-12-22：專案那一半照規格改成只給 ADMIN（MS-D144，第 4h 節）：審核者 Z 證明 MANAGER 能把別部門的專案搬進自己部門後看到它，說明裡「不擴大可見範圍」不成立。剩下要 Owner 確認的只有：TENANT_OWNER 角色建立前 `project.write` 只有 ADMIN（同 O22）；若要讓 MANAGER 管自己部門的專案，要改 S-023B（規格修正案）] | 無（已照規格） | 審本批時 |
| O24 | [2026-12-22 補記：審核者 Z Z-6：compose 所有服務共用一個 `.env`，正式模式下 backend／worker 會被拒絕（fail closed），所以目前沒有可用的正式 compose 寫法；未改，待本題決定] P6.10「遷移結束後連線帳號停用到下次遷移」：程式不能停用自己的登入，現在寫成 DBA 步驟（`ALTER ROLE … NOLOGIN／LOGIN`，runbook 第 6 節 6a）；版本庫的 compose 是開發用的單一 `.env`，正式部署要自己分開遷移者與執行期的 env 檔。是否要附正式用的 compose override 或在 CI 驗證 NOLOGIN 流程 | 正式部署方式 | M1 閘門前 |
| O25 | SI-3 在資料庫以常數唯一索引強制，MS-BE-031 的 migration 才移除；跨租戶隔離測試在暫存資料庫自己移除它。確認這個讀法（另一個做法是收回 `ms_platform` 的 `tenants` INSERT，但平台 API 之後要用） | SI-3、MS-BE-027 | 審本批時 |
| O26 | 分區保留下限 12 個月取自附錄 P P7.2（K12 的上下限待 Owner 核准，下限不低於計劃書 §10 的 12 個月）。核准 K12 時確認；上限 36 個月是租戶設定（M5，EP-B7），維運函式不限上限 | MS-NFR-008（M5） | K12 核准時 |
| O27 | 分區不再於每次啟動建立：要排程 `python -m app.maintenance`（`ms_maintenance` 帳號），否則 3 個月沒有發版或排程時新的用量寫不進去（沒有 default 分區）。是否由 worker 以獨立連線定時呼叫，或接受營運排程 | 營運 | M1 閘門前 |
| O28 | [2026-12-22 補記：審核者 Z Z-6 確認同一件事，並補充擁有者密碼若放在 libpq 的 `PGPASSWORD`／`.pgpass`，執行期檢查看不到（Info，未改）] `python -m app.cli reset-password` 仍以 `DATABASE_URL`（表的擁有者，`SET ROLE ms_app`）連線；P6.10 字面是遷移者只在遷移工作連線。另一個做法是把 CLI 也當執行期程序（只給 `APP_DATABASE_URL`），代價是正式環境的密碼重設要另外發執行期帳號給操作者，且要改多個 live 測試檔（round3～7、credential lifecycle）的正式模式環境 | P6.10 `ms_migrator` | M1 閘門前 |
| O29 | （N1 區塊，原 O24，合併時改號）誰能讀別人的 Ask FinOps 對話：規格 EP-R1 只寫「本人」，現在所有角色（含 ADMIN、AUDITOR、SECURITY）只看得到自己的（第 4e 節）。若要讓稽核或調查讀，建議另做 MS-BE-019 有原因、有紀錄、本人看得到的讀取，並對審批相關訊息套審批範圍；代價：M1b 多一個端點與存取紀錄。不做的代價：調查時只能看稽核列（不含內容） | 無（較嚴） | M1b 稽核讀取（EP-O1）前 |
| O30 | 本人自己的舊對話若引用了現在已不在他審批範圍內的申請（例如主管調部門），仍照「本人」規則看得到。另一個選項是讀訊息時對連到申請的對話再套一次目前的審批範圍；代價：使用者自己的歷史會消失一部分。建議維持（是本人當時有權看的內容，180 天後遮罩） | 無 | M1 閘門前 |
| O31 | 助理稽核列不再存回答文字（`answer_summary` 改 `answer_chars`，MS-D141）。若稽核需要回答內容，建議只在 O29 的有原因讀取中提供；代價：現有稽核列少了回答摘要 | 無（較嚴） | M1b 稽核讀取（EP-O1）前 |
| O32 | MS-D30 歷史分類（第 4f 節）：規格只寫了「有稽核列」的兩種情況。沒有 RESOURCE_USAGE_EVENT_CREATE 稽核列、或稽核列沒有 actor 的舊列，現在標 LEGACY_UNVERIFIED、記錄者 NULL（較嚴：不會算成申報）。另一個選項是另設狀態或要求人工補記；代價：要改規格的四個狀態 | 歷史分類 | 有正式資料的部署升級前 |
| O33 | 手動匯入端點永遠不寫 VERIFIED，即使 API key 只屬於一個人（規格舉例「綁定單一使用者的虛擬金鑰」可當 VERIFIED）。理由：匯入的數字與使用者都是記錄者宣告的，系統沒有證實。VERIFIED 會隨 Gateway 量測（M2 `usage_measurements`）出現。若 Owner 要把「單一擁有者的 key」的匯入當 VERIFIED，要先定義怎麼證明那把 key 沒有共用 | 個人實測報表的範圍 | M2 量測前 |
| O34 | 「新列必有記錄者」用 `CHECK … NOT VALID`：舊列（記錄者不明）不檢查，之後若有人更新這些舊列也會被擋，要先補記錄者。另一個選項是不設這條、只靠程式；代價：沒有資料庫防線 | `resource_usage_events` 寫入 | 審 S7 時 |
| O35 | S8 的 6 個初始資源類型（§25.2）在 migration 裡直接成為 ACTIVE：提出者記「規格 §25.2」，核准者記「Owner 2026-12-12 核准 §25」。另一個做法是先只建 PROPOSED，等平台審核者（MS-BE-027）上線後由 Owner 指定的人逐一核准；代價：在那之前任何租戶列都不能引用資源類型 | 初始登記 | 審 S8 時 |
| O36 | 驗收 1「新增計量維度與單位價格規則不改通用帳務程式」在 M1，但單位價格規則的承載 `policy_versions`（§25.2「定價與財務交易」）與計價策略的程式都沒有排在 M1 的建表清單（§25.9 M1 只列受控登記與三張表的擴充；`policy_versions` 的取代與選取規則列在 M2）。選項：A（建議）下一批做最小的 `policy_versions`（只有 PRICING）＋一個 UNIT_PRICE 計價策略與通用計算，驗收 1 以「只新增登記項目與政策版本列」證明；代價：M1 多一張表與一個策略，M2 的財務權威要沿用它。B 把驗收 1 移到 M2；代價：要改 §25.9 的 phase（規格修正案） | 驗收 1、M1 閘門 | M1 閘門前 |
| O37 | [2026-12-23 補記：審核者 AA F7（MS-D154）：在定格式前先擋規格允許的部分：`TENANT[:<uuid>]`、`USER:<id>`、`DEPARTMENT:<id>` 必須屬於這一列的租戶；空白改用 Unicode 規則；SERVICE_ACCOUNT 授權不能帶 `user_id`，而 `user_id` 是 NOT NULL，所以定好服務帳號的主體欄位前寫不出 SERVICE_ACCOUNT 授權] `owner_subject`、`payer_subject` 的格式規格沒寫（使用者？部門？租戶？外部付款人？），現在只擋空白字串。之後要定格式（例如 `USER:<id>`、`DEPARTMENT:<id>`、`TENANT`）並在資料庫檢查；`subject_type` = SERVICE_ACCOUNT 也還沒有對應的主體欄位（授權表只有 `user_id`） | 資源池的擁有者與付款者 | 寫入這些欄位的端點之前 |
| O38 | [2026-12-23 補記：審核者 AA F4（MS-D152）：比對改成兩邊做同樣的正規化（去 Unicode Default_Ignorable、White_Space 視為空白、小寫），tab、NBSP、零寬空白不再能繞過；同一人兩個名字、全形或相似字仍能繞過，仍待本題] 登記的「提出者不可核准自己的項目」現在只比對文字身分（平台身分 MS-BE-027 還沒建），同一個人用兩個名字就能繞過；這與重評 M-5（自己造第二位覆核者）同類。建議：平台身分上線時改成平台帳號 id，並套用 M-5 修法的「關係限制」；在那之前登記只經 migration（DBA） | 登記核准 | MS-BE-027 前 |
| O39 | （審核者 AA F2，MS-D149）遷移者是 superuser（compose 預設 `POSTGRES_USER`、native CI）時不受 RLS 限制：任何只靠 RLS 分租戶的 migration 都會跨租戶。`ea1d4b7c2f01` 把 MS-D30 的部分改成明寫租戶並驗證；但 superuser 跑 `e7a0c3d8b567` 時若有別租戶、有 actor、`resource_id` 撞號的稽核列，那一版仍會中止（安全、什麼都沒改）。建議：正式的遷移工作一律用非 superuser 的表擁有者（P6.10 的 `ms_migrator`），compose 的開發預設照舊；之後每個新 migration 都明寫租戶、並在兩種遷移者下測兩個租戶。代價：正式部署要多建一個帳號（runbook 第 6 節已有步驟），compose 正式寫法仍待 O24 | 正式遷移者、SI-3 解除後的升級 | SI-3 解除（MS-BE-031）前 |

不擋 M1、下一個 SAI 修正案處理：K1、K7（第 20.3 節）；K19 不擋閘門。
