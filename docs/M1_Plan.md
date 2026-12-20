# M1 計畫（management-system）

- 分支：`m1-foundation`（從 `m0-followup-round11` `ed77c1e6b5cc1266c4cc3659f6afbc267ce15b79` 開出；隔離分支，不合併 `main`、不部署）。
- 規格：只依生效的 `SAI-MS v1.2.0-rc.3`（內容 commit `1c3e5b94a941291919fe5b96908f50423b86e34b`，啟用 commit `a4892d246090d3107e3b3164934e469c5221cbe5`，分支 `arch-contract-v2`）。本檔是工作計畫，**不是規範來源**：不新增、不放寬任何需求；與 SAI 不一致時以 SAI 為準並更正本檔（`docs/SAI.md` 第 0 節、第 20.6 節）。
- 不在本計畫實作範圍：`SAI-MS v1.2.1-rc.1`（未啟用）、OC-1～OC-8（未確認）、所有未決 PX／K（`docs/SAI.md` 第 20.2 節）。MS-BE-046 在 v1.2.1-rc.1 審查發現 V-1（Medium）解決前不實作（Owner 2026-12-16 指示，`PROJECT_STATE.md` 第 5 項）。
- M0 已由 Owner 2026-12-20 驗收（`9f7f143`）；驗收不授權合併 `main` 或部署（`PROJECT_STATE.md` 第 2 項）。

## 0. 先講清楚的限制：§20.2 總規則 2

`docs/SAI.md` 第 20.2 節總規則 2：PX-1、PX-2、PX-14 的相依需求「Owner 決定前**不得開始實作**該機制」，並寫「這會讓 M1 實作在這三項決定前無法開始，這是刻意的」；三項的「必須決定的閘門」都是「M1 實作開始前」（同節 (a) 表）。`PROJECT_STATE.md` 第 6 項也寫「M1 實作在 Owner 決定 PX-1、PX-2、PX-14 前不能開始」。

本計畫的讀法：總規則 2 的禁止對象是**相依的機制**（同節 (a) 表「相依需求」欄：P2.1 角色表、P4.3、MS-BE-013、MS-BE-028、MS-UX-054 的 TENANT_OWNER 核准、MS-FE-002、MS-BE-014、P5.1、MS-BE-032、MS-BE-031、P6.13）。不碰這些機制的 M1 工作（例如 §25.9 M1 列的「先修」項）照做；所有相依機制標「blocked-by-Owner-decision」，一行都不實作。若 Owner 的讀法是「三項決定前任何 M1 程式都不能寫」，第一批（第 3 節 S1）只留在隔離分支，可整批丟棄，沒有合併或部署。→ 列為 Owner 決定 **O0**（第 6 節）。

## 1. 狀態定義

- **ready**：規格已定、沒有未決的 Owner 決定擋住；可能還要等前一批（「依賴」欄）。
- **blocked-by-Owner-decision（X）**：需要 Owner 對 X 做決定；決定前照 `docs/SAI.md` 第 20.2 節「決定前的暫行做法」（一律是不提供或維持較嚴的現行規則）。
- **blocked-by-spec-gate（X）**：要先有新的 SAI 版本或規格修正案才能做。
- **done（S1，未審）**：本分支已實作、有測試，尚未經獨立審核；不是 PASS。

## 2. M1 需求總表

來源：`docs/sai-p/P9_Traceability.md` 第 1、3 節（Phase 欄第一個標記為 `M1` 的 32 條）；每條的需求與驗收原文在附錄 P（`docs/SAI_Product_Experience_and_Engineering.md`，出站安全在 `docs/sai-p/P11_Outbound_Connection_Security.md`）。`M1b` 的 65 條不在 M1 閘門（PX-6 決定前，`docs/SAI.md` 第 17 節 K15、第 20.2 節 (a)）。

### 2.1 附錄 P 的 32 條 M1 需求

