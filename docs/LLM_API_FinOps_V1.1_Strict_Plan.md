# LLM API Key / AI 帳號 / Token 成本管理系統 V1.1 嚴格規劃書

版本：v1.1.0  
日期：2026-05-25  
適用範圍：公司內部 LLM 資產、權限、成本治理與 Gateway 平台

## 1. 系統定位與設計原則

本系統是公司內部使用的 LLM 資產管理、AI 使用權限控管、Token 成本治理、API Gateway 與 AI FinOps 平台。

核心目標：
- 管理公司所有 LLM API key、AI 付費帳號與 license。
- 統一控管員工、部門、專案可用模型與額度。
- 所有 LLM 請求必須經過公司 Gateway。
- 每次請求都記錄 token、成本、權限、狀態與稽核資訊。
- 成本可追溯、權限可驗證、API key 不外洩、報表可對帳。

一句話原則：
- LLM 可以輔助分析，但不能決定權限、預算、解密、停用或刪除。

不可妥協原則：
- Deny by default。
- 最嚴格限制優先。
- 所有敏感操作必須稽核可追蹤。
- 成本帳務與即時估算分離。
- 不得因重試導致重複扣費。

## 2. 技術架構與非功能需求

技術選型：
- Frontend：Vue 3 + Element Plus + ECharts
- Backend：FastAPI
- Database：PostgreSQL
- Cache / Rate Limit：Redis
- Background Jobs：Celery（預設）或 RQ
- LLM Access Layer：Internal LLM Gateway
- Deployment：Docker Compose 起步，後續可升 Kubernetes

資料分層：
- PostgreSQL：主資料、權限、帳務 ledger、usage events、summary
- Redis：rate limit、budget reservation、短期狀態
- 事件外部倉儲預留：ClickHouse / BigQuery（V1.1 不導入）

可用性與效能目標（SLO）：
- Gateway 月可用性：99.9%
- Gateway p95 latency（不含 provider）：< 300ms
- Gateway p95 end-to-end（含 provider）：< 8s（常態）
- Dashboard 查詢（summary）：p95 < 2s
- 單日 30 萬 usage events 可持續寫入
- 峰值寫入能力目標：50 req/s 可平穩運作

## 3. 核心流程（含防重複扣費）

流程：
1. Client 送出請求到 Backend / Gateway。
2. 建立 gateway_requests（狀態：PENDING）。
3. 身份驗證、資料域檢查、權限檢查。
4. 計算 effective budget（soft/hard）與預估成本。
5. 建立 budget_reservation（RESERVED）。
6. 執行 rate limit。
7. 選擇可用 API key（狀態可用、未過期、符合 entitlements）。
8. 呼叫 provider（含 timeout / retry / circuit breaker）。
9. 取得回覆後，寫 usage_events（append-only）。
10. 寫 cost_ledger（不可覆寫）。
11. settle reservation（保留轉已使用，並釋放剩餘額度）。
12. 更新 gateway_requests（SUCCESS / FAILED / UNKNOWN）。
13. 觸發 summary、alerts、觀測指標。
14. 回傳 AI 回覆與 estimated_cost_usd。

冪等規則：
- request_id 全域唯一。
- idempotency_key + requester 維度唯一。
- 同一 request_id 或同一 idempotency_key 重試不得重複寫 ledger。

## 4. 功能範圍

V1.1 必做：
- 使用者、部門、角色、資料域管理。
- API key 資產管理（加密、遮罩、輪替、停用）。
- AI 付費帳號與 license 管理。
- 模型與模型價格版本管理。
- 使用者 / 部門 / 專案 / API key 額度管理。
- 申請與多層審核流程。
- LLM Gateway 統一轉發與記錄。
- usage_events 原始事件表（分區）。
- cost_ledger 成本流水表（不可變）。
- 成本 Dashboard、daily summary。
- 告警中心。
- CSV / Excel 背景匯出。
- Audit log。
- Gateway timeout、retry、circuit breaker。
- 備份與還原策略。

