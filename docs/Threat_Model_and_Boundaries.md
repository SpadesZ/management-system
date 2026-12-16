# 威脅模型與架構邊界（M0 精簡版）

> 2026-12-11（修正循環 1 更新：MS-D30～D33、正式環境設定規則、CI 依賴掃描阻擋；修正循環 2 更新：MS-D35～D38、常見字密碼、JWT 重複片段、CORS 主機標籤、APP_ENV 未設、compose 埠綁定；修正循環 3、4、5 更新：MS-D39～D57、DATABASE_URL 查詢參數、SASLprep 正規化、鍵盤順序、init_db 百分號；2026-12-16 根因修正：MS-D58～D61、帳號密碼政策與登入檢查、角色正規化）。只描述現況與 M0 的處理，不是完整安全設計。缺陷 ID 對應 `docs/Known_Defects.md`。

## 1. 元件與邊界

| 元件 | 角色 | 信任等級 |
| --- | --- | --- |
| 瀏覽器前端（Vue） | 管理介面，只持有登入後的 Bearer JWT（存在 localStorage） | 不受信任 |
| 後端 API（FastAPI） | 控制面：使用者、部門、專案、審批、預算、成本、匯出、LAVA 設定 | 受信任 |
| Gateway（`POST /gateway/chat`） | 資料面：替使用者呼叫 LLM 供應商，做預算預留、計價、記帳 | 受信任；處理財務 |
| AI 助理（`/assistant/chat`） | 用 LAVA 綁定的供應商金鑰回答問題 | 受信任；目前不經預算（MS-D10） |
| Worker | 背景工作（匯出等），與後端共用程式與資料庫 | 受信任 |
| PostgreSQL | 所有業務資料、成本帳、稽核紀錄、加密後的供應商金鑰 | 受信任 |
| Redis | 速率限制等暫存資料 | 受信任，不存帳務真相；目前沒有密碼，compose 只綁 127.0.0.1（MS-D36） |
| 外部 LLM 供應商 | 回傳答案與用量；可能失敗、逾時、重複計費 | 不受信任（回應內容與用量都要驗證） |

信任邊界：

1. 瀏覽器 ↔ API：JWT 驗證、RBAC。CORS 只開放設定中列出的來源（MS-D12 已修）。
2. API ↔ 資料庫：連線帳密來自設定；正式環境拒絕預設密碼（MS-D06 已修；查詢參數與 SASLprep 繞過見 MS-D41、D44、D45）。資料庫裡已存在的種子管理員密碼在正式類啟動時一併處理（MS-D52）。
3. API ↔ 供應商：供應商金鑰以信封加密存放（DEK + 主金鑰）；主金鑰格式錯誤時正式環境拒絕啟動（MS-D05 已修）。
4. 使用者 ↔ 財務控制：預算檢查、預留、結算、帳本。這是產品核心，現有缺陷見 MS-D01～D04、D10、D17。
5. 組織 ↔ 組織：目前沒有租戶概念（MS-D14），只能單一組織使用。

## 2. 要保護的資產

- 供應商 API 金鑰與主金鑰。
- 預算與成本帳本的正確性（多扣、少扣、超支都是財務損失）。
- 使用者帳號與角色（誰能核准、誰能花錢）。
- 稽核紀錄的完整性。
- 各部門／專案的用量與成本資料（內部機密）。

## 3. 攻擊者與情境

