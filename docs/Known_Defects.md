# 已知缺陷登記表（Known Defects Register）

> 2026-12-11 建立於 M0，基準 commit `3b9fc18f99b7c588e9cbfd935abe8dd7e6541a4b`。
> MS-D01～D24 在實作前凍結；MS-D25～D29 是 M0 實作中新發現的項目；MS-D30～D32 來自架構審查（2026-12-11），
> MS-D33 來自 M0 獨立審核（審核者 A 第 1 輪，L-3）；MS-D34 是修正循環 1 在 CI 發現並修正的項目。2026-12-11 修正循環 1 更新了 MS-D12、D27、D29 的說明。
> 每一項都有固定 ID、重現證據、嚴重度、受影響的信任邊界、修正 phase、是否擋上線。
> 「擋上線」= 修好之前不得把系統用於正式環境或付費客戶。
> 未修的缺陷只以「phase 範圍例外」保留，不代表允許正式使用。

重現方式說明：
- `known-defect 測試`：`backend/tests/known_defects/` 內的測試，**斷言缺陷目前仍存在**。缺陷修好時該測試會失敗，必須改成回歸測試並更新本表。CI 以 `known-defects` profile 執行，必須通過。
- `回歸測試`：M0 已修，測試斷言修正後的行為。
- `檢查指令`：屬於「缺少功能」類，用指令或程式位置證明缺少。