V1.1 不做：
- 自動 ROI 深度分析。
- 完整 AI 模型推薦。
- 多 provider 自動 fallback。
- ClickHouse / BigQuery 正式導入。
- 全面 Policy-as-Code。
- 讓 LLM 自動執行高風險操作。

## 5. 角色、資料域與統一 Scope Filter

角色：
- Admin：全域設定與資產管理。
- Finance：全域成本與對帳可見，不可解密 key。
- Manager：自己部門與子部門可見，可審核部門申請。
- Employee：僅本人資料可見。
- Auditor：唯讀稽核資料。
- Security：安全事件與 key 風險可見。

資料域規則：
- 所有查詢必須經過統一 scope filter。
- 禁止在各 API 各自拼接權限條件。
- scope filter 支援 user / department / descendant departments。

## 6. 權限與額度衝突規則

固定規則：
- deny by default
- 最嚴格限制優先
- 所有適用層級都必須通過

適用層級：
- User
- Department
- Project
- API Key
- Provider
- Model

預算型別：
- soft limit：超過後告警，不阻擋。
- hard limit：超過後立即阻擋。

有效額度：
- effective_soft_limit = min(所有適用 soft limit)
- effective_hard_limit = min(所有適用 hard limit)

## 7. 成本與帳務規則（精度、幣別、對帳）

雙軌成本：
- 即時估算：回應 estimated_cost_usd。
- 正式帳務：cost_ledger 為唯一結算依據。

精度規則：
- 所有貨幣欄位使用 NUMERIC(18,6)。
- 所有 token 相關成本計算使用 decimal，不使用 float。
- API 回傳可顯示至小數第 6 位。

幣別規則：
- 系統標準幣別為 USD。
- 若 provider 原始帳單非 USD，需記錄原幣與匯率來源。
- 匯率表需保留版本與生效時間，對帳時不可回寫歷史紀錄。

對帳規則：
- provider 帳單匯入後，若與 ledger 差異超過閾值，建立 reconciliation issue。
- 不覆寫原 ledger，使用 adjustment ledger 補正。

## 8. 資料模型（V1.1）

主資料：
- users
- departments
- roles
- permissions
- providers
- models
- model_prices
- api_keys
- api_key_entitlements
- ai_accounts
- ai_account_assignments
- projects
- project_budgets
- approval_requests
- approval_steps

事件與成本：
- usage_events
- cost_ledger
- usage_daily_summary
- billing_imports
- billing_reconciliation_issues

營運與治理：
- audit_logs
- alert_rules
- alerts
- aggregation_jobs
- export_jobs
- budget_reservations
- gateway_requests

## 9. model_prices 版本一致性規則

必須保證：
- 同一 model_id 任一時點只允許一筆有效價格。
- effective_from / effective_to 不可重疊。
- usage_events 與 cost_ledger 必須寫入 price_version_id。

資料庫約束建議：
- UNIQUE(model_id, effective_from)
- CHECK(effective_to IS NULL OR effective_to > effective_from)
- 寫入前以交易鎖檢查區間重疊。

## 10. usage_events 分區與資料保留

分區策略：
- usage_events 採 created_at 月分區。
- 每月自動建立未來 3 個月分區。
- 自動檢查分區健康度，失敗需告警。

保留政策：
- usage_events 保存 12 個月。
- usage_daily_summary 保存 36 個月。

查詢策略：
- 查 usage_events 必須帶 time range。
- Dashboard 只能查 summary，不可掃全量 events。

彙總任務要求：
- 可重跑
- 可冪等
- 可追蹤 job status
- 不可重複累加

## 11. Idempotency 與重試規則

必要欄位：
- request_id
- idempotency_key

規則：
- request_id 全域唯一。
- usage_events.request_id unique。
- cost_ledger.request_id unique。
- provider timeout 後不得盲重送。
- 重試前先查 gateway_requests 先前狀態。

gateway_requests 狀態機：
- PENDING：已受理，尚未呼叫 provider。
- IN_FLIGHT：呼叫中。
- SUCCESS：已寫 usage + ledger。
- FAILED_RETRYABLE：可重試失敗。
- FAILED_FINAL：不可重試失敗。
- UNKNOWN_PROVIDER_STATE：timeout 或網路中斷，不確定 provider 是否成功。
- RECONCILING：待背景對帳確認。