| 攻擊者 | 能做什麼 | 主要風險 | 相關缺陷 | 處理 phase |
| --- | --- | --- | --- | --- |
| 網路上的匿名者 | 呼叫公開端點 | 自助註冊後直接成為員工並可用 gateway；登入不限次數可暴力猜密碼，註冊回 409 可確認帳號存在 | MS-D08、D35 | M1 |
| 一般員工 | 登入後呼叫 API | 觸發 LAVA 對外呼叫、用助理繞過預算、自己核准自己 | MS-D09、D10、D11 | M1／M2 |
| 惡意或出錯的併發客戶端 | 同時送大量請求 | 預留未計入、沒有鎖，可一起超支 | MS-D01 | M2 |
| 供應商異常 | 逾時、錯誤、重複回應 | 不可重試的錯誤被重送，可能重複計費 | MS-D04 | M3（M2 故障注入） |
| 部署者設定錯誤 | 用範例 `.env` 上線 | 預設密鑰被猜到、JWT 可偽造 | MS-D05、D06、D12 | M0（已修） |
| 部署者設定錯誤 | 原生部署時漏設 `APP_ENV` | 預設 development，所有正式檢查都不跑（容器映像已預設 production） | MS-D37 | M1 |
| 同網段的人 | 連到 compose 對外的資料庫、Redis 埠 | 用範例密碼連 DB、改寫或清空無密碼的 Redis | MS-D36（埠已改綁 127.0.0.1；Redis 密碼與正式檢查 `REDIS_URL` 未做） | M0（埠）／M1 |
| 供應鏈 | 依賴套件被竄改或有漏洞 | 建置時拿到不同套件；已知漏洞 | MS-D07（已修）、D27、D28、D29、D33、D38 | M0／M1／M5 |
| 記錄或匯入用量的人（ADMIN／FINANCE／MANAGER、匯入流程） | 建立沒有指定使用者的用量事件 | 供應商只給彙總用量時，系統把用量歸到記錄者名下：捏造個人歸屬，可能誤判員工用量或分攤成本 | MS-D30 | M1 |
| 其他部門的 MANAGER／FINANCE | 讀審批列表 | 看到其他部門員工的審批申請與理由 | MS-D40 | M1 |
| 取得 AI 帳號授權的員工、授權他人的管理者 | 在帳號上存登入密碼或 cookie，再授權給多人 | 多人共用同一組帳號憑證：違反供應商條款、無法個人歸屬、離職後憑證仍在流通 | MS-D31 | M1（需 Owner 決定） |
| 取得資料庫存取的人 | 讀資料表 | 讀到 LAVA 明文金鑰（相容回退） | MS-D18 | M1 |

## 4. M0 已落實的控制

- 正式環境（`APP_ENV` 不是 development／dev／local／test）啟動時檢查設定，任何一項不安全就拒絕啟動，錯誤訊息只列設定名稱，不印出值。未知的 `APP_ENV` 也拒絕（fail closed）。
  規則（修正循環 1、2）：範例值不分大小寫與前後空白；管理員密碼至少 12 字元、4 類字元中至少 3 類、不能大半是同一字元、不能包含範例值；資料庫密碼（`DATABASE_URL` 內與 `POSTGRES_PASSWORD`）至少 12 字元、不能包含 `llm_finops`；兩種密碼都不能只是常見字（短清單 `COMMON_PASSWORD_BASE_WORDS`）加數字或符號；JWT 密鑰至少 32 字元、至少 8 種字元、不能是一小段重複；
  修正循環 3：`DATABASE_URL` 不得用查詢參數帶連線憑證（`password`、`passfile`、`service`、`servicefile`），因為 driver 會用它覆蓋已檢查的密碼（MS-D41）；密碼檢查把仿字讀成字母、拒絕鍵盤或字母順序（MS-D42）；JWT 密鑰不能含範例值或大半依序打字（MS-D43）；主金鑰必須能建立 `Fernet(key)` 且不是全同位元組；CORS 每個來源都必須是 `https://host[:port]`，主機名稱每一段都是合法標籤。
  修正循環 4（第 4 輪審核 G、H 的發現）：循環 3 的查詢參數檢查只比對原樣名稱，名稱前後加空白或控制字元仍能繞過（MS-D44）；現在查詢參數名稱必須是小寫 libpq 關鍵字格式，並用 driver 實際會送給 libpq 的參數（`psycopg2.extensions.parse_dsn`）再確認實際密碼就是被檢查的密碼。所有密碼與密鑰先做 PostgreSQL SCRAM 的 SASLprep 正規化（去掉軟連字號等不可見字元、全形轉半形）再比對（MS-D45）；管理員密碼拒絕範例值的變形（MS-D46）與鍵盤順序（含上下列相鄰，MS-D47）；JWT 密鑰與主金鑰也套用仿字、全形與常見字規則，主金鑰解碼後不得全是可列印文字（MS-D49）；URL 編碼的 `%` 不再讓 `init_db` 當掉或印出密碼（MS-D48）；port 錯誤改報設定錯誤（MS-D50）。當時仍未擋的不在短清單上的常見字，已在 2026-12-16 根因修正以 zxcvbn 強度估計處理（見下）。
  修正循環 5（第 5 輪審核 I、J 的發現）：設定檢查只看設定值，資料庫裡已存在、仍是範例密碼的種子管理員可以登入（MS-D52）；現在正式類環境啟動時，種子管理員改成設定的密碼，其他仍是範例密碼的有效 ADMIN 帳號讓 API 與 worker 拒絕啟動。密碼規則補上：鍵盤數字列對齊（MS-D53）、清單上的常見字多幾個字母、一小段重複、資料庫密碼重複字元（MS-D47、MS-D54）、bcrypt 只用前 72 個位元組（MS-D55）、主金鑰與 JWT 的漏洞（MS-D56）。限制：資料庫走 trust 或 peer 認證（例如 unix socket）時不需要密碼，這是 PostgreSQL 伺服器的設定，應用程式檢查不到；正式部署必須用 scram-sha-256。
  根因修正（2026-12-16，S1 驗收反覆失敗的根因，詳見 `docs/M0_S1_Root_Cause.md`，MS-D58～D61）：前幾輪每次只補審核者舉的例子。根因有四：(A) 角色有兩種定義，資料庫可存 `admin`、` ADMIN ` 等寫法，啟動檢查只認 `== "ADMIN"`、權限卻另外正規化（MS-D58）；(B) 啟動檢查只看 ADMIN 角色（MS-D59）；(C) 密碼規則只用在設定值，建立、修改、註冊帳號與登入都不檢查（MS-D60）；(D) 改 `DEFAULT_ADMIN_EMAIL` 後種子用固定員工編號 `ADMIN0001` 撞唯一鍵（MS-D61）。修正：單一角色正規化函式（`app.core.rbac.canonical_role_code`），ORM、schema、權限、範圍、token 都用它，migration `5b7e2c9d4a13` 正規化既有資料並加 CHECK constraint；同一套密碼政策（既有規則加 zxcvbn 估計 ≥ 10^12）用在設定、建立／修改／註冊與每次登入，正式類環境登入時不合格就回 403 `AUTH_PASSWORD_CHANGE_REQUIRED` 並寫稽核；正式類啟動檢查所有角色的啟用帳號是否用公開範例密碼；`python -m app.cli reset-password` 作為復原路徑；種子員工編號取下一個空號。限制：開發類環境不檢查帳號密碼；修正前已發出的 token 不會撤銷（到期前仍有效）；不是範例密碼的弱密碼只在登入時擋，不在啟動時擋（啟動只試公開範例密碼，避免每次啟動對每個帳號做字典比對）；帳號多時啟動變慢。
  API、worker、Alembic migration 都在載入其他模組前檢查，被拒時只印說明、結束碼 1；設定格式錯誤（pydantic 驗證失敗）也一樣，只列設定名稱。Alembic 只用通過檢查的設定物件的 `database_url`，不另外讀環境變數。
  `APP_ENV` 沒設時預設 development 並記 warning（MS-D37）；後端容器映像預設 `APP_ENV=production`。
