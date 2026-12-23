# 威脅模型與架構邊界（M0 精簡版）

> 2026-12-11（修正循環 1 更新：MS-D30～D33、正式環境設定規則、CI 依賴掃描阻擋；修正循環 2 更新：MS-D35～D38、常見字密碼、JWT 重複片段、CORS 主機標籤、APP_ENV 未設、compose 埠綁定；修正循環 3、4、5 更新：MS-D39～D57、DATABASE_URL 查詢參數、SASLprep 正規化、鍵盤順序、init_db 百分號；2026-12-16 根因修正：MS-D58～D61、帳號密碼政策與登入檢查、角色正規化；第二輪根因修正：MS-D62～D80、token 綁定環境與憑證版本、權限表漂移、已知字與外洩清單）。只描述現況與 M0 的處理，不是完整安全設計。缺陷 ID 對應 `docs/Known_Defects.md`。

## 1. 元件與邊界

| 元件 | 角色 | 信任等級 |
| --- | --- | --- |
| 瀏覽器前端（Vue） | 管理介面，只持有登入後的 Bearer JWT（存在 localStorage） | 不受信任 |
| 後端 API（FastAPI） | 控制面：使用者、部門、專案、審批、預算、成本、匯出、LAVA 設定 | 受信任 |
| Gateway（`POST /gateway/chat`） | 資料面：替使用者呼叫 LLM 供應商，做預算預留、計價、記帳 | 受信任；處理財務 |
| AI 助理（`/assistant/chat`） | 用 LAVA 綁定的供應商金鑰回答問題 | 受信任；目前不經預算（MS-D10） |
| Worker | 背景工作（匯出等），與後端共用程式與資料庫 | 受信任 |
| PostgreSQL | 所有業務資料、成本帳、稽核紀錄、加密後的供應商金鑰 | 受信任 |
| Redis | 速率限制等暫存資料 | 受信任，不存帳務真相；compose 只綁 127.0.0.1，M1 第二批起要密碼（`--requirepass`），正式類環境的 `REDIS_URL` 必須帶強密碼（MS-D36） |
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
| 部署者設定錯誤 | 原生部署時漏設 `APP_ENV` | 預設 development，所有正式檢查都不跑（容器映像已預設 production） | MS-D37（M1 第二批已修，待審：沒設 `APP_ENV` 一律拒絕啟動） | M1 |
| 同網段的人 | 連到 compose 對外的資料庫、Redis 埠 | 用範例密碼連 DB、改寫或清空無密碼的 Redis | MS-D36（埠已改綁 127.0.0.1；Redis 密碼與正式檢查 `REDIS_URL` 在 M1 第二批已修，待審） | M0（埠）／M1 |
| 供應鏈 | 依賴套件被竄改或有漏洞 | 建置時拿到不同套件；已知漏洞 | MS-D07（已修）、D27（M1 第二批只剩 python-jose／ecdsa，等 PX-2）、D28、D29、D33（M1 第二批已修）、D38 | M0／M1／M5 |
| 記錄或匯入用量的人（ADMIN／FINANCE／MANAGER、匯入流程） | 建立沒有指定使用者的用量事件 | 供應商只給彙總用量時，系統把用量歸到記錄者名下：捏造個人歸屬，可能誤判員工用量或分攤成本 | MS-D30（M1 S7 已修，待審：沒有使用者時 UNKNOWN、記錄者另存 `recording_actor_id`、資料庫 CHECK 擋「有使用者卻標未知」與「沒有使用者卻標歸屬」；歷史資料依稽核列分類，無法分辨的標 LEGACY_UNVERIFIED） | M1 |
| 其他部門的 MANAGER／FINANCE | 讀審批列表 | 看到其他部門員工的審批申請與理由 | MS-D40（M1 第一批已修，待審） | M1 |
| 取得 AI 帳號授權的員工、授權他人的管理者 | 在帳號上存登入密碼或 cookie，再授權給多人 | 多人共用同一組帳號憑證：違反供應商條款、無法個人歸屬、離職後憑證仍在流通 | MS-D31 | M1（需 Owner 決定） |
| 取得資料庫存取的人 | 讀資料表 | 讀到 LAVA 明文金鑰（相容回退） | MS-D18（M1 第二批已修，待審：解不開的值不再當明文使用；已存成明文的列在資料庫裡仍是明文，要由 ADMIN 重新輸入） | M1 |

