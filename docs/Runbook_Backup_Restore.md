# Backup / Restore Runbook (V1.1)

## 1. 目標
- RPO: 15 分鐘
- RTO: 4 小時

## 2. 備份策略
- PostgreSQL 使用每日全量備份 + WAL 保留。
- 每日產生備份檔，保留至少 30 天。
- 備份檔案上傳到公司內部備份儲存並校驗 SHA256。

### 2.1 執行工具
- 單次備份：`pwsh ./infra/backup/backup_postgres.ps1`
- 建立排程：`pwsh ./infra/backup/register_backup_task.ps1`
- 預設排程名稱：`TokenButler-Postgres-Backup-15m`
- 備份輸出目錄：`infra/backups`

## 3. 還原步驟
1. 停止寫入流量（維護模式）。
2. 建立新 PostgreSQL 實例。
3. 還原最新全量備份。
4. 回放 WAL 到目標時間點。
5. 執行資料完整性檢查：
   - usage_events 筆數抽樣
   - cost_ledger 與 usage_events request_id 對照
   - 最近 1 小時 gateway_requests 狀態一致性
6. 重新啟動 backend / worker。
7. 解除維護模式。

## 4. 每月演練模板
- 演練日期
- 演練範圍
- 備份版本
- 還原耗時（分鐘）
- 成功/失敗
- 發現問題
- 修復措施
- 負責人

## 5. 實際演練流程（建議每月至少一次）
1. 執行 `pwsh ./infra/backup/run_restore_drill.ps1`。
2. 觀察輸出欄位：
   - `restore_minutes` 必須 <= 240
   - `rpo_minutes` 必須 <= 15
   - `status` 必須為 `PASS`
3. 將結果新增至 `docs/Restore_Drill_Log.md`。
4. 若失敗，記錄 root cause 與修復計畫，並在修復後重跑一次演練。

## 6. 升級到 M1 租戶資料層（migration `e1a4c7d2b901`～`e5e8a1b6f345`）

SAI-MS v1.2.0-rc.3 附錄 P P6.10。下次啟動（API、worker 或 `alembic upgrade head`）會一次套用 5 個 migration；有正式資料的部署照下列順序做（分步的規格要求見 `docs/M1_Plan.md` O20）。

1. **步驟 0**：建立 PITR 還原點與完整備份（第 2、3 節），確認還原可用。migration `e1a4c7d2b901` 會另外把遷移前快照（每張表列數、帳本各幣別總額、每月 `usage_events` 列數）連同 SHA-256 存在 `tenant_migration_snapshots`，把這兩個值抄進遷移紀錄。
2. **資料庫角色**：`ms_app`、`ms_worker`、`ms_maintenance`、`ms_platform` 是整個 cluster 的角色。遷移帳號沒有 CREATEROLE 時，先由 DBA 建：`CREATE ROLE ms_app NOLOGIN NOSUPERUSER NOBYPASSRLS;`（四個都一樣）。
3. **執行期帳號**：正式類環境（`APP_ENV=production`／`staging`）要求 API 與 worker 用各自的登入帳號，不能用 `DATABASE_URL`（表的擁有者）。DBA 建兩個登入帳號（密碼用產生的、至少 12 字元）：`CREATE ROLE <api 帳號> LOGIN PASSWORD '<產生的密碼>' IN ROLE ms_app;`、`CREATE ROLE <worker 帳號> LOGIN PASSWORD '<產生的密碼>' IN ROLE ms_worker;`，設定 `APP_DATABASE_URL`、`WORKER_DATABASE_URL`。這兩個帳號不能是 superuser、不能有 BYPASSRLS、不能擁有任何表、不能是擁有者的成員，否則啟動被拒（結束碼 1）。
4. **大表（選用）**：要分批、每批 commit 的回填，先 `alembic upgrade e2b5d8e3c012`，再跑 `python -m app.db.tenant_backfill --batch-size 10000`（可中斷，再跑一次會從上次停的地方繼續；`--max-batches N` 跑 N 批就停，結束碼 3），最後 `alembic upgrade head`。大表的 `(tenant_id, …)` 索引可以在升級前用同樣的名稱 `CREATE INDEX CONCURRENTLY` 先建（名稱見 migration 說明）。
5. **步驟 5**：migration `e3c6e9f4d123` 重算快照，任何不同（列數、帳本總額差 0.000001、某月列數）就「Refusing to migrate」，步驟 4～7 都不會留下；這時不要重試，先查差異，必要時從步驟 0 的備份還原。
6. **確認**：`SELECT revision, sha256 FROM tenant_migration_snapshots ORDER BY id` 兩列的雜湊相同；`SELECT count(*) FROM tenants` 是 1。
7. **回退**：步驟 7（RLS）緊急回退是 `alembic downgrade e4d7f0a5e234`（寫稽核並通知 Owner）；再往前 `e3c6e9f4d123`、`e2b5d8e3c012`、`e1a4c7d2b901` 都可以 downgrade，資料不變（M1 測試逐次驗證）。

還原後的資料庫已含 RLS：用表的擁有者直接查資料前要在交易內 `SELECT set_config('app.tenant_id', '<租戶 id>', true)`，否則查詢報錯（這是刻意的 fail closed）。`pg_dump` 預設關閉 row security：沒有 superuser 或 BYPASSRLS 的帳號（包括表的擁有者）備份會直接報錯，不會只備份一部分；備份請用 superuser 或有 BYPASSRLS 的專用備份帳號（不要把 BYPASSRLS 給 API、worker 的帳號）。