- Docker Compose 把 PostgreSQL、Redis、backend、frontend 都綁在 127.0.0.1（MS-D36、MS-D39）；backend 與 frontend 要開到區網必須刻意設定 `COMPOSE_BIND_ADDRESS`。
- 主金鑰格式錯誤：正式環境拒絕；開發環境推導並記警告。
- CORS 來源改由 `CORS_ALLOWED_ORIGINS` 設定；不再允許 credentials（前端只用 Bearer token）。
- 後端依賴以雜湊鎖定（`requirements.lock`、`requirements-dev.lock`），安裝時 `--require-hashes`；前端以 `package-lock.json` 與 `npm ci` 安裝。
- CI：9 格原生安裝矩陣、Docker Compose 全套、前端 Node 20／22（含 build 產物載入登入頁檢查）、秘密掃描（阻擋）、依賴漏洞掃描（阻擋：pip-audit 掃正式與開發 lock，npm audit 掃正式依賴的 high／critical；已登記的公告列在允許清單 `backend/security/pip-audit-allowlist.txt`、`frontend/security/npm-audit-allowlist.txt`）。
- 每個未修缺陷都有可執行的重現測試或檢查指令。

## 5. 架構邊界（給後續 phase）

- 財務控制（預算評估、預留、結算、帳本）集中在 `backend/app/services/budget.py` 與 gateway 路由。M2 起，所有會花錢的路徑（gateway、助理、LAVA 連線測試）都必須經過同一個財務控制路徑，否則停用。
- 重試權責：目前在 `gateway_provider.py` 的 tenacity 裝飾器。M3 要集中成唯一一層，並停用或協調 SDK 內建重試。
- 租戶隔離（M1）會加在資料模型與查詢範圍（`scope_filter.py`）上，不另起新服務。
- 用量歸屬（M1）：供應商只給彙總用量時，個人歸屬必須保持「未知」，不得用記錄者或帳號擁有人代替（MS-D30）。
- 成本幣別（M2）：加總前必須依幣別分組或用有日期的匯率換算（MS-D32）。
- M0 沒有引入新框架或新基礎設施；只加測試、鎖定檔、CI 與設定檢查。
