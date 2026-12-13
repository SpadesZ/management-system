# PROJECT_STATE — management-system

唯一的動態狀態入口。規格在 `docs/SAI.md`，這裡只記狀態。每次實作、審核、整合、Owner 決定後更新。

標記：
- 【已驗證】最後更新者用 git、`gh api` 或讀檔親自核對過（時間見第 14 項）。
- 【開發者回報】實作代理、工作者或審核員的報告，沒有重跑。
- 【假設】未證實的前提。【提議】未經 Owner 核准。【未知】沒有資料。

沒有證據的項目不寫 PASS。

## 1. 規格

- SAI 版本：`SAI-MS v1.1.0`，狀態 PROPOSED，**未啟用**（v1.0.0 從未啟用，改 WITHDRAWN）。v1.1.0 新增附錄 P：產品、畫面、前端、後端、品質門檻（入口 `docs/SAI_Product_Experience_and_Engineering.md`，加 `docs/sai-p/` 兩個檔案）。正在做子代理審核迴圈：第 1 輪 MS-R1 得 65 分、第 2 輪 MS-R2 得 82 分、第 3 輪 MS-R3 得 86.5 分（門檻 90），三次都已在同一版本號內修訂（`docs/SAI.md` 第 19.2、19.3、19.4 節）；第 3 輪後修訂已完成，等第 4 輪由新審核員審；達 90 分後交 Owner。【已驗證】（`docs/SAI_ACTIVE.yaml`；分數【開發者回報】）
- 啟用的規格 SHA：無（等 Owner 啟用）。【已驗證】
- 啟用前有拘束力的：計劃書 §25（Owner 2026-12-12 核准）、凍結的 `docs/M0_Acceptance_Matrix.md`、`docs/SAI.md` 第 13 節的 Owner 決定。【已驗證】

## 2. Phase、分支、SHA

| 項目 | 值 | 標記 |
| --- | --- | --- |
| 目前 phase | M0（工程地基） | 【已驗證】 |
| 目前 milestone | M0 第 6 輪審核未通過，已上報 Owner（修正循環 1～5 已做；第 4、5、6 輪審核未通過） | 【開發者回報】 |
| M0 正式驗收 | **尚未通過**（見第 3、6 項） | 【已驗證】 |
| 實作分支 | `m0-engineering-foundation` | 【已驗證】 |
| 實作分支遠端 HEAD | `b1037cb618e92fc8c717b6697360a41a5766018e`（修正循環 5；第 6 輪受審 SHA） | 【已驗證】 |
| 保留的已審 SHA | `1c29439`（第 3 輪）、`1cc170f`（第 4 輪）、`236e2bd`（第 5 輪）、`b1037cb`（第 6 輪） | 【已驗證】 |
| 文件分支 | `arch-contract-v2`（docs only，從 `1c29439` 開出）。v1.1.0 首次提議 commit `b3b6e2f` 的 parent 是 `470aa0f`；第 1 輪審核後修訂 commit `3c240b6`（parent `b3b6e2f`）；第 2 輪審核後修訂 commit `e1b78df`（parent `3c240b6`）；第 3 輪審核後修訂的 commit（本檔所在 commit）parent 是 `e1b78df` | 【已驗證】 |
| `main` | `3b9fc18`（M0 基準，未變） | 【已驗證】 |

## 3. 已完成與已驗證的交付

| 交付 | 證據 | 標記 |
| --- | --- | --- |
| M0 工程地基程式到 `1c29439`（CI、鎖定依賴、設定檢查、已知缺陷重現、威脅模型） | CI run 48825409451：push、attempt 1、success、13/13 jobs success | 【已驗證】 |
| 兩位獨立審核員 E、F 對 `1c29439` 各給 100/100，所有閘門 PASS | 審核報告（第 7 項） | 【開發者回報】 |
| 但 `1c29439` **不能作為 M0 正式驗收**：之後判定 `?password=` 繞過屬 S1 必過項缺陷（第 6 項）；Owner 也要求完整審核證據 | 第 6、8 項 | 【開發者回報】 |
| 架構契約 v2（計劃書 §25），Owner 2026-12-12 核准 | commit `694a0ea`、`fbf3071` | 【已驗證】 |
| SAI 入口、版本登記、本檔 | commit `a59374d`（v1.0.0，已 WITHDRAWN） | 【已驗證】 |
| `SAI-MS v1.1.0` 提議（附錄 P） | commit `b3b6e2f`（首次提議）；`3c240b6`（MS-R1 後修訂）；`e1b78df`（MS-R2 後修訂）；本檔所在 commit（MS-R3 後修訂）。PROPOSED，未核准、未啟用 | 【已驗證】 |