## 12. Budget Reservation 狀態機

流程：
1. 預估成本。
2. 建立 reservation（RESERVED）。
3. 呼叫 provider。
4. 成功後 reservation -> SETTLED。
5. 失敗時 reservation -> RELEASED。
6. UNKNOWN_PROVIDER_STATE -> PENDING_RECONCILIATION。
7. 對帳後補正為 SETTLED 或 RELEASED。

一致性要求：
- 同一 request_id 只能對應一筆最終 settlement。
- 保證 reservation + ledger 狀態可追溯。

## 13. API Key 安全規範

加密：
- 採信封加密。
- DEK 加密 API key。
- KMS/master key 加密 DEK。
- 保存 kms_key_id、key_version。

顯示與存取限制：
- 前端不可取得完整 key。
- 一般 API 不回傳完整 key。
- log、匯出不得出現完整 key。
- 管理者預設只能看 masked key。

高風險操作（需二次確認或雙人覆核）：
- 解密 key
- 停用主要 key
- 修改全公司 hard limit
- 開放高價模型
- 大量匯出成本資料

## 14. Gateway 穩定性與錯誤規範

預設：
- connect timeout: 5s
- provider timeout: 60s
- retry: 最多 1 次

retryable：
- 429, 500, 502, 503, 504, network error

non-retryable：
- 400, 401, 403, hard limit exceeded

必備能力：
- rate limit
- circuit breaker
- request timeout
- provider error mapping
- standard error response
- request tracing

標準錯誤格式：
- request_id
- error_code
- message
- retryable

## 15. LLM 使用邊界治理

LLM 可用於：
- 申請內容摘要與分類
- 成本異常摘要
- 月報文字草稿
- token 節省建議
- 政策問答

LLM 禁止用於：
- 核准權限
- 調整預算
- 解密 API key
- 停用 API key
- 刪除資料
- 繞過審核
- 高風險直接執行

固定流程：
- LLM 建議 -> 人工審核 -> 系統規則執行 -> audit log

## 16. 告警規則與告警風暴控制

初版規則：
- 與近 7 日同時段平均比較超過 N 倍告警（預設 N=3）。
- 設最低流量門檻避免誤報。

告警類型：
- 成本暴增
- token 暴增
- API key 到期
- API key 未輪替
- 部門 soft limit 接近
- 部門 hard limit 命中
- provider error rate 過高
- worker lag 過高

治理：
- 相同來源與類型在冷卻時間內合併。
- 告警抑制窗口（maintenance window）。
- 重複告警去重 key。

## 17. 可觀測性與稽核

每個請求必帶：
- request_id
- trace_id
- user_id
- department_id
- project_id
- provider_id
- model_id

核心指標：
- Gateway p95 latency
- provider error rate
- timeout rate
- retry count
- budget reject count
- rate limit reject count
- cost drift
- worker lag
- DB query latency
- partition creation status

audit_logs 最低要求：
- actor_user_id
- action
- resource_type/resource_id
- source
- before_json/after_json
- ip_address
- created_at

## 18. 匯出治理

匯出策略：
- 所有 CSV / Excel 匯出必走 export_jobs。
- 大查詢不可同步阻塞 API。
- 匯出檔需 expires_at。
- 下載行為寫入 audit log。
- 依角色控制可匯出欄位與遮罩策略。

## 19. API 規格基準

主要 API：
- POST /auth/login
- GET /me
- GET /dashboard/summary
- GET /dashboard/alerts
- GET/POST/PATCH /users
- GET/POST/PATCH /departments
- GET/POST/PATCH /projects
- GET/POST/PATCH /api-keys
- POST /api-keys/{id}/rotate
- POST /api-keys/{id}/disable
- GET/POST/PATCH /models
- GET /usage-events
- GET /costs/summary
- GET /costs/by-user
- GET /costs/by-department
- GET /costs/by-model
- GET/POST /approval-requests
- POST /approval-requests/{id}/approve
- POST /approval-requests/{id}/reject
- POST /exports
- POST /gateway/chat

