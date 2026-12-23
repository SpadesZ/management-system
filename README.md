# AI Service Access & Costs

Manage who can use language-model APIs and track the resulting usage and costs.
Staff request access → assigned review → gateway limits → usage/cost records.

For internal use. The current deployment has not been checked. The local gateway uses a mock provider by default; this preview does not call a model service.

[Run locally](#run-locally) · [Staff workflow and design](docs/LLM_API_FinOps_V1.1_Strict_Plan.md) · [Backup and restore](docs/Runbook_Backup_Restore.md)

![Actual reviewer confirmation for a sample approval record](docs/assets/admin-approvals.png)

*Real local reviewer UI with its original labels. A sample record was created
through the API and approved through this dialog. No key, provider call,
company data or measured cost saving is shown.*

```text
Sample request: DEMO_ONLY / SAMPLE_RECORD
Before review: PENDING
Decision: Approve this demo record only.
After review: APPROVED
```

Assigned reviewers record the decision; admins can override the review step.
The gateway checks access and budget limits before a call, then records token
usage and cost entries. Finance and admin users can review the totals.

This example verifies a recorded review decision. Approval alone does not
issue a key or grant a model entitlement; account/key setup and gateway access
checks are separate. Budget limits and usage/cost records are implemented,
but this screenshot does not demonstrate provider billing or cost savings.

## Run locally

Use Docker Compose and Python 3.11+ on a machine with ports 5432, 6380, 18001, and 5173 available. The Compose file uses fixed container names, so run one copy at a time. All four ports are published on 127.0.0.1 only, so they are reachable from this machine but not from the network. To open the backend and frontend to your LAN on purpose, set `COMPOSE_BIND_ADDRESS` in `.env` (see `.env.example`), change the seed admin password first, and add the LAN origin to `CORS_ALLOWED_ORIGINS`. PostgreSQL and Redis always stay on 127.0.0.1.

```powershell
git clone https://github.com/SpadesZ/management-system.git
cd management-system
git checkout m0-root-cause
Copy-Item .env.example .env
python -c "import secrets,base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

On macOS or Linux the same steps are:

```bash
git clone https://github.com/SpadesZ/management-system.git
cd management-system
git checkout m0-root-cause
cp .env.example .env
python3 -c "import secrets,base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

Until the Owner accepts M0, the latest M0 code, with the S1 root-cause fixes, is on the `m0-root-cause` branch (branched from `m0-engineering-foundation`), so both blocks check out that branch before copying `.env.example` (the copies on `main` and `m0-engineering-foundation` are older).

Put the first generated value in `MASTER_ENCRYPTION_KEY` and the second in `JWT_SECRET_KEY` in `.env`. Keep `GATEWAY_MOCK_PROVIDER=true` for the local demo.

Since M1 slice S2 the backend refuses to start when `APP_ENV` is not set (MS-D37), and the Compose Redis requires a password (MS-D36). A `.env` copied from an older `.env.example` must add `REDIS_PASSWORD` and put the same password in `REDIS_URL` (`redis://:<password>@redis:6379/0`); copy the two lines from the current `.env.example`.

```powershell
docker compose up -d --build
python -m unittest discover -s backend/tests -p "test_smoke_live.py" -v
```

On macOS or Linux use `python3` in the second command.

Open [the app](http://localhost:5173) or [API docs](http://localhost:18001/docs) (development only: with `APP_ENV=production` or `staging` the API serves no `/docs`, `/redoc` or `/openapi.json`, MS-D122). The seed login is `admin@example.com` / `ChangeThisPassword!`; change it before using the app with real data. A development database is not a production database: in development anyone can sign in with that published password, so nothing written there is trusted in production. When the same database is later started with `APP_ENV=production`, the seed account is moved to the `DEFAULT_ADMIN_PASSWORD` from `.env` (if it still has the example password), and any other active account, of any role, that still has a public example password stops the start. Every other account whose password was set in development (or before this was recorded), however strong, gets no token in production (HTTP 403 `AUTH_PASSWORD_CHANGE_REQUIRED`); the start lists these accounts. To promote one, set its password in production: `python -m app.cli reset-password --email <email>` run with the production settings (`docker compose run --rm backend ...`), or an admin who signed in in production. In production every sign-in is also checked against the password policy: an account whose password is weak gets the same 403 until it is reset (see 帳號密碼與角色 below).

Upgrading to this version signs everyone out: every access token now carries the `APP_ENV` it was issued in and the account's credential version, and a token without them, from an earlier release, is refused (HTTP 401). Log in again after the upgrade. A token is also refused after the account's password, role or status changes, and a token issued in development is refused in production. In production `JWT_EXPIRE_MINUTES` must be from 1 to 1440.

The local preview covers login and a recorded approval decision. Current
smoke-check scope and setup limits are listed in the validation notes below.

## Technical details — 繁體中文

The original technical and operations notes follow in Traditional Chinese.

### 本機驗證範圍

2026-10-02 第三批：既有隔離容器掛載本 checkout，重跑 health、registration options、
registration/login、admin identity，4 項 smoke 通過；另以真 UI 將新 synthetic request
從 PENDING 改為 APPROVED。截圖只含 demo 資料。未重建完整 image、未實跑 quota/cost
端到端測試、未呼叫 provider，也未驗 production deployment 或備份復原。

Go-Live 文件保留原驗收紀錄，但勾選項目不代表本輪確認目前 production 已驗收。

### LLM API FinOps V1.1

此專案實作內部 LLM API 存取、帳號與成本管理。V1.1 是規劃與程式版本標籤，不代表正式部署或完整驗收。

### 文件入口
- 規劃書：[docs/LLM_API_FinOps_V1.1_Strict_Plan.md](docs/LLM_API_FinOps_V1.1_Strict_Plan.md)
- M1 計畫（工作計畫，不是規格；規格只看 `arch-contract-v2` 的 `docs/SAI_ACTIVE.yaml`）：[docs/M1_Plan.md](docs/M1_Plan.md)

### 技術棧
- Frontend：Vue 3 + Element Plus + ECharts
- Backend：FastAPI
- Database：PostgreSQL
- Cache：Redis
- Background Jobs：Celery/RQ 可替換；目前使用資料庫輪詢 worker
- Deployment：Docker Compose

### 建置來源說明
- Backend/Worker 的 Docker build 只使用 `backend/Dockerfile` 與 `backend/requirements.lock`（每個套件都有雜湊，以 `--require-hashes` 安裝）。
- `backend/requirements.txt` 是直接依賴清單；改了它之後要重新產生鎖定檔：
  - `pip-compile --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url --output-file requirements.lock requirements.txt`
  - `pip-compile --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url --output-file requirements-dev.lock requirements-dev.txt`
  - 請用支援矩陣中最低的 Python（3.11）產生。
- Frontend 的 Docker build 使用 `frontend/Dockerfile`，以 `package-lock.json` 和 `npm ci` 安裝。
- repo 根目錄原本有一份舊的 `Dockerfile` 與 `requirements.txt`（`backend/` 的早期複本：沒有雜湊鎖定，而且在根目錄建置會因沒有 `app/` 而失敗）。compose、CI 與文件都不使用，2026-12-11 已刪除，避免有人誤用。
- `backend/Dockerfile` 設定 `ENV APP_ENV=production`：沒給 `APP_ENV` 就啟動的容器會做正式環境檢查、拒絕範例值。compose 由 `.env` 傳入 `APP_ENV`（`.env.example` 是 `development`），會覆蓋這個預設。

### 快速啟動
1. 取得程式並切到 M0 分支（Owner 驗收前，M0 最新的程式與 S1 根因修正在 `m0-root-cause`，從 `m0-engineering-foundation` 分出；`main` 與 `m0-engineering-foundation` 上的 `.env.example` 比較舊）
   - `git clone https://github.com/SpadesZ/management-system.git`
   - `cd management-system`
   - `git checkout m0-root-cause`
2. 複製環境變數（Windows：`copy .env.example .env`；macOS／Linux：`cp .env.example .env`）
3. 產生兩個值填進 `.env`
   - 主金鑰（32-byte URL-safe base64）填入 `MASTER_ENCRYPTION_KEY`：`python -c "import secrets,base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"`
   - JWT 密鑰填入 `JWT_SECRET_KEY`：`python -c "import secrets; print(secrets.token_urlsafe(48))"`
4. 啟動
   - `docker compose up -d --build`
4. 開啟
   - Backend: `http://localhost:18001/docs`（只有開發類環境；正式類環境不提供 `/docs`、`/redoc`、`/openapi.json`，MS-D122）
   - Frontend: `http://localhost:5173`

### 最小驗收測試（Smoke）
1. 先確認服務已啟動
   - `docker compose up -d --build`
2. 執行最小 Smoke 測試
   - `python -m unittest discover -s backend/tests -p "test_smoke_live.py" -v`

此測試會驗證 `healthz`、註冊選項、註冊與登入流程。

### 正式環境設定檢查
`APP_ENV` 不是 `development`、`dev`、`local`、`test` 時，後端啟動會檢查設定，有任何一項不安全就拒絕啟動，並列出要修的設定名稱（不印出設定值）。範例值的比對不分大小寫、忽略前後空白：
- `DEBUG` 必須是 `false`
- `JWT_SECRET_KEY` 不能是範例值，也不能包含範例值或它的變體（仿字、全形字、改一兩個字、範例的字依序出現但中間夾其他字，例如 `replace-with-a-very-strong-secret-2026!`）；至少 32 字元、至少 8 種不同字元，不能有超過一半是同一個字元，不能是一小段重複組成（例如 `abcdefgh` 重複 4 次），不能大半是依序字元（`abcdef`、`123456`）、常見字（`secret` 重複）或鍵盤上相鄰的鍵（`qwerty`、`1qaz2wsx`）。建議 `python -c "import secrets; print(secrets.token_urlsafe(48))"`
- `MASTER_ENCRYPTION_KEY` 不能是範例值；必須能直接建立 `cryptography` 的 `Fernet(key)`（32-byte URL-safe base64），不能是全零或幾乎全同的位元組，解碼後的 32 個位元組不能有 28 個以上是可列印的文字（例如把 `0123456789abcdef` 重複兩次再 base64），也不能是依序遞增或遞減的位元組（`bytes(range(32))`）
- `DEFAULT_ADMIN_PASSWORD` 是管理員密碼，**至少 16 字元**（Owner 2026-12-18 決定，見下面「管理員密碼 16 字元」）；不能是範例值，也不能包含範例值或它的變體（例如 `ChangeThisPassword!1`、`ChangeThisPassw0rd!`、`Ch@ngeTh1sP@ssw0rd!`、全形字版本、改一兩個字、中間夾其他字 `Change-This-New-Passw0rd`）；只有前 72 個位元組會用來登入（bcrypt），所以檢查的是前 72 個位元組；不能是一小段重複（`Password!Password!`、`Aa1!Aa1!Aa1!`、字母是重複的 `Admin@Admin@123`）；至少 12 字元，小寫、大寫、數字、符號 4 類中至少 3 類，不能有超過一半是同一個字元，不能只是常見字加數字或符號（見下），字母不能只是鍵盤列或字母順序（`Qwer-9!2-7#5`），也不能大半是鍵盤上相鄰的鍵或依序字元（`1qaz@WSX3edc`、`1q2w3e4r!Q@W`、`Aa123456!@#$`、`Aa123456789!`）；以上都通過後，還要通過 zxcvbn 強度估計：估計猜中次數至少 10^12（管理員 email、名稱、產品名 `llm_finops`、`TokenButler` 與範例值算成攻擊者已知的字），所以 `Batman-2026!`、`Summer2026!!` 也拒絕（2026-12-16 根因修正，MS-D47）。第 7 輪後（第二輪根因修正）再加三條，都在原有規則之後、不取代任何一條：① 已知字：帳號 email 的每一段（本地部分在 `.` `_` `-` `+` 切開、網域的每一段）、帳號名稱的每個字、`DEFAULT_ADMIN_EMAIL` 與 `DEFAULT_ADMIN_NAME` 的每一段、角色名稱、產品與管理用字（`llm`、`finops`、`token`、`butler`、`system`、`admin`、`root`、`ops` 等）與範例值；密碼拿掉這些字後，剩下的部分本身也要估計至少 10^12（例：預設管理員名稱加年份、帳號名字加年份都拒絕）；② 各語言的「密碼」這個字（`contraseña`、`passwort`、`пароль`、`密碼`、`パスワード` 等）與鍵盤轉寫（注音 `ji32k7au4a83`、俄文鍵盤 `gfhjkm`、韓文鍵盤 `qlalfqjsgh`）；③ 離線外洩密碼清單（SecLists，MIT，約 93 萬筆，`backend/app/core/data/COMMON_PASSWORDS_LICENSE.txt` 記來源、授權與 SHA-256；檔案缺少或被改時一律拒絕）：在清單上，或清單上的值前後加最多 6 個數字或符號，就拒絕。強度估計只看前 72 個字元，最壞情況一次檢查在 0.5 秒內（第 7 輪 N7-2）
- 資料庫密碼：`DATABASE_URL` 內的密碼，以及有設定時的 `POSTGRES_PASSWORD`，都必須至少 12 字元，不能包含範例值 `llm_finops` 或它的變體，不能只是常見字加數字或符號（或再多加最多 3 個字母），不能是鍵盤順序，不能大半是同一個字元或一小段重複（`111111111111`、`postgrespostgres`），也要通過 zxcvbn 強度估計（至少 10^12 次，資料庫使用者、資料庫名稱、主機算已知字）。檢查前會先做 PostgreSQL 登入時做的 SASLprep 正規化（去掉軟連字號等看不見的字元、全形轉半形），因為伺服器比對的是正規化後的密碼
- `DATABASE_URL` 只接受 `postgresql+psycopg2://`（或 `postgresql://`）且要包含密碼、埠必須是 1～65535 的數字；查詢參數不能帶連線憑證（`password`、`passfile`、`service`、`servicefile`，鍵名前後加空白或控制字元也算），查詢參數名稱只能是小寫英文字母與底線。檢查時用 psycopg2 與 libpq 實際組出並解析的連線字串，確認 libpq 會送出的密碼就是被檢查的那個
- 常見字清單（`backend/app/core/config.py` 的 `COMMON_PASSWORD_BASE_WORDS`）：`password`、`admin`、`changeme`、`welcome`、`qwerty`、`letmein`、`llm_finops`、`postgres`、`root`、`secret`，修正循環 4 加上外洩密碼清單最常見的 `supersecret`、`iloveyou`、`monkey`、`dragon`、`sunshine`、`princess`、`football`、`baseball`、`master`、`shadow`、`superman`、`trustno`。比對方式：密碼轉小寫、去掉所有數字與符號後（仿字與全形字先換回字母），**整個**等於清單中的字就拒絕（`Password2024!`、`Welcome#2026`、`P@ssw0rd2024!` 拒絕）；修正循環 5 起，清單中 5 個字母以上的字再多最多 3 個字母、或改一個字母也拒絕（`Welcome@2026x`、`P@ssw0rd123x`），多 4 個字母以上就不算（例如清單字放在一個長得多的通行句裡）。清單刻意很短，只擋最常見的選擇；不在清單上的常見字（例如 `Batman-2026!`、`Summer2026!!`）由 zxcvbn 強度估計擋下（2026-12-16 起，MS-D47 已修）。zxcvbn（`zxcvbn==4.5.0`，MIT、純 Python、離線）內含常見密碼、英文字、姓名、日期、鍵盤樣式的估計，不連網
- `CORS_ALLOWED_ORIGINS` 每個來源都必須是 `https://host[:port]`，主機名稱的每一段都要是合法標籤（英數字與連字號、1～63 字元、不以連字號開頭或結尾，所以 `https://.`、`https://..`、`https://a..b` 都拒絕）；不接受 `*`、`null`、萬用字元、路徑或 `http://`（留空 = 不開放跨來源）
- `JWT_EXPIRE_MINUTES` 必須是 1～1440（24 小時）：token 在到期前只有改密碼、改角色、停用帳號才會失效
- `REDIS_URL`（M1 第二批，MS-D36）必須是 `redis://` 或 `rediss://`、有主機、帶 Redis 密碼（Redis AUTH），密碼套用上面資料庫密碼的規則；不能用查詢參數帶 `password`、`username`（redis-py 會用它覆蓋網址裡被檢查的密碼）；`rediss://` 的 `ssl_cert_reqs` 只能是 `required`。密碼含 `@ / : % #` 時要百分比編碼。Redis 伺服器本身也要設 `requirepass`（compose 由 `REDIS_PASSWORD` 設定）
- `JWT_ALGORITHM`（M1 第二批，MS-D106）只能是 `HS256`、`HS384`、`HS512`，大小寫與空白都要完全相同（密鑰是共用的，只有 HMAC 適用）
- 不認得的 `APP_ENV` 也會被拒絕
- 正式類環境另外不提供 API 文件：`/docs`、`/redoc`、`/openapi.json` 都回 404（M1 第二批，MS-D122）

第 8 輪後（第三輪根因修正，2026-12-17）再加兩條，同樣在原有規則之後：④ 其他寫法：以上的字詞規則也套用在去掉重音的寫法（`Coração`→`Coracao`、`Straße`→`Strasse`）、把其他文字的仿字（西里爾、希臘、亞美尼亞字母裡長得像拉丁字母的字）換成拉丁字母的寫法上；已知字、外洩清單與下一條的組合估計也比對反過來寫的字（`nimdA-metsyS-2026`）；⑤ 組合估計：密碼拆成字母段、數字段、符號段，字母段用 zxcvbn 字典的排名（已知字算第 1 名、反寫的字排名乘 2），年份、兩位數、分隔符各有固定的猜測數，全部相乘再乘 10（樣式選擇），也必須至少 10^12，否則拒絕（規則名 `common_words`，例：兩個常見字加分隔符加年份）。任何一條規則本身出錯時，密碼一律拒絕（`check_failed`，只記錯誤類型，不記密碼），不會回 500 或印 traceback。

第 9 輪後（第四輪根因修正，2026-12-18，說明見 `docs/M0_S1_Root_Cause.md` 第 8 節）：⑥ 唯一的正規化：每份清單（外洩清單、常見字、已知字）查詢前都用同一個函式 `app/core/password_forms.py` 的 `lookup_keys`：轉小寫、去掉看起來是打字加的內部分隔符（`Wo-ai-ni-5201314`、`Correct.Horse.Battery.Staple` 都在清單上），也比對反寫；⑦ 其他讀法：注音鍵位（`Ej03xu3m06` 讀成「管理員」的拼音 `guanliyuan`）、拼音聲調數字、俄文與希臘文羅馬化、Unicode UTS #39 中長得像單一拉丁字母或數字的 1,367 個字（仿字）、進階 l33t，每種讀法都跑字詞規則、外洩清單與組合估計（讀法本身算進估計的價格）；⑧ 中文字典：中文、拼音、注音鍵位的角色字（管理員、系統管理員等）與常見中文密碼字、台灣常見姓氏、外洩清單詞庫；整段都是拼音音節的字母段按音節估計；數字段讀成愛情數字（`520`、`1314`）、日期（含民國年）、重複、順序與台灣手機號；⑨ 控制字元（NUL 等）與單獨的代理字元：請求的密碼欄位回 422（不是 500），回應與 log 都不含送出的值。資料檔（外洩清單詞庫、仿字對照表）以 SHA-256 釘住，缺少或被改時一律拒絕；來源與授權見 `backend/app/core/data/THIRD_PARTY_DATA.md`。

管理員密碼 16 字元（第五輪，Owner 2026-12-18 決定，說明見 `docs/M0_S1_Root_Cause.md` 第 9 節）：⑩ ADMIN 角色的密碼至少 16 個字元，拒絕原因 `admin_min_length`。這一條加在上面所有規則之後，不取代任何一條（16 字元以上但是常見字、外洩清單、組合估計不夠的，照樣拒絕）。字元的算法（第六輪改寫，`backend/app/core/password_characters.py`，說明見 `docs/M0_S1_Root_Cause.md` 第 10 節）：一個「字元」是畫面上顯示成一個的字，用保守的方式數，任何一種算法都只會數得比較少，不會比較多。只算 bcrypt 實際使用的前 72 個位元組；空白（包括一般空格、全形空格、行與段落分隔符）、看不見的字（Unicode 的 Default_Ignorable 字元，例如零寬字元、Hangul filler U+3164、變體選擇符；Braille 空白 U+2800；SASLprep 對應為空的字元）一個都不算；其餘以字形群（Unicode UAX #29 的 extended grapheme cluster）計算，而且更保守：組合記號與間距記號（Mn、Mc、Me）不自成一個字，一面國旗（兩個區域指示字元）、加膚色的 emoji、用零寬連接符組成的 emoji（例如一家人）、keycap、用字母拼成的一個韓文音節、印度文字的連字（virama 之後的字母）都算 1 個；原文、NFC、NFKC 三種寫法各算一次取最少，且不超過原文本身算得到的碼位數。所以一個碼位不會被算成兩三個（第五輪的音樂符號 U+1D164 被算成 3），看不見的字、空白、組合記號、NFKC 會展開的相容字元（一個連字變三個字母）都不能湊到 16；中文字、全形字、一個 emoji 各算 1 個，帶重音的字母不論先組合或分開寫都算 1 個（代價：泰文、印地文等以記號寫母音的文字，同樣的字要打得更長）。另外，所有角色的密碼都不能含未指派的碼位（Cn，含 noncharacter）、私用區字元（Co）或 Unicode 14.0 之後才指派的字元（請求回 422、CLI 結束碼 1），讓 Python 3.11／3.12／3.13（Unicode 14.0／15.0／15.1）對同一個密碼的判斷完全相同；既有帳號的密碼若含這類字元，登入回 422，要用 CLI 或由管理員重設。套用的地方：
- 正式類環境啟動時的 `DEFAULT_ADMIN_PASSWORD`（拒絕啟動、結束碼 1、不印 traceback、不印值）；
- `POST /users` 建立 ADMIN、`PATCH /users/{id}` 改 ADMIN 的密碼、`python -m app.cli reset-password` 重設 ADMIN（CLI 在所有環境都檢查）：少於 16 字元回 422 `PASSWORD_POLICY_VIOLATION`／CLI 結束碼 1；
- `PATCH /users/{id}` 把角色改成 ADMIN（正式類環境）：同一個請求要一起設新密碼（以 ADMIN 規則檢查），或帳號目前的密碼曾以明文確認符合規則（建立、改密碼、註冊、CLI 或登入時），否則拒絕改角色、什麼都不改，回 422、原因 `admin_rule_not_verified`。選擇「拒絕」而不是「先改角色再要求重設」：帳號一刻都不會以可能太短的密碼持有 ADMIN。
- 正式類環境登入：既有 ADMIN 的密碼少於 16 字元時不發 token，回 403 `AUTH_PASSWORD_CHANGE_REQUIRED`，稽核原因 `admin_min_length`；
- 正式類環境的每一個已登入請求：伺服器只存 bcrypt hash，看不出長度，所以在有明文、且確認符合規則時，寫入 `users.admin_rule_attestation`（migration `b5e7d2c4a961`）：以 `JWT_SECRET_KEY` 衍生的金鑰對目前 hash 做的 HMAC-SHA256。值只對寫入時的那個 hash 有效：密碼經其他路徑（包括 SQL）改過、或換了 `JWT_SECRET_KEY`，就不再有效。沒有有效值的 ADMIN，每個請求都回 401（包括規則之前簽的 token）；用 16 字元以上的密碼登入一次就會重新寫入。啟動時列出沒有有效值的 ADMIN 帳號（最多 20 個）。
- 升級後：既有的 ADMIN 都要重新登入一次（16 字元以上：登入成功並記錄；不到 16：403，用 CLI 或由其他管理員設新密碼）。換 `JWT_SECRET_KEY` 後也一樣。第六輪把證明的版本改為 2（第五輪的證明可能屬於被多算的 12～15 字元密碼），所以從第五輪升級也要每個 ADMIN 重新登入一次；種子管理員在正式啟動時重新記錄。其他角色沒有這一條，仍是至少 12 字元加上面的規則。
- 同時送出的請求（第六輪）：`PATCH /users/{id}` 與 CLI 重設密碼都先鎖住該帳號的資料列，所以同一帳號的「改角色為 ADMIN」與「改成 12 字元密碼」一前一後執行，後者看到前者的結果而被拒；登入寫入證明時只在資料列仍是驗證過的那個 hash 時寫入，token 綁定與驗證過的 hash 一起讀到的 credential_version，所以與重設密碼重疊的舊密碼登入拿不到重設之後仍有效的 token。

密碼政策保證什麼、不保證什麼：上面每一條規則都會執行，並有測試；強度估計是估計，不是證明，所以這裡只寫有量測的範圍（固定亂數種子，見 `docs/M0_S1_Root_Cause.md` 第 8、9 節）。
- 管理員密碼（第五輪）：可以量測、保證的只有「ADMIN 憑證生效的每個地方都拒絕少於 16 字元」（每條路徑都有測試）。長度不保證強度：審核者 Q、R 的題庫與 MS-D101 的姓名題庫中，第四輪仍被接受的 274 個弱值，以 ADMIN 角色檢查時剩 241 個被接受，都是 16～27 字元（少於 16 字元的 33 個現在拒絕）；見 MS-D100～D102。
- 外洩清單：清單上的值本身、前後加最多 6 個數字或符號、內部加分隔符、去重音、仿字、l33t、反寫的寫法，都有產生變體的測試（審核者 R 的 1,000 個加分隔符抽樣：第四輪前 103 個被接受，現在 0 個）。清單外的值不在此保證內。
- 中文與拼音：審核者 R 的拼音 600 個（角色字、常見中文密碼字＋分隔符＋年份或數字）0 個被接受（第四輪前 115）；審核者 Q 的題庫 4,322 個中 185 個被接受（第四輪前 822）：注音 0/233、拼音 1/179、台灣姓名＋年份 0/300、民國日期＋字 0/299、日期＋名字 0/500。
- 英文常見字：兩個前 100 名常見字加分隔符加年份 0% 被接受；前 1,000 名約 0.3～0.9%；前 3,000 名約兩成（估計已接近 10^12，MS-D82）。
- 已知不擋的（估計在 10^12 上下）：產品名＋型號（MS-D100）、較少見的台灣姓氏或名字加日期（MS-D101）、兩個非英文字加年份、台灣手機號加字、其他鍵盤配置的路徑（MS-D102）。ADMIN 的 16 字元規則只擋掉其中少於 16 字元的部分，16 字元以上的仍被接受（上面的數字）。除中文詞與姓氏外，其他語言的字沒有字典，按字母數估計。
- 要確定夠強，請用密碼管理器產生 16 字元以上的隨機值（管理員至少 16 字元；隨機 16 字元的值 1,000 個 0 個被拒）。其他角色：隨機 12 字元的值約有 3% 會被拒絕（多半是估計低於 10^12），14 字元約 0.3%、16 字元幾乎不會；被拒絕時換一個即可（第四輪讀法對隨機值的影響：4,000 個隨機值多 1 個被拒、1,000 個英數值多 1 個被拒，MS-D104）。

API（`uvicorn app.main:app`）、worker（`python -m app.worker`）、遷移工作（`python -m app.migrate`）、分區維護工作（`python -m app.maintenance`）與 `alembic upgrade` 都會做這個檢查（`DATABASE_URL` 的檢查只在遷移工作、Alembic、CLI；執行期程序反過來不能有 `DATABASE_URL`，見下方「租戶與資料庫角色」）；被拒絕時只印出說明（沒有 Python traceback），結束碼 1。設定值格式錯誤（例如 `DEBUG=' true'`）也一樣：只列出設定名稱與錯誤類型、不印出值、結束碼 1。Alembic 連線用的就是通過檢查的那個設定物件的 `database_url`（`DATABASE_URL` 不分大小寫、也可來自 `.env`），不會另外讀環境變數。開發環境用 `.env.example` 的範例值仍可啟動，只會記警告。

帳號密碼與角色（2026-12-16 根因修正，說明見 `docs/M0_S1_Root_Cause.md`）：
- 同一套密碼政策（上面 `DEFAULT_ADMIN_PASSWORD` 的全部規則加 zxcvbn 估計；帳號自己的 email 與名稱也算已知字）用在每個密碼生效或被使用的地方。正式類環境：`POST /users`、`PATCH /users/{id}`、`POST /auth/register` 的弱密碼回 422 `PASSWORD_POLICY_VIOLATION`；**登入**時密碼正確但不合格，不發 token，回 403 `AUTH_PASSWORD_CHANGE_REQUIRED`，並寫一筆稽核 `AUTH_LOGIN_PASSWORD_CHANGE_REQUIRED`。所有角色都一樣，停用後再啟用的帳號也一樣。開發類環境不檢查帳號密碼（本機與 CI 的測試資料照舊可用）。
- 正式類環境啟動時，每個啟用中的帳號（所有角色）都會試專案公開的範例密碼（`ChangeThisPassword!`、`llm_finops`、`Passw0rd!`）。種子管理員 `DEFAULT_ADMIN_EMAIL` 若是範例密碼，改成設定的 `DEFAULT_ADMIN_PASSWORD`（寫稽核、不印密碼）；其他帳號讓 API 與 worker 拒絕啟動、列出 email 與角色、結束碼 1（MS-D52、MS-D59）。帳號很多時這一步會讓啟動變慢（每個帳號 3 次 bcrypt）。
- 重設密碼（被登入檢查擋下或讓啟動失敗的帳號）：`python -m app.cli reset-password --email <email>`，新密碼從標準輸入讀（終端機上不回顯；也可以 `printf '%s\n' "$NEW_PASSWORD" | python -m app.cli reset-password --email <email>`），套用同一密碼政策（所有環境），寫稽核 `USER_PASSWORD_RESET`。容器：`docker compose run --rm backend python -m app.cli reset-password --email <email>`。結束碼：0 成功，1 被拒（設定不安全、密碼不合格、找不到帳號）。
- 用量歸屬計數報告（M1 S7，MS-D30，計劃書 §25.4 第 4 步）：`python -m app.cli attribution-report`（需要 `DATABASE_URL`，報告在執行期帳號讀不到的平台表）。印出 migration `e7a0c3d8b567` 分類歷史資源用量事件時存下的報告（每個租戶 VERIFIED、REPORTED、UNKNOWN、LEGACY_UNVERIFIED 的筆數、tokens、各幣別精確金額）、SHA-256 是否仍相符，以及部署租戶現在的重算（SQL 明寫部署租戶，superuser 執行也只算這個租戶；審核 AA，MS-D149）；`verified` 是 migration `ea1d4b7c2f01` 逐租戶重新驗證後的報告（每個租戶：舊報告符合本租戶或算了全部租戶、改正的列），見 `docs/Runbook_Backup_Restore.md` 第 7 節。只讀。結束碼：0 成功，1 沒有報告或雜湊不符。容器：`docker compose run --rm migrate python -m app.cli attribution-report`。
- 角色只能是 `ADMIN`、`AUDITOR`、`EMPLOYEE`、`FINANCE`、`MANAGER`、`SECURITY`。API 收到 ` admin ` 會存成 `ADMIN`，其他值回 422；migration `5b7e2c9d4a13` 把既有的寫法正規化（寫稽核）並加 CHECK constraint；有未登記的角色值時 migration 失敗、列出 user id、不改資料，要先把那些帳號設成已登記的角色（MS-D58）。正規化只去前後的 ASCII 空白、只把 ASCII 字母轉大寫：`admın`（無點 i）、`ſecurity` 這類 Unicode 仿字不算已登記的角色，線上、離線（`alembic upgrade --sql`）與 stamp 過的舊資料庫結果都一樣（stamp 過的資料庫由啟動時補上 CHECK constraint）；被拒絕時 API 只印說明、結束碼 1。
- 角色的權限只能是 `app/core/rbac.py` 定義的那一組：`role_permissions` 多出的列不給任何權限，正式類啟動時若這張表與定義不同（例如 EMPLOYEE 多了 `role.admin`），列出差異、寫稽核 `STARTUP_REFUSED_ROLE_PERMISSION_DRIFT`、結束碼 1，要先刪掉多出的列。
- 存取 token 綁定簽發時的 `APP_ENV` 與帳號的憑證版本（`users.credential_version`，資料庫 trigger 在密碼、角色或狀態改變時加 1，包括直接寫 SQL；trigger 不見時，例如 stamp 過的資料庫，啟動時補回並寫稽核 `USER_CREDENTIAL_VERSION_TRIGGER_ADDED`；第四輪起啟動時比對 trigger 的狀態而不只是名稱：被停用、function 被換掉、同名 trigger 執行別的 function，都重建、所有帳號的憑證版本加 1（之前的 token 失效）並寫稽核 `USER_CREDENTIAL_VERSION_TRIGGER_REPAIRED`；users 上有其他 trigger 或 `session_replication_role` 不是 `origin` 時，正式類環境拒絕啟動、結束碼 1）：開發模式簽的 token 在正式模式無效；改密碼、重設密碼、改角色、停用後，之前的 token 立即失效。升級到這個版本後之前簽的 token 全部失效，所有人要重新登入。
- 憑證來源（第三輪根因修正，migration `8c3f5a1e9d27`）：每個帳號記錄密碼最後是在哪個 `APP_ENV` 設定的（`users.credential_env`）與當時執行的密碼政策版本（`credential_policy_version`，非正式類環境為空）。新增帳號、改密碼都會記錄；非正式類環境改角色也會記錄（那裡任何人都能用範例密碼當管理員）。正式類環境登入時，密碼不是在正式類環境設定的帳號（開發環境建立或改過、或升級前就有的帳號）即使密碼很強也不發 token，回 403 `AUTH_PASSWORD_CHANGE_REQUIRED`，稽核原因 `credential_not_set_in_production`；啟動時列出這些帳號（最多 20 個）。第四輪起每個已登入的請求也套用同一條規則（不只登入時）：帳號的憑證不是在正式類環境設定的，之前發的 token 也回 401（Q9-1）。升級方式：在正式環境用 `python -m app.cli reset-password --email <email>`（輸出會寫 `set in APP_ENV=production`），或由在正式環境登入的管理員改密碼。用開發環境設定跑 CLI 不算。
- 種子管理員在正式類啟動時（第四輪起，所有可能拒絕啟動的檢查都在寫入任何帳號之前；被拒的啟動不寫任何帳號，只 commit 拒絕的稽核）：仍是範例密碼 → 改成 `DEFAULT_ADMIN_PASSWORD`（同前）；密碼就是 `DEFAULT_ADMIN_PASSWORD` 但來源未記錄 → 記為正式環境設定（稽核 `SEED_ADMIN_CREDENTIALS_SET_IN_PRODUCTION`）；密碼是別的值且不是在正式環境設定的 → 不套用 `DEFAULT_ADMIN_PASSWORD`、寫稽核 `SEED_ADMIN_PASSWORD_NOT_APPLIED`、log 說明要用 CLI 重設；密碼是在正式類環境設定、但不是目前的 `DEFAULT_ADMIN_PASSWORD`（管理員或 CLI 改過，或是先前一次啟動的設定值）→ log 說明 `DEFAULT_ADMIN_PASSWORD` 對這個帳號無效（O8-3）。
- 403 只在密碼正確時出現，所以它會讓知道密碼的人確認密碼正確；這是刻意接受的（不發 token、每次都寫稽核，見 MS-D90）。
- 沒有 `alembic_version` 表的資料庫（舊 schema）：依各 revision 加的表與欄位判斷它是哪一版，stamp 在那一版再升到 head；判斷不一致時拒絕啟動、說明缺什麼、結束碼 1（MS-D88）。空的 `alembic_version` 視同沒有。`alembic_version` 有記錄時，升級前先比對它與 schema：多於一列、不認得的 revision、缺少該 revision 加的表或欄位、或已有更新 revision 才加的表或欄位，都拒絕啟動、只印說明、結束碼 1，不改 `alembic_version`（MS-D97）。不要手動改 `alembic_version`：記錄了 schema 沒有的 revision 會跳過 migration。
- 改 `DEFAULT_ADMIN_EMAIL` 後，種子會用下一個沒人用的員工編號（`ADMIN0002`…）建立新管理員（MS-D61）。種子管理員只會是 ADMIN 帳號：email 只差大小寫的其他角色帳號不會被當成種子管理員，也不會被改密碼。

`APP_ENV` 的預設與 `test`：
- 沒有設定 `APP_ENV`（環境變數、`.env` 都沒有）時，API、worker、Alembic 與 CLI 都拒絕啟動，訊息「APP_ENV is not set」、結束碼 1（M1 第二批，MS-D37；之前是預設 `development`、不做任何正式環境檢查）。本機開發與 CI 要明確設 `APP_ENV=development`（`.env.example` 與 `scripts/ci/native_install_check.sh` 都有設）。
- 同一個設定以只差大小寫的名稱設定兩次且值不同（例如 `APP_ENV=production` 與 `app_env=development`）時，一律拒絕啟動、結束碼 1，只列設定名稱（MS-D95）；環境變數與 `.env` 各自檢查，兩者之間環境變數優先。
- 部署時一定要明確設 `APP_ENV=production`（或 `staging`）。後端容器映像已預設 `APP_ENV=production`，所以容器沒給 `APP_ENV` 時會做檢查。
- `test` 只有在明確設定時才會出現，與 `development`、`dev`、`local` 一樣不做檢查，只能用在開發機或 CI，不能用在任何部署。

稽核紀錄的來源位址：`audit_logs.ip_address`（M1 第二批，MS-D19）是 ASGI 伺服器回報的對端位址；CLI、worker 等請求以外的寫入是空的。uvicorn 預設只在對端是 127.0.0.1 時採用 `X-Forwarded-For`；放在其他主機的反向代理後面時，用 `--forwarded-allow-ips` 指定代理的位址，否則記到的是代理的位址。

### 租戶與資料庫角色（M1 S3／S4）
- 每張資料表（`tenants`、平台稽核、遷移紀錄除外）都有 `tenant_id`，PostgreSQL 以 `FORCE ROW LEVEL SECURITY` 強制：一個交易只看得到、只能寫 `app.tenant_id` 那個租戶的列，沒有設租戶的交易查任何資料表都會報錯。規格：SAI-MS v1.2.0-rc.3 附錄 P P6.10（MS-BE-010）；計畫與測試：`docs/M1_Plan.md` 第 4b 節；邊界：`docs/Threat_Model_and_Boundaries.md` 第 6 節。
- 現有的單一公司資料在升級時全部歸到預設租戶（固定 UUID，`DEFAULT_TENANT_NAME` 是名稱），升級前後會比對列數與帳本總額，不一致就拒絕升級。步驟見 `docs/Runbook_Backup_Restore.md` 第 6 節。
- 在 MS-BE-031（以網址找租戶）完成前只能有一個租戶：API 與 CLI 一律用 `DEPLOYMENT_TENANT_ID`（預設就是預設租戶）。資料庫本身拒絕第二個租戶（任何角色 INSERT 第二列 `tenants` 都失敗，索引 `tenants_si3_single_tenant`，MS-D134）；遷移工作發現第二個租戶會拒絕，正式類環境的 API、worker 發現這個索引不在或部署租戶不存在會拒絕啟動。
- 遷移工作與執行期程序分開（M1 補修，MS-D131；規格 P6.10「`ms_migrator` 只在遷移工作中使用」）：
  - `python -m app.migrate`（遷移工作）：唯一拿 `DATABASE_URL`（表的擁有者）的程序；做 migration、單一租戶檢查、`usage_events` 分區維護、seed，同時只跑一個（advisory lock）。每次發版、API 與 worker 啟動前跑一次。Docker Compose 的一次性服務 `migrate` 就是它，`backend`、`worker` 等它成功結束才啟動。
  - API（`uvicorn app.main:app`）、worker（`python -m app.worker`）、分區維護工作（`python -m app.maintenance`）是執行期程序：**不跑 migration**，啟動時以自己的執行期帳號檢查 schema 在本版的 revision（不是就拒絕，任何環境都一樣，訊息會叫你先跑遷移工作）。正式類環境給了 `DATABASE_URL` 或 `POSTGRES_PASSWORD` 會在連線前拒絕啟動（只列設定名稱、不印值、結束碼 1）。
  - 執行期帳號：API 用 `APP_DATABASE_URL`（`ms_app` 的成員），worker 用 `WORKER_DATABASE_URL`（`ms_worker`），分區維護用 `MAINTENANCE_DATABASE_URL`（`ms_maintenance`）。正式類環境要設，而且不能是 superuser、BYPASSRLS、表的擁有者或擁有者的成員，也不能**另外**是其他角色的成員（例如同時在 `ms_app` 與 `ms_platform`，MS-D135）；帳號本身、`ms_app`／`ms_worker`／`ms_maintenance` 與它能切換到的角色都不能有 SUPERUSER、BYPASSRLS、REPLICATION、CREATEROLE、CREATEDB，帳號也不能對任何角色有 ADMIN OPTION（MS-D145），否則拒絕啟動。開發環境沒設時沿用 `DATABASE_URL` 再 `SET ROLE`（RLS 照樣生效），啟動記 warning。
  - 分區：API 與 worker 以前每次啟動會建好往後 3 個月的分區；現在由遷移工作與 `python -m app.maintenance` 做。後者要排程（至少每月一次，例如每天由 cron 或 systemd timer 跑），否則 3 個月後新的用量寫不進去。保留期是 12 個月，資料庫拒絕低於 12 個月（附錄 P P7.2，MS-D136）。
  - 分區維護工作完成後執行登記檢查 `resource_registry_verify()`（審核 AA，MS-D151）：重算每個登記項目的雜湊、核准規則、6 個初始資源類型；有發現時 stderr 印 `registry check failed` 與 JSON、結束碼 1（分區仍已維護），見 runbook 第 7 節第 6 步。
  - 正式類環境的 API、worker 啟動時仍以自己的帳號重做 seed 的拒絕檢查（只寫拒絕稽核）：角色 CHECK constraint、`credential_version` trigger、角色權限、公開範例密碼的帳號；遷移工作被拒、或在這個環境沒跑過時，API 也不會啟動。
- Redis 鍵一律 `t:{tenant_id}:` 開頭；匯出檔寫在 `EXPORT_DIR/tenants/{tenant_id}/`。
- 受控登記（M1 S8，計劃書 §25.3）：資源類型、計量維度、計價策略在平台表 `resource_registry_entries`，執行期帳號讀不到也寫不了；租戶只能經 `registry_active_entries()` 看 ACTIVE 項目。項目只能以 PROPOSED 新增，由另一個人核准成 ACTIVE，之後只能 DEPRECATED，內容不改、不刪（資料庫強制）。平台身分（MS-BE-027）之前沒有登記或核准的端點，新增項目只經 migration。初始的資源類型是 API、SUBSCRIPTION、SEAT_PLAN、CREDIT_PACK、COMPUTE、MEDIA（版本 1）。

### 測試與 CI
支援環境矩陣：Python 3.11／3.12／3.13 × PostgreSQL 15／16／17（原生安裝），Docker Compose 全套，前端 Node 20／22。CI 設定在 `.github/workflows/ci.yml`。

後端測試分組（在 `backend` 目錄執行，先安裝 `requirements-dev.lock`）：
- 不需服務：`python -m pytest tests/unit tests/contract tests/known_defects/test_kd_unit.py`
- 需要整套服務在跑：`python -m pytest tests/test_*_live.py tests/known_defects/test_kd_live.py`（有些 live 測試在測試程序裡讀後端設定；`backend/` 沒有 `.env` 時要設 `APP_ENV=development`，M1 第二批起沒設會拒絕，MS-D37）

`tests/known_defects/` 的測試證明已知缺陷「仍然存在」，說明見該資料夾的 README 與 `docs/Known_Defects.md`。

一次完整的乾淨安裝檢查（空資料庫、migration 兩次、遷移工作兩次、以執行期帳號啟動、分區維護工作、全部測試）：
- 原生：`scripts/ci/native_install_check.sh`（需要 PostgreSQL、Redis 與環境變數，見腳本開頭）
- Compose：`scripts/ci/compose_check.sh`（每一步失敗都會讓腳本失敗，包括前端沒有回應 `index.html`）。若用 compose override 把服務開在其他埠，設定 `BACKEND_PORT`、`FRONTEND_PORT`、`POSTGRES_HOST_PORT`
- Compose 埠綁定（靜態，不啟動服務）：`python3 scripts/ci/compose_ports_check.py` 對版本庫中每個 compose 檔跑 `docker compose config`：不設變數時所有對外埠都只綁 `127.0.0.1`／`::1`，設 `COMPOSE_BIND_ADDRESS=0.0.0.0` 時 PostgreSQL、Redis 仍只綁迴環；`--self-test` 用改壞的 compose 證明檢查會失敗（MS-BE-045）

前端：`cd frontend`，然後 `npm ci`、`npm run type-check`、`npm test`、`npm run build`，再用 `node ../scripts/ci/check_frontend_dist.mjs dist` 檢查 build 產物：在 jsdom 載入 `dist/index.html` 與它引用的 JS，打開 `/` 時要導到 `/login` 並出現 Email、密碼欄位（不需要後端）。

依賴漏洞掃描（CI `security` job，會擋）：
- Python：`scripts/ci/pip_audit_gate.sh`（需先 `pip install pip-audit==2.9.0`）掃 `backend/requirements.lock` 與 `backend/requirements-dev.lock`。已登記在 `docs/Known_Defects.md` 的公告 ID 列在 `backend/security/pip-audit-allowlist.txt`；清單以外的新公告會讓 CI 失敗。
- 前端：在 `frontend` 執行 `node ../scripts/ci/npm_audit_gate.mjs security/npm-audit-allowlist.txt`，掃正式依賴（`npm audit --omit=dev`），不在 `frontend/security/npm-audit-allowlist.txt` 的 high／critical 公告會讓 CI 失敗；moderate 以下只列出。開發依賴不掃、moderate 不擋，但 compose 的前端映像目前安裝了開發依賴（MS-D13），這個缺口登記為 MS-D38。
- 秘密掃描：CI 的 gitleaks 映像以 digest 固定（`ghcr.io/gitleaks/gitleaks:v8.28.0@sha256:cdbb7c95…`）。
- 新公告出現時：升級套件，或先登記到 `docs/Known_Defects.md` 再把 ID 加進對應的允許清單。
- 最近一次掃描輸出：`docs/evidence/pip-audit-2026-12-20.txt`（M1 第二批升級後，只剩 MS-D27 的 python-jose／ecdsa 兩筆；升級前是 `docs/evidence/pip-audit-2026-12-11.txt`）、`docs/evidence/npm-audit-2026-12-11.txt`。

### 備份與還原（營運）
1. 建立 15 分鐘備份排程（Windows Task Scheduler）
   - `pwsh ./infra/backup/register_backup_task.ps1`
2. 立即執行單次備份
   - `pwsh ./infra/backup/backup_postgres.ps1`
3. 執行一鍵 restore drill（含 RPO/RTO 計算）
   - `pwsh ./infra/backup/run_restore_drill.ps1`
4. 檢視演練紀錄
   - `docs/Restore_Drill_Log.md`

備份/還原完整流程請見：`docs/Runbook_Backup_Restore.md`

### 預設帳號
- Email：`admin@example.com`
- Password：`ChangeThisPassword!`

首次啟動後請立即修改密碼（管理員密碼至少 16 字元）。這是公開的範例密碼：正式類環境啟動時種子管理員會改成 `DEFAULT_ADMIN_PASSWORD`，其他用它的啟用帳號會讓啟動失敗，登入時也會被拒（見「帳號密碼與角色」）。
