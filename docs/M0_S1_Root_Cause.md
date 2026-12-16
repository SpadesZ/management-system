# M0 必過項 S1 反覆失敗的根因與修正（2026-12-16）

> 分支 `m0-root-cause`，起點 `13b5fd4`（`m0-engineering-foundation` 的最新 commit）。
> 凍結驗收表 S1 的文字沒有改；本文件說明為什麼第 4～6 輪審核每次都在 S1 找到新例子，以及這次怎麼一次修掉，而不是再補一個例子。

## 1. 現象

| 輪次 | 審核找到的例子 | 當時的修法 |
|---|---|---|
| 第 4 輪 | 查詢參數繞過、範例值變形、鍵盤直排 | 加規則（MS-D44～D51） |
| 第 5 輪 | 開發模式種子的範例密碼在正式模式可登入；`Batman-2026!` 之類 | 種子管理員改密碼、只擋 `role == "ADMIN"`（MS-D52）；再加規則（MS-D53～D57），清單外常見字留 M1 |
| 第 6 輪（Owner 重現 `m0-round6-owner-repro/`） | ① 角色存成 `admin`、` ADMIN`、`SECURITY` 的帳號用範例密碼登入，並能呼叫只限管理員的 API；② 開發模式種子用 `admin123`，正式模式可登入；③ 改 `DEFAULT_ADMIN_EMAIL` 後正式啟動結束碼 3 | — |

每一輪都是「檢查看到的」與「實際生效的」不一致，修法只補當輪的例子。

## 2. 根因

**RC-A　「誰有特權」有兩種定義。** 啟動檢查 `secure_admin_accounts` 用 `User.role == "ADMIN"` 精確比對；權限判斷 `deps.require_roles` 與 `rbac` 先 `strip().upper()`。寫入時也不正規化、不驗證角色值，所以 `admin`、` ADMIN` 在權限上是管理員，在啟動檢查上不是。其他幾處（審批、匯出、範圍過濾）又各自精確比對，結果不一致。

**RC-B　密碼規則只檢查設定值，不檢查實際生效的憑證。** 規則只用在 `DEFAULT_ADMIN_PASSWORD`；建立、修改、註冊帳號不檢查；登入完全不檢查。資料庫裡任何角色、任何來源（開發模式、舊版本、直接寫 SQL）的弱密碼，在正式模式都能登入。

**RC-C　強度規則是一份手寫的例子清單。** 常見字短清單、鍵盤列、重複片段……每輪審核都能找到清單外的弱密碼（MS-D46、D47、D53、D54）。清單永遠追不完。

**RC-D　種子用 email 找管理員，卻固定用員工編號 `ADMIN0001`。** 換了 `DEFAULT_ADMIN_EMAIL` 就會再插一筆 `ADMIN0001`，唯一鍵衝突，啟動結束碼 3。

## 3. 設計（這次的修正）

**RC-A：一個角色定義。** `app/core/rbac.py` 的 `canonical_role_code()`（去前後空白、轉大寫，必須是已登記的 6 個角色之一，否則拒絕，不猜）與 `role_code_of(user)`（不合法的角色 = 沒有權限）。所有做權限判斷的地方都改用它（`deps`、範圍過濾、審批、匯出、用量事件、助理、工作產出）。寫入路徑全部正規化並拒絕未登記的值：API schema（`UserCreate`、`UserUpdate`，422）、`User` 模型的 `@validates("role")`（種子、註冊、CLI 都經過它）。新的 migration `5b7e2c9d4a13` 把既有的 `users.role` 正規化（每筆變更寫稽核 `USER_ROLE_NORMALIZED`），正規化後仍不是已登記角色時整個 migration 失敗並列出 user id（不改任何資料、不悄悄改權限），最後加 CHECK constraint `ck_users_role_registered`，之後連直接寫 SQL 也存不進 `admin`。資料庫若是「stamp」而非 migrate（`init_db` 對舊 schema 的路徑），種子在啟動時做同樣的正規化與拒絕。