所有列表 API 必須支援：
- pagination
- sorting
- time range filter
- timezone
- scope filter

## 20. 測試與驗收矩陣

必測：
- 無權限不可呼叫模型。
- Manager 不能查其他部門資料。
- Finance 不能解密 API key。
- 敏感操作必有 audit log。
- hard limit 阻擋，soft limit 告警。
- request_id 重試不重複計費。
- ledger 能追 price_version_id。
- model_prices 區間不可重疊。
- usage_events 進正確月分區。
- Dashboard 走 summary。
- 匯出走 export_jobs。
- provider timeout 不拖垮 Gateway。
- key 不出現在 log/response/export。

## 21. 備份與災難復原

最低要求：
- PostgreSQL 每日備份。
- 支援 PITR。
- 每月 restore drill。
- 定義 RPO/RTO。

V1.1 目標：
- RPO：15 分鐘
- RTO：4 小時

演練驗收：
- 有完整還原步驟。
- 有演練報告（起訖時間、資料完整性、異常與改善）。
- 演練失敗必須追蹤修復。

## 22. 里程碑與工期

> 2026-12-12：phase 劃分與驗收已依架構契約 v2 修訂為 M0～M6，見 §25.9。本節 W1～W10 工期表保留為歷史版本。

建議工期：8-10 週。

階段：
- W1-W2：基礎架構、DB schema、登入、RBAC、scope filter。
- W3-W4：API key、模型價格、AI 帳號、申請流程、audit log。
- W5-W6：Gateway、idempotency、budget reservation、events、ledger。
- W7-W8：Dashboard、summary、alerts、export_jobs、分區自動化。
- W9-W10：壓測、資安檢查、對帳測試、restore drill、UAT。

## 23. 上線門檻（Go-Live Gate）

全部成立才可上線：
- 權限衝突規則已實作。
- 資料域隔離測試矩陣通過。
- API key 明文不外洩。
- 重試不重複計費。
- ledger 可對帳。
- 分區與保留策略可運作。
- Dashboard 不掃原始大表。
- 匯出有治理與 audit。
- 高風險操作具雙重防護。
- provider timeout 不拖垮服務。
- 備份可成功還原。

## 24. V1.1 實作落地策略（本專案採用）

本專案會以以下目標落地：
- 先交付可執行的嚴謹骨架與核心流程。
- 先釘死資料正確性與安全性，再擴頁面細節。
- 所有關鍵邏輯提供可測試接口與可觀測欄位。
- 保留未來擴充到 ClickHouse / Kubernetes 的演進路徑。

以上規格是開發、測試、上線三方共同契約。

## 25. 架構契約 v2：AI 資源與價值治理（2026-12-12，待 Owner 核准）

狀態：Owner 已有條件接受架構修正案。本節是修訂後的契約與最小 schema 差異。標「待核准」的選項，要等 Owner 明確核准才生效。本節核准前，不實作任何 schema 或程式。

### 25.1 不變式（所有 phase 都要守）

1. 不假設用量永遠是 token、API 或單一貨幣。
2. 原始量測、牌價估算、供應商帳單、有效成本、內部分攤成本、內部正規化單位，六者分開存，不可互相加總。
3. 每個會計階段只有一個權威寫入路徑；新舊 schema 可以暫時並存，但不可成為兩本互相競爭的帳。
4. 「零用量」和「未知用量」不同；「未知歸屬」保持未知，不用匯入者、帳號擁有人或任何人代替。
5. 分攤只是內部政策結果，不可標成個人實測用量。
6. 金額一律保留 ISO 4217 幣別與原始精度；不同幣別不可隱式加總。
7. 歷史價格與政策版本只增不改；可用原版本重算歷史交易。
8. 品質評估在邏輯上獨立於財務結算；AI 產生的分數不是員工績效判定。
9. 不支援消費者帳號共享、繞過用量上限、未授權的瀏覽器 session 收集或秘密監控。
10. 證據不足或分母不合法時，ROI 等指標回傳「未定義」，不捏造數值。