| ID | 缺陷 | 嚴重度 | 信任邊界 | 修正 phase | 擋上線 | 重現證據 |
| --- | --- | --- | --- | --- | --- | --- |
| MS-D01 | 預算檢查只加總已結算 ledger，沒算 RESERVED 預留；檢查時不加鎖，並發請求可一起超支 | High | 財務 | M2 | 是 | known-defect 測試 `test_kd_live.py::test_kd_ms_d01_outstanding_reservations_do_not_reduce_budget`（真實 PostgreSQL）、`test_kd_unit.py::test_kd_ms_d01_spend_query_reads_only_settled_ledger` |
| MS-D02 | API_KEY 層級額度拿部門花費比對，不是該 key 的花費 | High | 財務 | M2 | 是 | known-defect 測試 `test_kd_unit.py::test_kd_ms_d02_api_key_limit_is_checked_against_department_spend` |
| MS-D03 | token 以字元數 ÷4 估算、輸出固定下限 16，無法保證嚴格上限 | High | 財務 | M2 | 是 | known-defect 測試 `test_kd_unit.py::test_kd_ms_d03_token_estimate_is_a_character_heuristic` |
| MS-D04 | 供應商重試不看 `retryable`，HTTP 400 也會再送一次（可能多一次計費） | High | 財務／供應商 | M3（重試權責集中）；M2 故障注入需涵蓋 | 是 | known-defect 測試 `test_kd_unit.py::test_kd_ms_d04_non_retryable_provider_error_is_retried` |
| MS-D05 | 主金鑰格式錯誤時，以 SHA-256 推導出固定金鑰，而不是拒絕 | High | 密鑰 | M0 | 是 | 回歸測試 `tests/unit/test_config_security.py`（正式環境拒絕；開發環境僅警告） |
| MS-D06 | 正式環境接受預設 JWT 密鑰、預設主金鑰、預設管理員密碼、預設資料庫密碼、`DEBUG=true` | Critical | 身分／密鑰 | M0 | 是 | 回歸測試 `tests/unit/test_config_security.py`（修正循環 1 起：範例值不分大小寫、密碼與密鑰強度、主金鑰用 `Fernet(key)` 驗證）、`tests/unit/test_startup_refusal.py`（API、worker、Alembic 被拒時只印說明、結束碼 1）；容器以 `APP_ENV=production` 加預設值啟動會失敗 |
| MS-D07 | 沒有 CI；前端沒有 lockfile；後端依賴沒有雜湊鎖定 | Medium | 供應鏈 | M0 | 是 | 檢查指令：基準 commit 無 `.github/`、無 `frontend/package-lock.json`、無 `requirements.lock`。M0 修正：`.github/workflows/ci.yml`、`backend/requirements*.lock`（雜湊）、`frontend/package-lock.json` |
| MS-D08 | `/auth/register` 公開自助註冊，註冊後直接是 ACTIVE 的 EMPLOYEE | High | 身分 | M1 | 是 | known-defect 測試 `test_kd_live.py::test_kd_ms_d08_public_registration_creates_active_employee` |
| MS-D09 | 申請人沒有主管時，審批人就是申請人自己 | High | 授權 | M1 | 是 | known-defect 測試 `test_kd_live.py::test_kd_ms_d09_manager_without_manager_approves_own_request` |
| MS-D10 | AI 助理呼叫外部模型不經預算、不記 ledger | High | 財務 | M2 | 是 | known-defect 測試 `test_kd_unit.py::test_kd_ms_d10_assistant_calls_paid_provider_without_budget` |
| MS-D11 | LAVA 的 `fetch-models`、`connection/test`、`binding/test` 只要求登入，任何員工都能觸發對外呼叫 | High | 授權／財務 | M1（授權）、M2（計費路徑） | 是 | known-defect 測試 `test_kd_live.py::test_kd_ms_d11_lava_provider_endpoints_need_only_login`（3 個端點） |
| MS-D12 | CORS 允許 `*` 並允許 credentials | Medium | 網路 | M0 | 是 | 回歸測試 `tests/unit/test_config_security.py`：正式環境拒絕 `CORS_ALLOWED_ORIGINS=*`，修正循環 1 起每個來源都必須是 `https://host[:port]`（拒絕 `null`、萬用字元、路徑、http）；來源改由設定決定；前端只用 Bearer token，`allow_credentials` 改為 false。**刻意偏離凍結計畫，待 Owner 確認**：凍結時寫「開發預設維持 `*`」，實作把開發預設改成 `http://localhost:5173,http://127.0.0.1:5173`。影響：在開發環境用區網 IP 或其他埠開前端會被 CORS 擋，需在 `.env` 的 `CORS_ALLOWED_ORIGINS` 加上該來源（開發環境仍接受 `*`） |
| MS-D13 | 前端容器跑 vite dev server；compose 把原始碼掛進容器 | Medium | 部署 | M5 | 是 | 檢查指令：`frontend/Dockerfile` 的 `CMD`、`docker-compose.yml` 的 `volumes` |
| MS-D14 | 沒有租戶（tenant）實體，只有部門與專案 | High | 租戶隔離 | M1 | 是 | 檢查指令：`backend/app/models/entities.py` 無 tenant／organization 模型 |
| MS-D15 | 沒有虛擬 gateway key，gateway 以登入 JWT 呼叫 | High | 身分／密鑰 | M1 | 是 | 檢查指令：`backend/app/api/routers/gateway.py` 依賴 `CurrentUserDep` |
| MS-D16 | gateway 為自訂格式、不相容 OpenAI；無串流、取消、熔斷 | Medium | 供應商 | M3 | 否（MVP 前要修） | 檢查指令：`backend/app/api/routers/gateway.py` 只有 `POST /gateway/chat` |
| MS-D17 | `cached_input_tokens`、`reasoning_tokens` 永遠寫 0，計價沒用到 | Medium | 財務 | M2 | 是 | known-defect 測試 `test_kd_unit.py::test_kd_ms_d17_cached_and_reasoning_tokens_are_dropped` |
| MS-D18 | LAVA 連線金鑰解密失敗時，若不像 Fernet 密文就當明文回傳 | Medium | 密鑰 | M1 | 是 | known-defect 測試 `test_kd_unit.py::test_kd_ms_d18_lava_decrypt_returns_plaintext_when_flagged_encrypted` |
| MS-D19 | 稽核紀錄 `ip_address` 一律為空；沒有稽核讀取介面 | Medium | 稽核 | M1 | 否 | 檢查指令：`backend/app/core/audit.py` |
| MS-D20 | 沒有 logging 設定、metrics、tracing | Medium | 維運 | M5 | 是 | 檢查指令：`backend/app` 無 logging 設定與 metrics 端點 |
| MS-D21 | 備份腳本只有 Windows PowerShell，最後演練 2026-05-30 | Medium | 維運 | M5 | 是 | 檢查指令：`infra/backup/*.ps1`、`docs/Restore_Drill_Log.md` |
| MS-D22 | 供應商帳單匯入與對帳沒有寫入路徑；告警只能手動觸發、不通知 | Medium | 財務 | M4 | 否（MVP 前要修） | 檢查指令：`BillingImport` 無寫入；`/ops/error-budget?emit_alert` |
| MS-D23 | repo 沒有 LICENSE；公開可見 | High | 智慧財產 | Owner 決定（商用前） | 是 | 檢查指令：根目錄無 `LICENSE` |
| MS-D24 | 前端路由守衛只檢查有無 token，不看角色（伺服器端仍有檢查） | Low | 授權（UI） | M1 | 否 | 檢查指令：`frontend/src/router/index.ts` 的 `beforeEach` |
| MS-D25 | 登入頁預先填好預設管理員帳號與密碼 | Low | 身分（UI） | M1 | 否 | 檢查指令：`frontend/src/views/LoginView.vue` 的 `form` 初始值 |
| MS-D26 | compose 的 PostgreSQL 健康檢查走 unix socket；初次建庫時的暫時伺服器也會被判為健康，後端可能在資料庫重啟中開始 migration（推定原因） | Medium | 部署 | M0（已修） | 否 | 5 次 compose 乾淨安裝中第 1 次卡在 migration 未就緒（2026-12-11 本機）。M0 修正：健康檢查改為 `pg_isready -h 127.0.0.1`，之後 4 次全部通過 |
| MS-D27 | 後端依賴有已公告漏洞：starlette 0.47.3（6 筆）、python-multipart 0.0.20（6 筆）、orjson 3.11.1（4 筆）、python-jose 3.5.0 與其 ecdsa 0.19.2（各 1 筆，無修正版），共 18 筆 | High | 供應鏈 | M1 開始時（任何客戶資料進入前） | 是 | 掃描輸出 `docs/evidence/pip-audit-2026-12-11.txt`（`pip-audit --no-deps --disable-pip -r backend/requirements.lock`，含 PYSEC／CVE／GHSA 對照）。18 個 ID 列在 `backend/security/pip-audit-allowlist.txt`；CI security job 以 `scripts/ci/pip_audit_gate.sh` 阻擋清單以外的新公告。python-jose 需換成維護中的 JWT 函式庫 |
| MS-D28 | 前端 echarts 5.x 有 XSS 公告（GHSA-fgmj-fm8m-jvvx），修正版 6.1.0 是大版本 | Medium | 前端 | M1 | 是 | `npm audit --omit=dev`（frontend） |
| MS-D29 | 前端測試工具鏈（只在開發依賴：`@vue/test-utils` → `js-beautify` 1.15.4 → `glob` 10.5.0、`editorconfig` 1.0.7 → `minimatch` 9.0.9）有公告：glob GHSA-3g3m-2fjr-6pw4（AbortSignal 取消逾時後仍繼續走訪檔案系統）、GHSA-c6wh-w8c3-cv3g（`root`／`cwd` 路徑含大括號時，絕對路徑的 ignore 規則被略過）；minimatch GHSA-g3hv-75wg-m249（globparts 放大造成 DoS）、GHSA-c859-jr93-m5j4（`escape()` 輸出與原字串比對不一致）。npm 全部標 moderate | Low | 供應鏈（開發） | M5 | 否 | 掃描輸出 `docs/evidence/npm-audit-2026-12-11.txt`。嚴重度理由：只用在單元測試的 HTML 格式化，不處理不受信任的輸入或路徑，正式產物（`npm run build` 的 `dist/`）不含這些套件；但目前前端映像跑 dev server 並安裝開發依賴（見 MS-D13），所以也在映像中，MS-D13 修好後就不在映像。`npm audit fix`（不換大版本）無法修：2026-12-11 實測不會改任何套件；升到 `@vue/test-utils` 2.6.0（js-beautify 2、glob 13.0.7、minimatch 10.2.6）後 npm 仍回報 6 筆 moderate，只能用 `overrides` 強制超出上游宣告範圍的版本，所以不在 M0 處理 |
| MS-D30 | 匯入資源用量事件時若沒有指定使用者，系統把「記錄的人」填成用量的使用者（`actor_user_id = actor_user_id or actor.id`）。供應商只給彙總用量時，會憑空產生個人歸屬 | High | 財務／歸屬（隱私） | M1 | 是 | known-defect 測試 `test_kd_unit.py::test_kd_ms_d30_usage_event_without_user_is_attributed_to_the_recorder`；位置 `backend/app/api/routers/resource_usage_events.py:112`（架構審查寫在 `services/resource_usage_events.py`，該檔不存在，實際在 router）。正確行為：沒有使用者時保持 NULL（歸屬未知），不得用記錄者代替 |
| MS-D31 | `ai_account_credentials` 可以存登入密碼與 cookie（`credential_type` 允許 `PASSWORD`、`COOKIE`），同一個 AI 帳號又可授權給多位使用者；合起來等於支援共用帳號憑證，產品不得支援 | High | 密鑰／授權（供應商條款） | M1（需 Owner 決定：移除 PASSWORD／COOKIE、限定單一保管人，或禁止多人授權） | 是 | known-defect 測試 `test_kd_unit.py::test_kd_ms_d31_account_login_secrets_can_be_stored_and_the_account_granted_to_many_users`；位置 `backend/app/models/entities.py:221-249`（型別限制在 `:227`）、`backend/app/schemas/ai_account.py:52`、`backend/app/api/routers/ai_accounts.py:375`（建立憑證）、`:587`（`access-grants`）、`:730`（`assign`），兩個授權端點都經 `_create_access_grant`（`:109`），只檢查同一人不重複，沒有人數或單一保管人限制。目前沒有回傳解密憑證的端點 |
| MS-D32 | 所有成本加總都不看幣別：`settled_cost`、`estimated_cost_usd` 直接加總並標成 USD，沒有匯率表 | Medium | 財務 | M2 | 否（全部用 USD 時不觸發）；啟用第二種幣別前必須修 | known-defect 測試 `test_kd_unit.py::test_kd_ms_d32_cost_aggregates_ignore_currency`；位置 `backend/app/services/budget.py:55`（預算檢查的花費）、`backend/app/api/routers/costs.py:38,67,106,145`、`dashboard.py:29,34`、`analytics.py:65`、`ops.py:70,83,93`、`backend/app/services/summary.py:32`、`assistant.py:380`；`cost_ledger.currency`（`entities.py:509`）沒有用在任何篩選或分組；資料模型沒有 FX／匯率表 |
| MS-D33 | 開發依賴 pytest 8.4.2 有公告 PYSEC-2026-1845（CVE-2025-71176／GHSA-6w46-j5rx-g56g：UNIX 上使用可預測的 `/tmp/pytest-of-{user}` 目錄，本機其他使用者可造成 DoS 或更多影響），修正版 9.0.3 | Low | 供應鏈（開發／CI） | M1（升級測試依賴時） | 否 | 掃描輸出 `docs/evidence/pip-audit-2026-12-11.txt`（`pip-audit -r backend/requirements-dev.lock`）；只在 `requirements-dev.lock`，正式映像不安裝。ID 已列入 `backend/security/pip-audit-allowlist.txt`。嚴重度理由：只在測試執行時、且需本機其他帳號 |
| MS-D34 | API 與 worker 啟動時都執行 `init_db()`；advisory lock 只包住 migration，分區維護與種子資料（Platform 部門、管理員）在鎖外執行，而且解鎖發生在 migration 交易 commit 之前。兩個程序同時啟動時會重複插入種子資料（`departments_name_key` 重複）或重複建立分區表，API 以結束碼 3 退出 | Medium | 部署 | M0（已修，修正循環 1） | 否 | 重現：空資料庫上同時跑 4 個舊版 `init_db()`，3 個失敗（`UniqueViolation departments_name_key`、`DuplicateTable usage_events_2026_12`）；CI compose job 在 `7696fe8` 因此失敗（後端未起來）。M0 修正：`backend/app/db/init_db.py` 在獨立的 autocommit 連線上持有 advisory lock，涵蓋 migration（自己的交易、先 commit）、分區與種子資料；回歸測試 `tests/unit/test_init_db_lock.py`；修正後同時跑 4 個 `init_db()` 全部成功、只有 1 筆 Platform 部門 |