**RC-B：一個密碼政策，用在每個「密碼生效或被使用」的地方。** `app/core/config.py` 的 `password_policy_issue()`：
- 設定檢查 `DEFAULT_ADMIN_PASSWORD`（使用者輸入：管理員 email、名稱）；
- `POST /users`、`PATCH /users/{id}`、`POST /auth/register`：正式類環境、所有角色，不合格回 422 `PASSWORD_POLICY_VIOLATION`；
- **登入**：正式類環境，密碼驗證通過後再用政策檢查送進來的明文（使用者輸入：帳號 email、名稱）；不合格就不發 token，回 403 `AUTH_PASSWORD_CHANGE_REQUIRED`，寫稽核 `AUTH_LOGIN_PASSWORD_CHANGE_REQUIRED`。所有角色、所有大小寫寫法、停用後再啟用的帳號都一樣，因為檢查的是實際送進來的密碼，與角色和帳號歷史無關；
- 正式類啟動：每個 ACTIVE 帳號（所有角色）都試專案公開的範例密碼（`ChangeThisPassword!`、`llm_finops`、`Passw0rd!`）。種子管理員仍改成設定的強密碼（同 MS-D52）；其他帳號讓 API 與 worker 拒絕啟動（結束碼 1，列出 email 與角色，每筆寫稽核）；
- 復原：`python -m app.cli reset-password --email ...`，新密碼從標準輸入讀，套用同一政策（所有環境），寫稽核 `USER_PASSWORD_RESET`。

**RC-C：加上強度估計，不再只靠例子。** zxcvbn 4.5.0（MIT、純 Python、離線）估計猜中所需次數，低於 10^12 就拒絕。估計時把帳號 email、名稱、產品名（llm_finops、TokenButler…）與範例值當成攻擊者已知的字。原有每一條規則（長度、範例值、常見字、鍵盤、重複、bcrypt 72 位元組）都保留、順序不變，估計是最後多一道。資料庫密碼也套用（已知字：DB 使用者、DB 名稱、主機）。MS-D47 因此在 M0 修完。實測：`Batman-2026!` 8.2、`Summer2026!!` 8.4、`Welcome@2026x` 8.7、`ChangeThisPassword!` 10.0、`admin123` 3.9 → 拒絕；隨機產生的 14 字元與 12 字元值約 14.0 與 12.0 → 接受（第 7 輪 N7-6 起，被接受的值不寫進文件）。16 字元隨機密碼 3000 個 0 個被估計拒絕；12 字元隨機密碼約 3% 被拒（換一個即可）。

**RC-D：種子不再撞號。** 管理員用 email（不分大小寫）找；要新建時用第一個沒人用的 `ADMINnnnn`。

**仍然保留的回歸：** `DATABASE_URL` 帶 `?password=` 等憑證查詢參數仍拒絕（既有單元測試與 compose 檢查不變）。

## 4. 證據（測試）

- 單元：`tests/unit/test_password_policy.py`、`test_role_canonical.py`（含 migration 的計畫與「先拒絕、不改資料」）、`test_cli_reset_password.py`；`test_startup_refusal.py` 多一個 CLI 入口。
- 真實 PostgreSQL、正式模式：`tests/test_account_password_policy_live.py`
  - 矩陣：6 角色 × 4 種寫法（標準、小寫、前後空白、混合大小寫）× 2 種生命週期（一直啟用；經管理 API 停用再啟用）× 5 個密碼（範例密碼與 `admin123`、`Batman-2026!`、`Summer2026!!`、`Password!Password!`）= 240 個帳號。0 個拿到 token；216 次登入 403 且各有一筆稽核；仍停用的 24 個 401；有範例密碼的啟用帳號讓正式啟動結束碼 1 並全部列出；寫法被 migration 正規化、新寫法存不進去。
  - 第 6 輪三個重現（角色寫法、`admin123`、換 `DEFAULT_ADMIN_EMAIL`）與換 email 但舊管理員是強密碼時可直接啟動。
  - 正式模式建立、修改、註冊拒絕弱密碼與未登記角色。
- 反向對照：拿掉登入檢查、把啟動檢查改回只看 `role == "ADMIN"`、拿掉 zxcvbn、改回固定 `ADMIN0001`、拿掉建立／修改檢查、拿掉模型角色驗證，各自都讓對應測試失敗（沒有 commit）。
- 正式模式容器（帶預設值）啟動：API、worker、CLI 都結束碼 1（CI compose job 也檢查）。

## 5. 限制

- 啟動時對每個啟用帳號做 3 次 bcrypt 驗證（最多 8 個執行緒）；帳號很多時啟動會變慢（8 核心約每 1000 個帳號 1～2 分鐘）。
- 範例密碼以外的弱密碼無法從 hash 找出，只能在登入時擋（登入 403，管理員或 CLI 重設）。
- 本修正之前、在正式模式發出的 token 不會被撤銷，到期（`JWT_EXPIRE_MINUTES`，預設 480 分鐘）才失效；M0 尚未有正式部署。（第二輪已改：見第 6 節，升級後之前的 token 全部失效。）
- 開發模式（development/dev/local/test）不檢查帳號密碼，讓本機與 CI 測試資料照舊可用；部署一定要 `APP_ENV=production` 或 `staging`。