| ID | 一行摘要 | 驗收（位置） | 依賴 | 狀態 |
| --- | --- | --- | --- | --- |
| MS-PRD-001 | 多租戶，租戶間資料、設定隔離 | P1.6 表：2 租戶各 50 人，A 的每個角色讀寫 B → 全 403／404、0 筆外洩；威脅模型加租戶一節 | MS-BE-010、MS-BE-031 | blocked-by-Owner-decision（PX-14、PX-2：跨租戶 API 測試需要認證前租戶解析與 session 模型）；資料層隨 MS-BE-010 先做 |
| MS-PRD-012 | 只有平台營運能建立租戶（API＋CLI），送擁有者邀請 | P1.6 表 4 項 auto | MS-BE-027、MS-BE-028 | blocked-by-Owner-decision（PX-1：擁有者＝TENANT_OWNER；PX-14：租戶網域）；試用流程 M5、PX-10 |
| MS-PRD-017（Should） | 每個閘門前 ≥ 5 場客戶探索紀錄 `docs/discovery/M1/` | P1.6 表 review | — | blocked-by-Owner-decision（PX-6／OC-7；接觸對象與任何花費須 Owner 事先核准；Should 可由 Owner 書面豁免，P0.3） |
| MS-UX-010 | 登入與首次使用 S-010（含「找到你的組織」） | `docs/sai-p/P4_Screen_Specs.md` S-010 驗收門檻 | MS-BE-031、MS-BE-032 | blocked-by-Owner-decision（PX-14、PX-2） |
| MS-UX-054 | 憑證治理遷移畫面 S-054（§25.7 第 1～5 步，第 3 步 Owner 核准） | S-054 驗收門檻 | C1（2.2 節） | ready（第 3 步每個帳號由 Owner 在執行時核准，K16 已解決；TENANT_OWNER 核准不實作） |
| MS-FE-002 | 單一認證模型：伺服器端不透明 session、無 JWT | P5.1、MS-FE-002 驗收 | — | blocked-by-Owner-decision（PX-2）；SI-4 照樣生效 |
| MS-BE-010 | 資料庫層 RLS、DB 角色、Redis／檔案租戶前綴、P6.10 遷移 | MS-BE-010 驗收 4 項＋P6.10 驗收表 7 項 | MS-BE-020 | ready（P6.10 步驟 0～5、7、8，只有預設租戶）；步驟 6 的 `users.email` → `(tenant_id, email)` 與「登入以網址找租戶」blocked-by-Owner-decision（PX-14，經 MS-BE-031） |
| MS-BE-011 | 細粒度權限碼＋資料範圍；角色正規化與 CHECK；F M-1 審批範圍回歸 | MS-BE-011 驗收 3 項 | — | F M-1 部分：**done（S1，未審）**；角色 CHECK 在 M0 已有（migration `5b7e2c9d4a13`、`6f1d3b8a2c57`），M1 閘門要重驗；權限碼矩陣：ready，TENANT_OWNER 列 blocked-by-Owner-decision（PX-1，P2.1 角色表） |
| MS-BE-012 | 正式啟動與每次登入檢查範例或已知弱密碼 | ≥ 24 組（角色 × 大小寫 × 停用再啟用）→ 100% | — | ready（M0 S1 已有大部分，M1 閘門重驗 24 組）；16 字元以上可猜殘留（MS-D100～D102、D121、D125）的處置 blocked-by-Owner-decision（可量測規則，O9） |
| MS-BE-013 | OIDC SSO＋本機帳號；ADMIN／SECURITY／FINANCE／TENANT_OWNER 必要 MFA | MS-BE-013 驗收 | MS-BE-031 | blocked-by-Owner-decision（PX-1，第 20.2 節 (a) 明列；OIDC redirect 與 session 另依 PX-14、PX-2） |
| MS-BE-014 | session 模型（輪替、閒置、撤銷、Redis 快取） | MS-BE-014 驗收 7 項 | — | blocked-by-Owner-decision（PX-2）；現況 JWT 只限單一公司 M0 基準（SI-1、SI-4） |
| MS-BE-016 | 登入防暴力破解 P6.6、已知裝置 cookie P6.6.1 | P6.6 驗收 1～6 | MS-BE-014 | blocked-by-Owner-decision（OC-1 鎖定語意；PX-2：cookie 依 session 模型） |
| MS-BE-017 | 停用的連鎖撤銷 P6.7 | P6.7 驗收 | MS-BE-014 | blocked-by-Owner-decision（PX-2）；暫行：M0 的 `credential_version` 撤銷（MS-D64）保留 |
| MS-BE-019 | 看他人個人資料時寫存取紀錄 | 3 次查看 → 3 筆；未授權 → 403＋拒絕紀錄 | S3（新表要帶 `tenant_id`，Owner 決定 2） | ready |
| MS-BE-020 | 遷移 expand／contract；不改歷史遷移 | 空庫＋10 萬列庫 upgrade → downgrade → upgrade | — | ready（S3 起每個新 migration 都套用；S1 沒有 migration） |
| MS-BE-027 | 平台身分與租戶身分分離、`ms_platform` 角色、支援 session | MS-BE-027 驗收 5 項 | MS-BE-010 | `ms_platform` 角色與「0 列」測試：ready（S4）；`/platform/v1` 獨立網域與平台 IdP：blocked-by-Owner-decision（PX-14） |
| MS-BE-028 | 帳號只能由租戶授權建立；關閉公開註冊 | MS-BE-028 驗收 5 項 | MS-BE-013 | blocked-by-Owner-decision（PX-1：邀請者含 TENANT_OWNER，第 20.2 節 (a) 明列；K18：單一公司部署何時移除 `/auth/register`）；SI-1 照樣生效 |
| MS-BE-031 | 認證前的租戶解析（`auth_index`、`SECURITY DEFINER` 函式） | P6.10「認證前的租戶解析」驗收 11 項 | MS-BE-010 | blocked-by-Owner-decision（PX-14，第 20.2 節 (a) 明列） |
| MS-BE-032 | 租戶網址模型（子網域） | P6.13 驗收表 | — | blocked-by-Owner-decision（PX-14） |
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