## 4. M0 已落實的控制

- 正式環境（`APP_ENV` 不是 development／dev／local／test）啟動時檢查設定，任何一項不安全就拒絕啟動，錯誤訊息只列設定名稱，不印出值。未知的 `APP_ENV` 也拒絕（fail closed）。
  規則（修正循環 1、2）：範例值不分大小寫與前後空白；管理員密碼至少 12 字元、4 類字元中至少 3 類、不能大半是同一字元、不能包含範例值；資料庫密碼（`DATABASE_URL` 內與 `POSTGRES_PASSWORD`）至少 12 字元、不能包含 `llm_finops`；兩種密碼都不能只是常見字（短清單 `COMMON_PASSWORD_BASE_WORDS`）加數字或符號；JWT 密鑰至少 32 字元、至少 8 種字元、不能是一小段重複；
  修正循環 3：`DATABASE_URL` 不得用查詢參數帶連線憑證（`password`、`passfile`、`service`、`servicefile`），因為 driver 會用它覆蓋已檢查的密碼（MS-D41）；密碼檢查把仿字讀成字母、拒絕鍵盤或字母順序（MS-D42）；JWT 密鑰不能含範例值或大半依序打字（MS-D43）；主金鑰必須能建立 `Fernet(key)` 且不是全同位元組；CORS 每個來源都必須是 `https://host[:port]`，主機名稱每一段都是合法標籤。
  修正循環 4（第 4 輪審核 G、H 的發現）：循環 3 的查詢參數檢查只比對原樣名稱，名稱前後加空白或控制字元仍能繞過（MS-D44）；現在查詢參數名稱必須是小寫 libpq 關鍵字格式，並用 driver 實際會送給 libpq 的參數（`psycopg2.extensions.parse_dsn`）再確認實際密碼就是被檢查的密碼。所有密碼與密鑰先做 PostgreSQL SCRAM 的 SASLprep 正規化（去掉軟連字號等不可見字元、全形轉半形）再比對（MS-D45）；管理員密碼拒絕範例值的變形（MS-D46）與鍵盤順序（含上下列相鄰，MS-D47）；JWT 密鑰與主金鑰也套用仿字、全形與常見字規則，主金鑰解碼後不得全是可列印文字（MS-D49）；URL 編碼的 `%` 不再讓 `init_db` 當掉或印出密碼（MS-D48）；port 錯誤改報設定錯誤（MS-D50）。當時仍未擋的不在短清單上的常見字，已在 2026-12-16 根因修正以 zxcvbn 強度估計處理（見下）。
  修正循環 5（第 5 輪審核 I、J 的發現）：設定檢查只看設定值，資料庫裡已存在、仍是範例密碼的種子管理員可以登入（MS-D52）；現在正式類環境啟動時，種子管理員改成設定的密碼，其他仍是範例密碼的有效 ADMIN 帳號讓 API 與 worker 拒絕啟動。密碼規則補上：鍵盤數字列對齊（MS-D53）、清單上的常見字多幾個字母、一小段重複、資料庫密碼重複字元（MS-D47、MS-D54）、bcrypt 只用前 72 個位元組（MS-D55）、主金鑰與 JWT 的漏洞（MS-D56）。限制：資料庫走 trust 或 peer 認證（例如 unix socket）時不需要密碼，這是 PostgreSQL 伺服器的設定，應用程式檢查不到；正式部署必須用 scram-sha-256。
  根因修正（2026-12-16，S1 驗收反覆失敗的根因，詳見 `docs/M0_S1_Root_Cause.md`，MS-D58～D61）：前幾輪每次只補審核者舉的例子。根因有四：(A) 角色有兩種定義，資料庫可存 `admin`、` ADMIN ` 等寫法，啟動檢查只認 `== "ADMIN"`、權限卻另外正規化（MS-D58）；(B) 啟動檢查只看 ADMIN 角色（MS-D59）；(C) 密碼規則只用在設定值，建立、修改、註冊帳號與登入都不檢查（MS-D60）；(D) 改 `DEFAULT_ADMIN_EMAIL` 後種子用固定員工編號 `ADMIN0001` 撞唯一鍵（MS-D61）。修正：單一角色正規化函式（`app.core.rbac.canonical_role_code`），ORM、schema、權限、範圍、token 都用它，migration `5b7e2c9d4a13` 正規化既有資料並加 CHECK constraint；同一套密碼政策（既有規則加 zxcvbn 估計 ≥ 10^12）用在設定、建立／修改／註冊與每次登入，正式類環境登入時不合格就回 403 `AUTH_PASSWORD_CHANGE_REQUIRED` 並寫稽核；正式類啟動檢查所有角色的啟用帳號是否用公開範例密碼；`python -m app.cli reset-password` 作為復原路徑；種子員工編號取下一個空號。限制：開發類環境不檢查帳號密碼；修正前已發出的 token 不會撤銷（到期前仍有效）；不是範例密碼的弱密碼只在登入時擋，不在啟動時擋（啟動只試公開範例密碼，避免每次啟動對每個帳號做字典比對）；帳號多時啟動變慢。
  第二輪根因修正（第 7 輪審核 M、N 之後，詳見 `docs/M0_S1_Root_Cause.md` 第 6 節，MS-D62～D80）：(E) 憑證有生命週期、token 沒有：開發模式或舊版本簽的 token 在正式模式有效、改密碼不撤銷 token、token 壽命不限（MS-D63、D64、D68、D75），`role_permissions` 多一列就多一份權限（MS-D65）；(F) 已知字給得不完整、估計器只有英文字典且最壞要近 2 秒（MS-D62、D70、D71）。修正：token 帶 `env` 與 `cv`（`users.credential_version`，資料庫 trigger 在密碼、角色、狀態改變時加 1），不符或缺少就 401，升級後舊 token 全部失效；正式類 `JWT_EXPIRE_MINUTES` 1～1440；權限只採用程式內定義，正式啟動時權限表與定義不同就拒絕；已知字拆段並用在每個檢查點，加各語言「密碼」與離線外洩清單兩條規則，估計器有上限（最壞 < 0.5 秒）；角色正規化只處理 ASCII，線上、離線、stamp 資料庫一致。限制：token 仍無法個別撤銷（只能等到期或改密碼、角色、狀態）；註冊與登入沒有次數限制（MS-D35，M1）；強度估計不是證明，幾個不相關的一般英文字加年份仍可能被接受。
  第三輪根因修正（第 8 輪審核 O、P 之後，詳見 `docs/M0_S1_Root_Cause.md` 第 7 節，MS-D81～D90）：(G) 憑證的來源沒有記錄：開發模式（任何人可用範例密碼當管理員）寫進的帳號與密碼，在正式模式有效（MS-D81）；(H) 規則只看輸入的寫法、估計器高估多段組合：重音、仿字、反寫與「常見字＋分隔符＋常見字＋年份」通過（MS-D82～D85），`ß` 讓檢查出錯（MS-D86）。修正：每個帳號記錄密碼在哪個 `APP_ENV` 設定（migration `8c3f5a1e9d27`，ORM mapper event，任何寫入路徑都記錄），正式類登入只接受在正式類環境設定的憑證（否則 403、寫稽核），升級路徑是正式環境的 `reset-password` CLI；字詞規則與外洩清單也比對去重音、仿字換回、反寫的寫法；新增組合估計（≥ 10^12）；密碼檢查出錯一律拒絕。信任邊界的改變：開發類環境與正式類環境之間，資料庫裡的帳號憑證不再被信任，只有種子管理員在密碼等於通過檢查的 `DEFAULT_ADMIN_PASSWORD` 時例外。限制：直接用 SQL 寫入的帳號來源為未知（視同未在正式環境設定）；組合估計是模型，前 3,000 名常見字的兩字組合約兩成仍被接受（MS-D82）。
  第五輪（Owner 2026-12-18 決定，詳見 `docs/M0_S1_Root_Cause.md` 第 9 節，MS-D108～D109）：ADMIN 角色的密碼至少 16 字元，加在所有既有規則之後；在正式啟動的 `DEFAULT_ADMIN_PASSWORD`、建立、改密碼、改角色為 ADMIN、CLI、正式登入檢查。信任邊界的改變：伺服器看不出 hash 的長度，所以只有在明文檢查過時寫入、以 `JWT_SECRET_KEY` 衍生金鑰綁定目前 hash 的證明（`users.admin_rule_attestation`），才讓正式環境的 ADMIN 請求通過；SQL 改寫或複製的值無效。限制：長度不等於強度，16 字元以上的估計殘留仍在（MS-D100～D102）。
  第六輪（第 10 輪審核 S、T 之後，詳見 `docs/M0_S1_Root_Cause.md` 第 10 節，MS-D110～D117）：長度規則的「字元」改由 `app/core/password_characters.py` 定義（看不見的字與空白不算、以保守的字形群計算、原文與正規化取最少），一個碼位不會被算成多個（MS-D110）、看不見的填充字元不補長度（MS-D111）；所有角色的密碼都不能含未指派、私用區或 Unicode 14.0 之後的碼位，判斷不依 Python 版本（MS-D112）。信任邊界的改變：登入簽 token 時只用與驗證過的 hash 一起讀到的憑證版本，證明只在資料列仍是那個 hash 時寫入（MS-D114）；改帳號的 API 與 CLI 鎖住資料列，同一帳號的並行更新不能各自以舊狀態通過檢查（MS-D115）。殘留：證明與環境無關（MS-D117，M1）。
  API、worker、Alembic migration 都在載入其他模組前檢查，被拒時只印說明、結束碼 1；設定格式錯誤（pydantic 驗證失敗）也一樣，只列設定名稱。Alembic 只用通過檢查的設定物件的 `database_url`，不另外讀環境變數。
  `APP_ENV` 沒設時預設 development 並記 warning（MS-D37）；後端容器映像預設 `APP_ENV=production`。M1 第二批起沒設 `APP_ENV` 一律拒絕啟動；正式類環境另外檢查 `REDIS_URL`（MS-D36）與 `JWT_ALGORITHM`（只限 HS256／HS384／HS512，MS-D106），且不提供 `/docs`、`/redoc`、`/openapi.json`（MS-D122）；稽核紀錄記錄請求的對端位址（MS-D19，位址由 ASGI 伺服器決定，反向代理後面要設 `--forwarded-allow-ips`）。