### 25.2 契約（概念 → 承載位置）

| 契約 | 承載（★ 為重用既有模組） | 要點 |
| --- | --- | --- |
| 資源供應商與資源類型 | ★`ai_accounts.vendor/product/plan`；★`api_keys` | 新增 `resource_kind`（API、SUBSCRIPTION、SEAT_PLAN、CREDIT_PACK、COMPUTE、MEDIA） |
| 購買的資源、訂閱合約、具名席位、授權共享池 | ★`ai_accounts`（購買的資源）＋★`asset_contracts`（合約與攤提）＋★`ai_account_access_grants`（授權使用者／具名席位） | 資源池是一等概念：`ai_accounts` 加 `pool_kind`（INDIVIDUAL／SHARED）、`owner_subject`、`payer_subject`、`capacity_known`；grants 加 `subject_type`（USER／SERVICE_ACCOUNT）、`is_named_seat` |
| 計量維度與單位 | 新 `meter_dimensions` | 可加總或不可加總、單位、數值類型；新增維度只加資料列 |
| 額度政策與執行能力 | 新 `pool_constraints`；M2 取代 ★`resource_limit_states` 的 4 個固定欄位 | 一個資源池可有多條同時生效的約束；每條各自記容量（可為未知）、固定或滾動時窗、重置規則、量測可得性，以及執行能力：LOCAL_ENFORCED、PROVIDER_ENFORCED、OBSERVABLE_ONLY、ESTIMATED、UNKNOWN |
| 用量量測與歸屬 | 新 `usage_measurements`；★`usage_events`（gateway 原始請求）、★`resource_usage_events`（外部匯入）保留為來源 | 量測可靠度與歸屬粒度分成兩個欄位（見 25.4） |
| 定價與財務交易 | 新 `policy_versions`（定價、分攤、捨入、正規化、品質評估器共用）＋新 `cost_line_items`（對應 FOCUS）；★`model_prices` 留給 M2 前的 gateway；★`billing_imports`、★`reconciliation_issues` | 價格的生效時間和系統得知時間分開；定價模型以程式註冊、以資料列選用 |
| 成本分攤 | 新 `allocation_runs`、`allocation_lines` | 平均、實測比例、政策加權、混合；明列閒置與未歸屬；最大餘數法加固定 tie-break |
| 任務、產出、品質、採用、價值 | 新 `tasks`、`task_attempts`、`artifact_contributions`、`artifact_assessments`；★`work_outputs`（當作產出版本）；★`usage_purposes`；★`approval_requests`（用途審查，D09 和部門範圍修好後才用） | 產出成本用同一套分攤機制，分給產出時保留「未分配」部分 |

### 25.3 最小 schema 差異

候選設計原本是 11 張新表。修訂後仍是 11 張，但資源池、授權使用者、產出版本、採用決定、價值主張都改成擴充既有表或合併進同一張表，沒有增加表數。

**新表（11）**

