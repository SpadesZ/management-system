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

Use Docker Compose and Python 3.11+ on a machine with ports 5432, 6380, 18001, and 5173 available. The Compose file uses fixed container names, so run one copy at a time.

```powershell
git clone https://github.com/SpadesZ/management-system.git
cd management-system
Copy-Item .env.example .env
python -c "import secrets,base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Put the first generated value in `MASTER_ENCRYPTION_KEY` and the second in `JWT_SECRET_KEY` in `.env`. Keep `GATEWAY_MOCK_PROVIDER=true` for the local demo.

```powershell
docker compose up -d --build
python -m unittest discover -s backend/tests -p "test_smoke_live.py" -v
```

Open [the app](http://localhost:5173) or [API docs](http://localhost:18001/docs). The seed login is `admin@example.com` / `ChangeThisPassword!`; change it before using the app with real data.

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
1. 複製環境變數
   - `copy .env.example .env`
2. 產生主金鑰（32-byte URL-safe base64）填入 `MASTER_ENCRYPTION_KEY`
3. 啟動
   - `docker compose up --build`
4. 開啟
   - Backend: `http://localhost:18001/docs`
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
- `JWT_SECRET_KEY` 不能是範例值；至少 32 字元、至少 8 種不同字元，且不能有超過一半是同一個字元（建議 `python -c "import secrets; print(secrets.token_urlsafe(48))"`）
- `MASTER_ENCRYPTION_KEY` 不能是範例值；必須能直接建立 `cryptography` 的 `Fernet(key)`（32-byte URL-safe base64），且不能是全零或幾乎全同的位元組
- `DEFAULT_ADMIN_PASSWORD` 不能是範例值；至少 12 字元，小寫、大寫、數字、符號 4 類中至少 3 類，且不能有超過一半是同一個字元
- 資料庫密碼：`DATABASE_URL` 內的密碼，以及有設定時的 `POSTGRES_PASSWORD`，都必須至少 12 字元，且不是常見密碼（`llm_finops`、`postgres`、`password`、`changeme`、`admin`，不分大小寫，後面加數字也算）
- `CORS_ALLOWED_ORIGINS` 每個來源都必須是 `https://host[:port]`；不接受 `*`、`null`、萬用字元、路徑或 `http://`（留空 = 不開放跨來源）
- 不認得的 `APP_ENV` 也會被拒絕

API（`uvicorn app.main:app`）、worker（`python -m app.worker`）與 `alembic upgrade` 都會做這個檢查；被拒絕時只印出說明（沒有 Python traceback），結束碼 1。Alembic 即使直接用環境變數 `DATABASE_URL` 也會檢查。開發環境用 `.env.example` 的範例值仍可啟動，只會記警告。

### 測試與 CI
支援環境矩陣：Python 3.11／3.12／3.13 × PostgreSQL 15／16／17（原生安裝），Docker Compose 全套，前端 Node 20／22。CI 設定在 `.github/workflows/ci.yml`。

後端測試分組（在 `backend` 目錄執行，先安裝 `requirements-dev.lock`）：
- 不需服務：`python -m pytest tests/unit tests/contract tests/known_defects/test_kd_unit.py`
- 需要整套服務在跑：`python -m pytest tests/test_*_live.py tests/known_defects/test_kd_live.py`

`tests/known_defects/` 的測試證明已知缺陷「仍然存在」，說明見該資料夾的 README 與 `docs/Known_Defects.md`。

一次完整的乾淨安裝檢查（空資料庫、migration 兩次、啟動、全部測試）：
- 原生：`scripts/ci/native_install_check.sh`（需要 PostgreSQL、Redis 與環境變數，見腳本開頭）
- Compose：`scripts/ci/compose_check.sh`

前端：`cd frontend`，然後 `npm ci`、`npm run type-check`、`npm test`、`npm run build`，再用 `node ../scripts/ci/check_frontend_dist.mjs dist` 檢查 build 產物：在 jsdom 載入 `dist/index.html` 與它引用的 JS，打開 `/` 時要導到 `/login` 並出現 Email、密碼欄位（不需要後端）。

依賴漏洞掃描（CI `security` job，會擋）：
- Python：`scripts/ci/pip_audit_gate.sh`（需先 `pip install pip-audit==2.9.0`）掃 `backend/requirements.lock` 與 `backend/requirements-dev.lock`。已登記在 `docs/Known_Defects.md` 的公告 ID 列在 `backend/security/pip-audit-allowlist.txt`；清單以外的新公告會讓 CI 失敗。
- 前端：在 `frontend` 執行 `node ../scripts/ci/npm_audit_gate.mjs security/npm-audit-allowlist.txt`，掃正式依賴（`npm audit --omit=dev`），不在 `frontend/security/npm-audit-allowlist.txt` 的 high／critical 公告會讓 CI 失敗；moderate 以下只列出。
- 新公告出現時：升級套件，或先登記到 `docs/Known_Defects.md` 再把 ID 加進對應的允許清單。
- 最近一次掃描輸出：`docs/evidence/pip-audit-2026-12-11.txt`、`docs/evidence/npm-audit-2026-12-11.txt`。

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

首次啟動後請立即修改密碼。