- Docker Compose 把 PostgreSQL、Redis、backend、frontend 都綁在 127.0.0.1（MS-D36、MS-D39）；backend 與 frontend 要開到區網必須刻意設定 `COMPOSE_BIND_ADDRESS`。
- 主金鑰格式錯誤：正式環境拒絕；開發環境推導並記警告。
- CORS 來源改由 `CORS_ALLOWED_ORIGINS` 設定；不再允許 credentials（前端只用 Bearer token）。
- 後端依賴以雜湊鎖定（`requirements.lock`、`requirements-dev.lock`），安裝時 `--require-hashes`；前端以 `package-lock.json` 與 `npm ci` 安裝。
- CI：9 格原生安裝矩陣、Docker Compose 全套、前端 Node 20／22（含 build 產物載入登入頁檢查）、秘密掃描（阻擋）、依賴漏洞掃描（阻擋：pip-audit 掃正式與開發 lock，npm audit 掃正式依賴的 high／critical；已登記的公告列在允許清單 `backend/security/pip-audit-allowlist.txt`、`frontend/security/npm-audit-allowlist.txt`）。
- 每個未修缺陷都有可執行的重現測試或檢查指令。

## 5. 架構邊界（給後續 phase）

- 財務控制（預算評估、預留、結算、帳本）集中在 `backend/app/services/budget.py` 與 gateway 路由。M2 起，所有會花錢的路徑（gateway、助理、LAVA 連線測試）都必須經過同一個財務控制路徑，否則停用。
- 重試權責：目前在 `gateway_provider.py` 的 tenacity 裝飾器。M3 要集中成唯一一層，並停用或協調 SDK 內建重試。
- 租戶隔離（M1）：原本寫「加在資料模型與查詢範圍（`scope_filter.py`）上」；M1 S3／S4 改為在資料庫強制（第 6 節），`scope_filter.py` 只管租戶內的部門範圍。
- 用量歸屬（M1）：供應商只給彙總用量時，個人歸屬必須保持「未知」，不得用記錄者或帳號擁有人代替（MS-D30）。
  M1 S7（migration `e7a0c3d8b567`）：`resource_usage_events.attribution_status` 是 VERIFIED／REPORTED／UNKNOWN／LEGACY_UNVERIFIED（計劃書 §25.4）。手動匯入端點永遠不寫 VERIFIED（它證明不了是誰用的）；ADMIN／FINANCE 指定的使用者是 REPORTED（申報）。之後任何依人彙總用量的報表或分攤，只能把 VERIFIED 當實測；REPORTED 另列「申報」；LEGACY_UNVERIFIED、UNKNOWN 不進個人實測、分攤時視為 UNATTRIBUTED（`tests/unit/test_m1_attribution.py::test_no_report_attributes_resource_usage_events_to_a_person` 在新的讀取者出現時失敗，提醒一起審）。~~殘留：`ms_app` 對這張表有 UPDATE（P6.10 權限表），API 沒有改歸屬的路徑，但資料庫只擋不一致的組合，不擋「REPORTED 改成 VERIFIED」這類一致的竄改；歸屬欄位不可改寫要等 M2 的只增不改量測表（`usage_measurements`）。~~ [2026-12-23 更正（審核者 AA F1，MS-D150）：擋得住。migration `ea1d4b7c2f01` 收回 `ms_app`、`ms_worker` 對使用者、記錄者、歸屬狀態三欄的 UPDATE，trigger 讓擁有者與 superuser 以外的角色只能新增 UNKNOWN、REPORTED、不能改這三欄。剩下：新增時偽造記錄者要靠 session 身分，留在程式層。] 計數報告（§25.4 第 4 步）以 superuser 遷移時不分租戶（MS-D149），`ea1d4b7c2f01` 改成每一句都明寫租戶並逐租戶驗證、改正。