| 表 | 主要欄位 | 守住的不變式 |
| --- | --- | --- |
| `meter_dimensions` | `code` UNIQUE、`unit`、`additive` BOOL、`value_kind`（COUNT／DURATION／CREDIT／MONEY／CONCURRENCY／SEAT） | 1 |
| `pool_constraints` | `ai_account_id`、`meter_dimension_id`、`currency` NULL、`capacity` NUMERIC NULL、`window_kind`（NONE／FIXED／ROLLING）、`window_length`、`reset_anchor`、`enforcement`、`measurement_availability`、`policy_version_id` | 1；容量未知時不得算使用率 |
| `usage_measurements` | `source_kind`＋`source_id`、`provider_event_id`、`meter_dimension_id`、`quantity` NULL、`is_zero` 由 quantity=0 判斷、`reliability`、`attribution_granularity`、`consumer_subject`、`initiating_actor_id`、`recording_actor_id`、`ai_account_id`、`task_attempt_id` NULL、`covered_period_start/end`、`observed_at`、`estimation_method`、`policy_version_ids` JSONB；UNIQUE(`source_kind`,`provider_event_id`,`meter_dimension_id`)；CHECK：quantity 為空 ⇔ reliability=UNKNOWN | 4、5 |
| `policy_versions` | `kind`（PRICING／ALLOCATION／ROUNDING／NORMALIZATION／QUALITY_EVALUATOR）、`code`、`version_no`、`strategy_code`、`currency` NULL、`effective_from/to`、`recorded_at`、`parameters_json`、`content_hash`；UNIQUE(`kind`,`code`,`version_no`)；只增不改 | 7 |
| `cost_line_items` | FOCUS 欄位：`charge_period_start/end`、`provider_name`、`service_name`、`sub_account_ref`、`resource_id`、`charge_category`（USAGE／PURCHASE／CREDIT／ADJUSTMENT／REFUND／TAX）、`consumed_quantity/unit`、`pricing_quantity/unit`、`amount` NUMERIC(28,12)、`currency` CHAR(3)、`cost_basis`（LIST_PRICE_ESTIMATE／PROVIDER_BILLED／EFFECTIVE）、`source_ref`、`pricing_policy_version_id`、`billing_import_id`；UNIQUE(`source_ref`,`cost_basis`)；只增不改，用 ADJUSTMENT／REFUND 修正 | 2、3、6 |
| `allocation_runs` | `source_line_item_ids` 或合約期間、`allocation_policy_version_id`、`rounding_policy_version_id`、`currency`、`source_total`、`input_hash`、`status`；UNIQUE(來源, 政策版本) | 3、5 |
| `allocation_lines` | `allocation_run_id`、`target_type`（USER／SERVICE_ACCOUNT／DEPARTMENT／PROJECT／TASK／ARTIFACT／IDLE／UNATTRIBUTED／UNALLOCATED）、`target_id` NULL、`amount`、`basis_quantity` NULL、`rounding_adjustment`；守恆：Σ`amount` = `source_total` | 2、5 |
| `tasks` | `tenant_id`、`project_id`、`usage_purpose_id`、`task_type`、`status` | — |
| `task_attempts` | `task_id`、`attempt_no`、`started_at/ended_at`、`outcome` | — |
| `artifact_contributions` | `work_output_id`、`contributor_kind`（HUMAN／AI）、`user_id` 或 `ai_account_id`、`role` | 不可捏造貢獻比例 |
| `artifact_assessments` | `work_output_id`、`kind`（QUALITY／ACCEPTANCE／ADOPTION／REWORK／VALUE_ESTIMATED／VALUE_VERIFIED）、`evaluator_policy_version_id`、`result`、`score` NULL、`uncertainty` NULL、`evidence_ref`、`is_ai_generated`、`assessed_by_user_id` NULL、`supersedes_id` NULL、`amount`／`currency` NULL（只在價值類） | 8；修正歷史用 `supersedes_id` 保留 |

**擴充既有表**

| 表 | 變更 |
| --- | --- |
| `ai_accounts` | `resource_kind`、`pool_kind`、`owner_subject`、`payer_subject`、`capacity_known`、`attribution_capability`（PER_USER／PER_KEY／AGGREGATE_ONLY） |
| `ai_account_access_grants` | `subject_type`、`is_named_seat`、`valid_from/to` |
| `api_keys` | `ai_account_id` NULL（虛擬金鑰掛在哪個資源池）、`attribution_capability` |
| `resource_usage_events` | `recording_actor_id`、`attribution_status`（MEASURED／SELF_REPORTED／UNKNOWN／LEGACY_UNVERIFIED）；`actor_user_id` 不再預設為匯入者（MS-D30） |
| `cost_ledger` | `cost_basis` 預設 `LIST_PRICE_ESTIMATE`（標明舊資料不是帳單） |
| `model_prices` | `recorded_at`（得知時間） |
| `work_outputs` | `task_id`、`artifact_key`、`version_no`、`external_ref`（授權的 PR、文件、研究結果、工單、設計）、`completion_status`；`cost_usd`、`value_usd` 改為唯讀舊欄位 |
| `usage_purposes` | `category`（AUTHORIZED_BUSINESS／RESEARCH／TRAINING／PERMITTED_PERSONAL／SUSPECTED_POLICY_VIOLATION／UNKNOWN） |
| `ai_account_credentials` | `credential_type` 只留 API_KEY／OAUTH_TOKEN；舊 PASSWORD／COOKIE 改狀態 DEACTIVATED，不刪 |