計數：ready 18 條（其中 MS-BE-011 的 F M-1 部分與 MS-BE-045 在 S1 已實作、未審）、blocked-by-Owner-decision 13 條、blocked-by-spec-gate 1 條（MS-BE-046），共 32 條。計為 ready 但有一部分被擋的（MS-BE-010、011、012、043）在狀態欄寫明；MS-BE-027 計在 blocked（它的 DB 角色部分隨 S4 先做）。

### 2.2 §25.9 M1 列的契約項目與每個 phase 都要的需求

| ID | 一行摘要 | 驗收（位置） | 依賴 | 狀態 |
| --- | --- | --- | --- | --- |
| C1 | 憑證治理 §25.7 第 1～5 步（MS-D31，Owner 2026-12-12 選項 A） | §25.7；MS-UX-054／S-054 | — | ready（第 3 步逐帳號 Owner 核准是執行時的核准，不是規格決定） |
| C2 | 歸屬修正：MS-D30 程式修正＋§25.4 歷史分類與計數報告 | §25.4「MS-D30 修正與歷史資料遷移」1～4 | S3（`resource_usage_events` 加欄位屬依賴租戶的 schema，Owner 決定 2） | ready |
| C3 | 最小穩定資源契約：受控登記、`ai_accounts`／grants／`api_keys` 擴充 | §25.2、§25.3「受控登記」「擴充既有表」 | S3 | ready |
| 驗收 1 | 新增計量維度與單位價格規則不改通用帳務程式 | §25.9 M1；`docs/SAI.md` 第 16.2 節 | C3 | ready |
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
| MS-D08 公開自助註冊 | High／是 | MS-BE-028（K18） | blocked-by-Owner-decision（PX-1、K18） |
| MS-D09 沒有主管時自己核准自己 | High／是 | MS-BE-011 範圍外；MS-BE-026（M1b）「不得核准自己的申請」 | ready（S5：暫行拒絕自我核准、交 ADMIN；完整審核鏈 M1b） |
| MS-D11 LAVA 端點只要求登入 | High／是 | P11 OB-P01、OB-P03；SI-2「OB-P03 只給 ADMIN」 | ready（S10） |
| MS-D14 沒有租戶實體 | High／是 | MS-BE-010 | ready（S3、S4） |
| MS-D15 沒有虛擬 gateway key | High／是 | P6.10 `msk_{租戶標記}_…`（MS-BE-031） | blocked-by-Owner-decision（PX-14，經 MS-BE-031） |
| MS-D18 LAVA 解密失敗當明文 | Medium／是 | MS-BE-039（憑證隔離） | **done（S2，未審）** |
| MS-D19 稽核 `ip_address` 空、沒有讀取介面 | Medium／否 | MS-BE-023、024（M1b）、S-020 | `ip_address`：**done（S2，未審）**；讀取介面隨 M1b |
| MS-D24 前端路由守衛不看角色 | Low／否 | MS-FE-003（M1b） | ready（S12，前端） |
| MS-D25 登入頁預填管理員帳密 | Low／否 | S-010（MS-UX-010） | **done（S2，未審）**（只拿掉預填；S-010 整頁依 PX-14、PX-2） |
| MS-D27 後端依賴已公告漏洞 18 筆 | High／是（「M1 開始時，任何客戶資料進入前」） | MS-QA-002 安全掃描 | starlette、python-multipart、orjson：**done（S2，未審）**；python-jose／ecdsa 無修正版：換套件或隨 PX-2 移除 JWT → blocked-by-Owner-decision（PX-2） |
| MS-D28 echarts 5.x XSS | Medium／是 | MS-FE-011（M1b） | ready（S12，大版本升級） |
| MS-D30 匯入者被填成使用者 | High／是 | C2 | ready（S7） |
| MS-D31 可存密碼與 cookie 共享 | High／是 | C1 | ready（S6） |
| MS-D33 pytest 8.4.2 公告 | Low／否 | MS-QA-002 | **done（S2，未審）** |
| MS-D35 登入無次數限制；註冊 409 洩漏 | Medium／是 | MS-BE-016、MS-BE-028 | blocked-by-Owner-decision（OC-1、PX-2；註冊部分 PX-1、K18） |
| MS-D36 Redis 無密碼、正式檢查不看 `REDIS_URL` | Medium／是 | M0 S1 設定檢查的延伸 | **done（S2，未審）** |
| MS-D37 未設 `APP_ENV` 預設 development（fail open） | Medium／是 | 同上 | **done（S2，未審）**（會改啟動行為，改成必須明確設定，屬加嚴） |
| MS-D40 MANAGER／FINANCE 看得到所有部門的審批 | Medium／是 | MS-BE-011 F M-1 | **done（S1，未審）** |
| MS-D47 剩下的「外洩密碼清單」部分 | Medium／否 | MS-BE-012 | blocked-by-Owner-decision（O9，與 16 字元以上殘留同一個規則） |
| MS-D78、D79 | Info／否 | MS-BE-012；D79 隨 MS-D08、D35 | D78 文件已更新；D79 隨 D08、D35 |
| MS-D100～D102、D121、D125 16 字元以上可猜殘留 | Low／Info，否 | MS-BE-012 | blocked-by-Owner-decision（O9：Owner 已把它放 M1，但用什麼可量測規則擋，沒有定） |
| MS-D103 staging 寫入的憑證在 production 被信任 | Info／否 | MS-BE-012 | ready（S5） |
| MS-D106 正式模式不驗 `JWT_ALGORITHM` | Info／否 | M0 S1 設定檢查延伸 | **done（S2，未審）**（PX-2 後 JWT 可能整個移除） |
| MS-D117 證明與環境無關 | Info／否 | MS-BE-012 | ready（S5） |
| MS-D122 正式模式開著 `/docs`、`/redoc` | Low／否 | — | **done（S2，未審）**（正式類環境關閉，屬加嚴） |
| MS-D127 部門 `parent_id` 可成環，範圍查詢 `UNION ALL` 不會結束（本批新登記） | Low／否 | MS-BE-011 資料範圍 | 查詢端 **done（S1，未審）**；寫入端拒絕成環 ready（建議隨 S-023B 組織結構，M1b） |