- 成本幣別（M2）：加總前必須依幣別分組或用有日期的匯率換算（MS-D32）。
- 受控登記（M1 S8，migration `e8b1d4f0a789`）：資源類型、計量維度、計價策略是平台表 `resource_registry_entries`，執行期角色沒有任何權限，只能經 `registry_active_entries()` 讀 ACTIVE 項目；只能 PROPOSED → ACTIVE（核准者 ≠ 提出者）→ DEPRECATED，項目不改不刪（資料庫 trigger，對擁有者與 superuser 的一般 SQL 成立）。［2026-12-23 更正（審核者 AA F3，MS-D151）：superuser 設 `session_replication_role = replica`、擁有者 `DISABLE TRIGGER` 能關掉 trigger；`eb2e5c8d3a12` 的 `resource_registry_verify()` 由 `python -m app.maintenance` 重算雜湊、檢查核准規則與初始項目，只能偵測、不能預防（MS-BE-027 把登記表擁有者與遷移者分開）。核准者與提出者比對、空白檢查改用 Unicode 規則（MS-D152）；資源池主體 `TENANT`／`USER:`／`DEPARTMENT:` 必須屬於本租戶（MS-D154）。］殘留：核准者身分現在是文字（O38），能用兩個名字繞過「不可自己核准」；在平台身分（MS-BE-027）之前登記只經 migration。租戶列對資源類型的新引用必須是 ACTIVE 項目；`api_keys.ai_account_id` 是租戶複合外鍵。
- M0 沒有引入新框架或新基礎設施；只加測試、鎖定檔、CI 與設定檢查。