## 3a. 第 4～6 輪（2026-12-13 更新）

- 第 4 輪 `1cc170f`：G 94（S1 不通過）、H 98。修正循環 4 → `236e2bd`。【開發者回報】
- 第 5 輪 `236e2bd`：I 100、J 98（S1 不通過：開發模式種子的管理員在正式模式仍可用範例密碼登入）。修正循環 5 → `b1037cb`，CI run 48961436134 13/13 success。【CI 已驗證；分數開發者回報】
- 第 6 輪 `b1037cb`：K、L 因額度用完中斷，沒有正式分數。兩人留下的原始證據與主代理 2026-12-13 自己重現（`m0-round6-owner-repro/`）都顯示 S1 缺口：角色寫成 `admin`／` ADMIN` 或非管理員角色的帳號帶範例密碼，正式模式可登入並拿到管理員權限；開發模式用弱但非範例的種子密碼，正式模式仍可登入；改 `DEFAULT_ADMIN_EMAIL` 後正式啟動 exit 3。判定第 6 輪不通過（連續第 3 次），依規則上報 Owner，不自行再修。【已驗證：本機 PG16 重現】

## 4. 目前工作與寫入所有權

| 範圍 | 擁有者 | 目前工作 | 標記 |
| --- | --- | --- | --- |
| `m0-engineering-foundation` | 本任務的實作代理（Claude，task thread） | 停在 Owner Gate：等 Owner 決定第 6 輪不通過後怎麼做。一次只有一個寫入者 | 【已驗證】 |
| `arch-contract-v2` | 同上 | SAI 與本檔（docs only） | 【已驗證】 |
| `main` | 只有 Owner 能核准合併 | 不動 | 【已驗證】 |
| repo 設定、權限、可見度 | Owner | 不動 | 【已驗證】 |

## 5. 待辦與下一個授權動作

下一個授權動作：**停在 Owner Gate。** 第 4、5、6 輪審核連續不通過，依「三次失敗後上報」規則，等 Owner 決定修正範圍與下一步。【已驗證】

Owner 決定後才可能的動作：修正循環 6 → CI → 兩位新審核員審同一最終 SHA → 證據包 → Owner 正式驗收 → 隔離分支開始 M1。【提議】

並行、不阻擋上面：兩份 SAI 審核迴圈完成後，Owner 審閱並決定是否啟用 `SAI-MS v1.1.0`。M0 修正等 SAI 定好再開始（Owner 2026-12-13）。【已驗證】

## 6. 已知缺陷、風險、外部阻礙

已登記缺陷：權威來源是 `docs/Known_Defects.md`（不在這裡重抄）。

`1c29439` 上未登記的審核發現：

| 來源 | 發現 | 位置（`1c29439`） | 處理 | 標記 |
| --- | --- | --- | --- | --- |
| 審核者 F L-1 | `DATABASE_URL` 的 `?password=` 可繞過資料庫密碼檢查。檢查只讀 userinfo 的密碼；psycopg2 實際用 query 參數的 `llm_finops` 連線。F 評 Low 未扣分；之後判定屬凍結驗收表 S1 必過項的缺陷 | `backend/app/core/config.py:152-156` | M0 修正循環 3 | 位置【已驗證】；重現【開發者回報】（F 的重現紀錄，主代理再次重現） |
| F M-2、E L-E2 | compose 把 backend `18001`、frontend `5173` 綁在所有網路介面；種子管理員密碼公開 | `docker-compose.yml:50`、`:80` | phase 判定中 | 位置【已驗證】 |
| F M-1 | MANAGER／FINANCE 可讀所有部門的審批申請 | `backend/app/api/routers/approvals.py:28-29` | phase 判定中 | 位置【已驗證】 |
| E L-E1 | leet／鍵盤序列密碼可過常見字檢查 | `config.py` | 改善 backlog B1 | 【開發者回報】 |
| F L-2 | JWT 與主金鑰強度規則比管理員密碼寬 | `config.py` | backlog B2 | 【開發者回報】 |
| F L-3 | README 只有 PowerShell 指令；沒有一行看正式環境拒絕的指令 | `README.md` | backlog B3 | 【開發者回報】 |
| E I-E1～I-E3 | 非 UTF-8 `.env` 印 traceback；actions 用 tag、pip-audit 無雜湊；compose 拒絕檢查沒驗結束碼 | 見 E 報告 | backlog B4 | 【開發者回報】 |