## 3. 批次順序（slices）

順序依 §25.9 M1 列（「另外**先修** M0 最終審核找到的 3 項」）、Owner 決定 2（先租戶隔離，依賴租戶的資源與帳務 schema 在隔離之後建）、MS-D27「M1 開始時」。每批：測試（含對抗與反向對照）→ CI 全綠 → 才開下一批。只用新 migration。

| 批 | 內容 | 需求／缺陷 | 狀態 |
| --- | --- | --- | --- |
| S1 | M1 先修項：審批範圍（F M-1）、compose 埠綁定靜態檢查、部門成環 | MS-BE-011（F M-1）、MS-BE-045、MS-D40、MS-D127 | **本分支已做** |
| S2 | M1 開始時的安全小修：依賴升級（不含 python-jose）、`APP_ENV` 必須明確、Redis 正式檢查、`JWT_ALGORITHM` 白名單、正式模式關 `/docs`、稽核 IP、LAVA 解密、登入頁不預填 | MS-D27（部分）、D33、D36、D37、D106、D122、D19（IP）、D18、D25 | **已做**（分支 `m1-s2-hardening`，從 `cec588a` 開出；內容見 `docs/Known_Defects.md` 各列的「M1 第二批」說明） |
| S3 | 租戶資料層：`tenants`＋預設租戶、每張租戶表加 `tenant_id`（expand）、程式帶 `app.tenant_id`、分批回填、快照比對；遷移測試框架（空庫＋10 萬列） | MS-BE-010（P6.10 步驟 0～5）、MS-BE-020、MS-D14 | ready |
| S4 | 資料庫角色與 RLS：`ms_migrator`／`ms_app`／`ms_worker`／`ms_maintenance`／`ms_platform`，`FORCE ROW LEVEL SECURITY`、分區權限、維運函式；Redis 與檔案路徑租戶前綴 | MS-BE-010（步驟 7、8）、MS-BE-027（DB 角色部分）、SI-3 | ready（依 S3） |
| S5 | 身分的非相依部分：MS-BE-012 24 組重驗、staging／證明與環境綁定、沒有主管時不得自我核准 | MS-BE-012、MS-D103、D117、D09 | ready |
| S6 | 憑證治理 §25.7 第 1～5 步：凍結 PASSWORD／COOKIE、盤點報告、遷移紀錄、DEACTIVATED、輪替建議；S-054 | C1、MS-UX-054、MS-D31 | ready（依 S3） |
| S7 | 歸屬修正：MS-D30、`recording_actor_id`、`attribution_status`、歷史分類與計數報告 | C2、MS-D30 | ready（依 S3） |
| S8 | 最小資源契約：受控登記、`ai_accounts`／grants／`api_keys` 擴充 | C3、驗收 1 | ready（依 S3） |
| S9 | 個人資料存取紀錄與驗收 10 | MS-BE-019、驗收 10 | ready（依 S4） |
| S10 | 出站：受控元件、登記檔、URL／位址／DNS／重新導向／協定規則、憑證隔離、稽核與告警；LAVA 端點權限 | MS-BE-034～039、041～044、MS-D11 | ready（租戶 id 依 S3） |
| S11 | 出口代理（預備環境） | MS-BE-040 | ready（依 S10） |
| S12 | CI 補齊（lint、e2e、Lighthouse、axe）與前端缺陷 | MS-QA-002、MS-D24、D28 | ready |
| — | 等 Owner 決定才開始 | MS-PRD-001（完整）、PRD-012、PRD-017、UX-010、FE-002、BE-013、014、016、017、027（網域）、028、031、032、MS-D08、D15、D35、D47、D100～D102、D121、D125 | blocked-by-Owner-decision |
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
| O0 | §20.2 總規則 2 的讀法：只擋相依機制（本計畫的讀法），還是三項決定前任何 M1 程式都不寫 | S1 起所有批次 | 現在 |
| O1 | PX-1 TENANT_OWNER 角色 | MS-BE-013、028、PRD-012、MS-BE-011 的 TENANT_OWNER 列、MS-D08 | M1 實作開始前（第 20.2 節 (a)） |
| O2 | PX-2 瀏覽器認證方式 | MS-FE-002、MS-BE-014、016、017、MS-D27 的 python-jose、MS-D35 | M1 實作開始前 |
| O3 | PX-14 租戶網址模型 | MS-BE-031、032、UX-010、PRD-001 完整驗收、MS-BE-010 步驟 6 登入部分、MS-BE-027 網域、MS-D15 | M1 實作開始前 |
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

不擋 M1、下一個 SAI 修正案處理：K1、K7（第 20.3 節）；K19 不擋閘門。