## 6. 租戶邊界（M1 S3／S4，MS-PRD-001、MS-BE-010）

依 SAI-MS v1.2.0-rc.3 附錄 P P6.10、`docs/SAI.md` 第 20.2 節 SI-1、SI-3。實作與測試見 `docs/M1_Plan.md` 第 4b 節。

**邊界**：每個租戶的資料只在它自己的交易裡可見。PostgreSQL 在每張租戶表上強制（`FORCE ROW LEVEL SECURITY`，政策 `tenant_id = current_setting('app.tenant_id')::uuid`，讀寫同一條件），表的擁有者也受限；只有 superuser 與 BYPASSRLS 角色例外，執行期連線不得是這兩種（正式啟動檢查）。租戶表之間的外鍵都是 `(tenant_id, id)`，一列不能參照別的租戶的列，也不能用外鍵錯誤探測別人的 id。

**誰在邊界內**：

| 連線 | 角色 | 看得到什麼 |
| --- | --- | --- |
| API、CLI（`APP_DATABASE_URL`） | `ms_app` 的成員 | 交易租戶的列；`audit_logs` 只能寫；平台表、分區、維運函式都沒有權限 |
| worker（`WORKER_DATABASE_URL`） | `ms_worker` 的成員 | 每個工作在它自己的租戶交易裡跑；`worker_active_tenants()` 只回租戶 id |
| 維運 | `ms_maintenance` | 沒有任何表的權限；只能呼叫白名單 `SECURITY DEFINER` 函式，每次呼叫寫平台稽核 |
| 平台 | `ms_platform` | `tenants`、`platform_audit_logs`；租戶表沒有權限 |
| 遷移（`DATABASE_URL`） | 表的擁有者 | DDL；也受 FORCE RLS 限制，但擁有者可以改表，所以這個帳號等於整個資料庫（O16） |