內部正規化單位不存表：讀取時用原始量測和 NORMALIZATION 政策版本計算，標明是管理指標。

### 25.4 量測與歸屬

- 可靠度：PROVIDER_REPORTED、LOCALLY_MEASURED、ESTIMATED、SELF_REPORTED、UNKNOWN。
- 歸屬粒度：USER、SERVICE_ACCOUNT、VIRTUAL_KEY、TASK、PROJECT、SHARED_POOL、PROVIDER_AGGREGATE、UNATTRIBUTED。
- 角色分開：實際使用者（`consumer_subject`）、發起者、記錄者、資源擁有者、付款者（後兩者來自資源池）、產出貢獻者（`artifact_contributions`）。
- 一個事件可以消耗多個維度：一個來源事件對應多筆 `usage_measurements`。
- 供應商只給彙總時：歸屬為 PROVIDER_AGGREGATE，只能做政策分攤，報表標「分攤」，不標「實測」。

**MS-D30 修正與歷史資料遷移**

1. 程式修正：不再把匯入者填成使用者；沒給使用者時歸屬為 UNKNOWN。
2. 歷史分類：比對 `audit_logs` 的 RESOURCE_USAGE_EVENT_CREATE。若 `actor_user_id` 與記錄者不同，代表 ADMIN／FINANCE 明確指定，標 SELF_REPORTED；若相同，無法分辨是指定還是預設，標 LEGACY_UNVERIFIED。
3. LEGACY_UNVERIFIED 的列：原值保留供稽核，但不進個人報表，分攤時視為 UNATTRIBUTED。
4. 遷移產出一份計數報告（各狀態筆數、金額），交 Owner 檢查；不刪任何列。

### 25.5 共享訂閱與分攤

- 例：公司買 USD 100／月的資源池，三位員工各自識別。公司帳單永遠是 USD 100。分攤結果的總和也必須是 USD 100，含閒置與未歸屬。
- 容量未知的訂閱：不算使用率，只顯示實際量測與「容量未知」。
- 捨入：最大餘數法，tie-break 依 `target_type`、`target_id` 排序（待核准）；原始精度與捨入政策版本都記錄。
- 必須處理：負數調整、退款、credit、零用量期間、未知歸屬、部分期間（依天數比例，政策可設定）、重複匯入（唯一鍵擋下）。

### 25.6 財務權威與遷移

| 會計階段 | 唯一權威寫入路徑 | 舊表處理 |
| --- | --- | --- |
| 量測 | gateway 和匯入在同一交易中寫來源事件與 `usage_measurements` | `usage_events`、`resource_usage_events` 繼續當來源事件 |
| 牌價估算 | M2 起只有 `cost_line_items`（LIST_PRICE_ESTIMATE） | `cost_ledger` 停止寫入，保留唯讀 |
| 供應商帳單 | 只有帳單匯入能寫 PROVIDER_BILLED | 歷史牌價估算永遠不改標為帳單 |
| 有效成本 | 由帳單加調整、credit 計算出 EFFECTIVE | — |
| 內部分攤 | 只有 `allocation_runs`／`allocation_lines` | — |

- 讀取路徑：M2 先讓報表讀新表，舊報表 API 保留回應格式。
- 回填：歷史 `cost_ledger` 依原 `price_version_id` 轉成 LIST_PRICE_ESTIMATE 列。
- 影子比對：切換期每日比對新舊加總（依 key、日、幣別），不一致寫入 `reconciliation_issues`；不一致為 0 才停舊寫入。
- 防重複：來源唯一鍵、帳單行唯一鍵、分攤（來源, 政策版本）唯一鍵、既有 idempotency key。
- 遷移失敗：只能向前修復（新表只增不改，用 ADJUSTMENT 修正）；切換旗標可退回舊寫入路徑，直到影子比對結束。
- 歷史重播：用原政策版本和原始量測重算，正規化 JSON 後比對 `content_hash`。
- 幣別：初期只允許同幣別結算與分攤；不同幣別加總直接報錯或分開列；日後加匯率只新增表，不改既有紀錄。