## 6. 第二輪（第 7 輪審核之後，起點 `efe857e`）

第 7 輪（審核者 M、N）在同一條必過項找到兩類新問題。和第 4～6 輪一樣，它們不是新的例子，而是第一輪修正沒有涵蓋的兩個根因。

**RC-E　憑證有生命週期，token 沒有。** 第一輪只檢查「密碼」這個憑證，沒有檢查由它換來的 token。token 只帶 user id 與到期時間，所以：開發模式用範例密碼換到的 token，在正式模式仍有效（M-N2）；舊版本簽的 token 升級後仍有效（N7-5）；改密碼、重設、改角色後舊 token 仍有效（M-N3）；而且正式檢查不限制 token 壽命（M-N7）。另外「角色有哪些權限」仍由資料庫的 `role_permissions` 決定，表多一列就多一份權限（M-N4），這是同一類問題：實際生效的授權與定義不一致。
修正：token 綁定簽發時的 `APP_ENV`（`env`）與帳號的憑證版本（`cv`）。新 migration `7a4c9e2d1b68` 加 `users.credential_version`，由資料庫 trigger 在密碼、角色或狀態改變時加 1（直接寫 SQL 也一樣，不會變小）。`get_current_user` 拒絕環境不同、版本不同、缺這兩個欄位的 token，所以升級後所有舊 token 失效，大家重新登入。正式類環境 `JWT_EXPIRE_MINUTES` 必須是 1～1440。權限只採用 `app/core/rbac.py` 的定義內的部分，正式啟動時表與定義不同就拒絕（結束碼 1、寫稽核）。

**RC-F　「攻擊者已知的字」給得不完整，估計器也不完整。** 第一輪把 email、名稱、產品名整串交給 zxcvbn，但 zxcvbn 只比對整串，`System-Admin-2026` 這種「已知字＋分隔符＋年份」照樣估計很高（M-N1）；zxcvbn 也只有英文字典，其他語言的「密碼」、注音鍵盤轉寫、外洩清單上的長密碼都估計很高（N7-1）。估計器本身的 l33t 比對會列舉所有替換組合，一個精心構造的輸入要 1.4～1.9 秒（N7-2）。
修正：已知字拆成每一段（email 本地部分在 . _ - + 切開、網域每一段、名稱每個字、`DEFAULT_ADMIN_NAME`、角色名稱、產品與管理用字、範例值），用在每個檢查點（設定檢查、建立、修改、註冊、CLI、登入）；密碼拿掉已知字後，剩下的部分本身也要 10^12。加兩條規則：各語言「密碼」與鍵盤轉寫；離線外洩密碼清單（SecLists，MIT，931,057 筆，固定 SHA-256，缺檔或被改一律拒絕）。估計器換成有上限的 l33t 比對（最多 8 張替換表），只看前 72 個字元，用自己的字典副本（可並行）。原有規則一條都沒拿掉，順序不變，新規則排在最後。

**其他：** 角色正規化只處理 ASCII（`admın`、`ſecurity` 不再變成已登記角色），線上、離線、stamp 資料庫用同一規則，stamp 資料庫在啟動時補上 CHECK（M-N5、N7-8）；migration 拒絕時 API 印說明、結束碼 1（N7-4）；種子管理員只會是 ADMIN 帳號（N7-7）；文件不再寫被接受的密碼，並有測試掃描（N7-6）；README 指向 `m0-root-cause`（M-N8、N7-11）。

**密碼政策保證什麼：** 每一條規則都會執行並有測試，反向對照證明測試抓得到；但強度估計是估計，不是證明。它擋常見與外洩密碼、字典字與名字的簡單組合、帳號與產品自己的字、各語言的「密碼」；兩三個不相關的一般英文字加年份或符號仍可能被接受。隨機 12 字元約 4% 被拒，14 字元約 0.3%，16 字元幾乎不會。

**證據：** `tests/unit/test_password_policy_round2.py`、`tests/unit/test_credentials_and_roles_round2.py`、`tests/unit/test_docs_publish_no_accepted_password.py`、`tests/test_credential_lifecycle_live.py`（真實 PostgreSQL、正式模式，用審核者原本的輸入）。每個修正都做了反向對照（拿掉修正時對應測試失敗，沒有 commit）。缺陷登記 MS-D62～D80。

**仍然保留的限制：** 註冊與登入沒有次數限制（MS-D35，M1）；啟動時每個帳號 3 次 bcrypt（MS-D79，M1）；測試檔內的固定值是公開的，政策仍接受（既有斷言不改，交 Owner 決定）。