**資料庫以外**：Redis 鍵一律 `t:{tenant_id}:` 開頭（靜態掃描＋CI 記錄每個被碰到的鍵）；匯出檔在 `{EXPORT_DIR}/tenants/{tenant_id}/`。

**失敗時的方向**：交易沒有租戶（沒設、空字串、不是 UUID）時任何租戶表的查詢都報錯，不會回傳全部；沒有租戶的工作寫不進去；正式類環境在執行期帳號可繞過 RLS、或存在第二個租戶時拒絕啟動。

**情境與控制**：

| 情境 | 控制 | 測試 |
| --- | --- | --- |
| 程式少寫一個過濾條件 | RLS 由資料庫加在每個查詢上，不靠程式 | 直接 SQL、JOIN、API 逐端點 |
| 以 id 讀寫、刪除別的租戶的列 | RLS 讓那一列不存在；WITH CHECK 擋寫入別的租戶 | 跨租戶寫入測試，B 的每列 md5 不變 |
| 參照別的租戶的列（外鍵） | 複合外鍵 | 23503 |
| 背景工作跑錯租戶 | 交易租戶＝工作租戶，否則死信 | worker 取樣 100% 有租戶 |
| 執行期帳號被設成 superuser、BYPASSRLS 或擁有者 | 正式啟動拒絕 | `test_m1_runtime_roles_live.py` |
| 執行期帳號或它能切換到的角色有 REPLICATION（`pg_basebackup` 複製所有租戶）、CREATEROLE、CREATEDB，或對角色有 ADMIN OPTION（MS-D145） | 正式啟動拒絕 | `test_m1_runtime_roles_live.py` |
| 執行期角色以啟動檢查函式探測任意租戶 id 是否存在（MS-D146） | `ms_runtime_tenant_start_facts()` 只回答交易自己的租戶（`app.tenant_id`），且只對 `ms_app`／`ms_worker` 的帳號；舊的 `ms_runtime_start_facts(uuid)` 不再授權給執行期角色。殘留：`app.tenant_id` 由應用程式設定，與 RLS 相同（MS-BE-031 前） | `test_m1_runtime_roles_live.py`、`test_m1_tenant_migration_live.py` |
| 經分區直接讀 | 分區沒有角色權限、也開 RLS | 權限測試 |
| 第二個租戶在認證前解析完成前出現 | SI-3 啟動檢查 | 同上 |

**殘留風險**（未處理，列給 Owner）：

- `app.tenant_id` 是交易內的設定：能在執行期連線上執行任意 SQL 的人（例如 SQL injection）可以自己 `set_config` 成別的租戶。RLS 擋的是程式漏寫過濾，不是任意 SQL；SQL injection 仍要靠參數化查詢。MS-BE-031 的 `auth_index` 函式也不會改變這點。
- 序列是全部租戶共用：id 的跳號可以讓一個租戶推估別的租戶的寫入量。
- 全域唯一鍵（`users.email`、`users.employee_no`、部門名稱、專案代碼等）在步驟 8 前仍是整個部署唯一：第二個租戶不能用同一個 email；建立時的唯一鍵錯誤也會透露「這個值在別的租戶存在」。SI-3 讓目前只有一個租戶。
- 遷移帳號在 API、worker 程序裡（O16）。
- 日誌還沒有每行帶 `tenant_id`（MS-BE-023，M1b）。
- 沒有檔案下載端點；之後的 EP-N3 必須用 `path_belongs_to_tenant`。