### 25.7 憑證治理（MS-D31，待核准：選項 A 加官方 OAuth 與企業授權）

1. 凍結：先禁止新建或修改 PASSWORD／COOKIE 類憑證。
2. 盤點：依類型、帳號、授權人數、最後使用時間列出報告給 Owner；不印出密文或明文。
3. 遷移：每個帳號由 Owner 核准改用 API key、官方 OAuth、企業 SSO、具名席位或供應商授權的共享池。
4. 停用：舊憑證改 DEACTIVATED，授權不再能取得憑證；密文依核准的保存期保留。
5. 輪替：曾經可由多人取得的密碼或 cookie，建議帳號擁有人到供應商端更換。
6. 銷毀：保存期滿且 Owner 核准後才刪除密文，並留稽核紀錄。

### 25.8 任務、產出與價值

- 一個任務可用多個供應商與資源、產出多個產出；一個產出可有多位人類和 AI 貢獻者；一個用量可貢獻多個產出。
- 不重複計成本：任務成本只算一次，用分攤機制分給產出，無法歸屬的部分記 UNALLOCATED。
- 不要求存完整 prompt 或對話；存中繼資料和產出參照即可。
- 區分：完成、品質、接受、採用、重工、估計價值、已驗證價值。
- 指標：每個被接受產出的成本、每個被採用產出的成本、重工成本、已驗證節省。
- ROI =（效益 − 成本）／成本；效益成本比 = 效益／成本。缺證據或分母為 0 時回傳未定義。研究或探索任務可以不估金額。
- 個人資源效率報表（待核准）：依租戶政策和角色設定誰能看（本人、授權主管、財務），本人可看到自己的資料與查看紀錄，有保存期和人工複核；不寫死只有財務能看；AI 分數標明不是績效。
- 疑似違規用途只是調查訊號，由人決定結果，不自動懲處。

### 25.9 Phase 驗收項目（受影響部分）

| Phase | 新增或修改的驗收項目 |
| --- | --- |
| M0 | 不變。Owner 正式簽核前，檢查審核證據（審核者 A、C、D、E、F 的報告與原始輸出）。 |
| M1 | 租戶隔離、身分、憑證治理（25.7 第 1～5 步）、MS-D30 修正與歷史分類、25.3 全部 schema（含 `tenant_id`）、契約測試：新增計量維度與單位價格規則不改通用帳務程式（驗收 1）；未授權者看不到個人用量、產出、品質評估（驗收 10）。另外先修 M0 最終審核找到的 3 項：審批跨部門可讀、compose 埠綁定、`DATABASE_URL` 的 `?password=` 繞過。 |
| M2 | 權威財務不變式、多維計量與執行、保守預留、共享池分攤、可重現政策。驗收 2～7、11：第二種計價模型（分級或固定訂閱分攤）、多維同時約束與固定／滾動時窗／重置／容量未知、每種分攤法 1000 組以上生成案例且帳單總額依宣告精度完全守恆、捨入固定、負數調整、credit、零用量、未知歸屬、原政策版本重播結果相同、不同幣別不能隱式加總、USD 100 三人共享池（含部分未知歸屬與閒置）。影子比對不一致為 0 才切換。 |
| M3 | 接真實供應商資料與授權的用量收集；帳單匯入寫 PROVIDER_BILLED。 |
| M4 | 任務、產出、品質、採用、價值、用途審查流程。驗收 8～9：一個任務用多個供應商、產出多個產出，成本不重複；新增品質評估器不改財務結算程式。 |
| M5 | 部署、擴充性、向後相容、隱私、營運復原驗證。 |
| M6 | 真實客戶驗證。 |

測試數量是最低工程覆蓋，不代表普遍正確。