風險：
- 兩位審核員都是 Opus，獨立性只靠各自全新的 session 與 brief；可能有共同盲點。【開發者回報】
- 審核分數不代表產品可商用；M0 分數只衡量 M0 範圍。【已驗證：凍結驗收表】

外部阻礙：
- LIB 寫入權限尚未提供（影響 LIB，不影響本 repo）。【開發者回報】
- Fable 審核員需付費，不使用。【開發者回報】
- 真實供應商資料與帳單（M3）需要授權與花費，需 Owner 核准。【已驗證：§25.9、SAI 第 12 節】
- 沒有真實客戶（M6）。【已驗證】

## 7. 最新測試、CI、審核與證據

CI（`gh api repos/SpadesZ/management-system/actions/runs?branch=m0-engineering-foundation&per_page=5`）【已驗證】：

| run | SHA | 結果 |
| --- | --- | --- |
| 48961436134 | `b1037cb` | success（13/13 jobs） |
| 48955906773 | `236e2bd` | success（13/13 jobs） |
| 48825409451 | `1c29439` | success（13/13 jobs） |
| 48814944718 | `f5e72c6` | success |
| 48809782378 | `7696fe8` | failure（compose 啟動競態，修正循環 1 修好並登記 MS-D34） |
| 48794747334 | `70a0c95` | success |
| 48794484303 | `8299d0b` | failure（早期 workflow） |

審核分數【開發者回報】：

| 審核員 | 輪次 | SHA | 分數 |
| --- | --- | --- | --- |
| A | 1 | `70a0c95` | 100 |
| C、D | 2 | `f5e72c6` | 100、100 |
| E、F | 3 | `1c29439` | 100、100 |
| G、H | 4 | `1cc170f` | 94（S1 不通過）、98 |
| I、J | 5 | `236e2bd` | 100、98（S1 不通過） |
| K、L | 6 | `b1037cb` | 中斷，無分數；S1 缺口已重現 |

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
| P1 | M0：第 6 輪不通過後的下一步（上報中） | 【已驗證】 |
| P2 | 啟用 `SAI-MS v1.1.0`（Owner 2026-12-13：先審好兩份 SAI 再繼續修系統） | 【提議】 |
| P3 | compose 埠綁定與審批列表範圍屬 M0 還是 M1（`SAI-MS v1.1.0` 提議：審批跨部門可讀的修正與回歸測試由附錄 P MS-BE-011 在 M1 承接，M0 驗收表不變） | 【開發者回報】 |
| P4 | `docs/SAI.md` 第 17 節衝突 K1（§25.9 M1 列需修正）與 K7（驗收 2～7、11 逐項編號） | 【提議】 |
| P4a | `docs/SAI.md` 第 17 節 K10～K21：RTO 1 小時加嚴、錯誤格式外層、保留期上下限與租戶可調、Cookie 與 §25.10（限同源）、背景工作 Celery 或資料庫輪詢、M1b 是否加進 M1 閘門、§25.7 第 3 步核准者（K16）、§19 路徑與分頁與棄用期（K17）、M1 起關閉公開註冊（K18，M0 不變）、§1 定位字面（K19）、租戶子網域與 §25.10 CORS（K20）、§2 容量讀成全平台總量（K21） | 【提議】 |
| P4b | 附錄 P 第 P10 節 PX-1～PX-15（每項附選項與代價；含部署型態與資料落地 PX-5、M1b 閘門 PX-6、背景工作 PX-7、RTO PX-9、自助試用 PX-10、逐租戶金鑰 PX-11、第二區域 PX-12、營運與合約數字 PX-13、租戶網址模型 PX-14、商用驗證門檻 PX-15；PX-3 容量已改寫） | 【提議】 |
| P5 | LIB 寫入權限的實際開通（原則已核准） | 【開發者回報】 |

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

- **B1** leet 與鍵盤序列密碼（E L-E1）。分類 Proposed。版本：`1c29439`。假設：正規化常見替換可擋住。條件：正式環境拒絕矩陣。結果：未評估。理由：README 寫明「不是字典檢查」，不違反驗收表字面。不確定：強度估計套件的依賴成本。重新評估：M1 開始時。
- **B2** JWT 不得包含範例值、主金鑰熵值下限（F L-2）。Proposed。版本：`1c29439`。其餘欄位：未知。重新評估：M1 開始時。
- **B3** README 加 bash 指令與正式環境拒絕示範（F L-3）。Proposed。版本：`1c29439`。其餘欄位：未知。重新評估：下次改 README。
- **B4** 供應鏈與小修：actions 釘 commit SHA、pip-audit 雜湊鎖定、非 UTF-8 `.env` 訊息、compose 拒絕檢查驗結束碼（E I-E1～I-E3）。Proposed。版本：`1c29439`。其餘欄位：未知。重新評估：M5 或更早。
- **B5** 不同模型的審核員以提高獨立性。Deferred。假設：不同模型盲點不同。條件：不額外付費。結果：未執行。不確定：同模型審核的共同盲點大小未知。重新評估：Owner 核准預算，或有免費的不同模型審核員。
- **B6** `APP_ENV` 未設時預設 development（MS-D37）。Deferred 到 M1（已登記）。理由：改預設會改變現有開發與 CI 行為。重新評估：M1。

未解假設：
- 【假設】同模型、不同 session 的審核員足以算「獨立」。
- 【假設】CI 9 格原生加 compose 共 10 格，代表凍結驗收表宣告的支援環境；其他作業系統未測。

## 11. 被否決的方案

- **X1 Fable 審核員**。版本：2026-12-11 M0 第 3 輪前。假設：不同模型提高審核獨立性。條件：需付費 usage credits。結果：未使用。理由：不得額外付費。不確定：見 B5。重新評估：Owner 核准付費或有免費替代。
- **X2 §22 W1～W10 工期表**。版本：計劃書 v1.1.0（2026-05-25）。假設：依週數排程可控。條件：無。結果：2026-12-12 被 §25.9 phase gate 取代，保留為歷史。理由：以證據與審核過關，不以日曆。不確定：無。重新評估：Owner 要求日曆計畫時。
- **X3 保留 PASSWORD／COOKIE 憑證（MS-D31 的單一保管人或禁止多人授權方案）**。版本：`1c29439` 的 `ai_account_credentials`。假設：限制人數可降低風險。條件：供應商條款與產品不得支援帳號共享。結果：Owner 2026-12-12 選選項 A（移除一般用途密碼與 cookie 共享）。理由：限制人數仍是帳號共享。不確定：現有帳號遷移的實際數量【未知】。重新評估：供應商正式授權某種共享方式時。
- **X4 分攤捨入差額全歸 UNATTRIBUTED**。版本：2026-12-11 架構稽核提案。結果：Owner 2026-12-12 選最大餘數法。理由：確定性、守恆、可重算。不確定：未知。重新評估：未知。
- **X5 開發環境 CORS 預設 `*`（凍結計畫原文）**。版本：M0 凍結時。結果：Owner 2026-12-12 核准改為明確 localhost（§25.10）。理由：降低開發環境暴露。不確定：區網開發需手動設定。重新評估：未知。
- **X6 LIB 通用收斂指標（全部 episode 5 輪內 60%／80%）**：屬 LIB，不在本 repo；Owner 2026-12-12 否決。

## 12. 重新評估條件

- B1～B4：M1 開始或下次修改相關檔案。
- B5、X1：Owner 核准預算，或出現免付費的不同模型審核員。
- K1～K21 衝突、PX-1～PX-15：下一個 SAI 修正案或 Owner 審閱 `SAI-MS v1.1.0` 時。
- 不得在沒有新假設或條件改變時重跑失敗的實驗。

## 13. 交接（新代理照做）

1. 讀規格：`docs/SAI.md`、`docs/SAI_ACTIVE.yaml`，再讀它們規範引用的章節。不要把聊天摘要當規格。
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

- 時間：2026-12-13T12:58:13Z（UTC）。
- 方法：`git rev-parse`、`git ls-remote origin arch-contract-v2`（MS-R3 後修訂前遠端是 `e1b78df`）、`git hash-object`（`docs/SAI_ACTIVE.yaml` 的 blob）、讀 `b1037cb` 程式查證附錄 P 的現況欄（本輪新增：`frontend/src/router/index.ts:36-72` 的 25 個頁面路由、`frontend/src/views/` 25 個畫面檔、`frontend/package.json` 的依賴、`backend/app/models/entities.py:753`、`api/routers/usage_purposes.py`、`api/routers/ai_accounts.py`、`api/routers/my.py`）；用腳本比對附錄 P 需求表與追溯表（125 條、優先與 phase 一致）；`SAI_ACTIVE.yaml` 用 Python `yaml.safe_load` 解析；M0 部分沿用 2026-12-13T07:40:00Z 的驗證（`gh api .../actions/runs/48961436134`、本機 PostgreSQL 16 重現第 6 輪缺口）。
- 更新者：本任務的實作代理（`arch-contract-v2`）。
