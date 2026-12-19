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

## 7. 第三輪（第 8 輪審核之後，起點 `14e4663`）

第 8 輪（審核者 O、P）在同一條必過項又找到兩類問題。審核者自己的修法建議都是「多比對幾種例子」；這一輪仍先找根因，再用產生的變體（不是審核者的例子）測試。

**RC-G　憑證的來源沒有被記錄。** 前兩輪檢查了設定值、範例密碼、密碼強度與 token，但從不問「這個已存的密碼是在哪裡設定的」。開發模式不檢查帳號密碼，而且任何人都能用公開的範例密碼當種子管理員；在那裡建立的 ADMIN（密碼很強，由建立者決定），或被改掉的種子管理員密碼，同一資料庫改成正式模式後照樣有效（O8-1，High）。第二輪讓開發 token 失效，只處理了 token，沒有處理用 token 寫進去的帳號。
修正：新 migration `8c3f5a1e9d27` 加 `users.credential_env`、`credential_policy_version`。`app/models/entities.py` 的 mapper event（`app/core/credential_provenance.py`）在新增帳號、改密碼（任何路徑：API、CLI、種子）時記錄寫入程序的 `APP_ENV` 與當時執行的密碼政策版本；非正式類環境改角色也記錄。正式類環境登入時，憑證不是在正式類環境設定的帳號（包括升級前就有的帳號，值為 NULL）不發 token，回 403 `AUTH_PASSWORD_CHANGE_REQUIRED`、稽核原因 `credential_not_set_in_production`；啟動時列出這些帳號。升級的明確路徑是在正式環境執行 `python -m app.cli reset-password`（輸出寫明 `set in APP_ENV=production`）或由在正式環境登入的管理員改密碼；用開發設定跑 CLI 不算。種子管理員：密碼等於通過設定檢查的 `DEFAULT_ADMIN_PASSWORD` 時記為正式設定；否則不套用、寫稽核並說明用 CLI（O8-3：密碼在正式環境改過時也說明 `DEFAULT_ADMIN_PASSWORD` 對它無效）。選擇「登入時強制重設」而不是「拒絕啟動」：拒絕啟動會讓一個開發期帳號擋住整個服務，而 403 讓其他帳號照常運作，且每次都寫稽核。代價：升級後，在開發環境或升級前設定密碼的帳號（種子管理員除外）都要在正式環境重設一次。

**RC-H　規則只看輸入的寫法，估計器高估組合。** 每條字詞規則只比對輸入的原樣（SASLprep、轉小寫），所以重音寫法（`Coração2026!!`，P8-1）、其他文字的仿字（`Pаsswоrd2026!`，P8-4）、反寫（`nimdA-metsyS-2026`，P8-2）都過。zxcvbn 對多段組合把估計乘上段數的階乘、把分隔符當暴力字元，`Default-Pass-2026` 估計超過 10^12，但前 100 名常見字的這種組合只要約 10^5.4 次就能試完（O8-2）。`ß` 轉小寫變兩個字元，讓鍵盤規則丟 TypeError（P8-3）。
修正（`app/core/password_composition.py`，接在既有規則之後，原有規則不動）：① 其他寫法：去重音（逐字 NFKD、去掉組合符號，不分解的字母另列）、仿字換成拉丁字母（UTS #39 confusables 的西里爾、希臘、亞美尼亞字母，NFKD 前後各一次，並從輸入原文算一次），字詞規則、外洩清單與組合估計都對每種寫法再跑；② 反寫：已知字、外洩清單、組合估計都比對反寫；③ 組合估計：字母段取字典排名的最佳切法（已知字第 1 名、反寫乘 2、不是字的字母 26），年份、兩位數、分隔符固定猜測數，全部大小寫一致時只算一次，相乘再乘 10，低於 10^12 以 `common_words` 拒絕；④ fail closed：任何規則出錯都拒絕（`check_failed`），只記錯誤類型；`_key_of` 讓鍵盤規則接受任何字元。

**其他：** stamp 過或被刪 trigger 的資料庫在啟動時補回 credential_version trigger 並寫稽核（P8-5）；沒有 `alembic_version` 的舊 schema 依各 revision 加的表與欄位判斷版本，stamp 在那一版再升級，不一致時結束碼 1 並說明（P8-6），舊 migration 一個都沒改；403 只在密碼正確時出現，判定接受（MS-D90）。

**測得的結果（固定亂數種子，見測試）：** 審核者的輸入全部拒絕。產生的變體：重音 400 個、仿字 400 個、反寫字 300 個、反寫整串 300 個、反寫的產品／角色字 300 個，0 個被接受。兩個常見字＋分隔符＋年份：前 100 名 0%（第 8 輪前 94.5%～97.2%），前 1,000 名 0.3%～0.9%，前 3,000 名約 22%～27%（估計已接近 10^12，見限制）。誤殺：隨機 12、14、16、20 字元各 1,000 個，新規則 0 個拒絕；4、5 個中等常見字（排名 2,000～20,000）組成的通行句 0 個被拒。最壞一次檢查約 70 ms。

**證據：** `tests/unit/test_password_policy_round3.py`、`tests/unit/test_startup_round3.py`、`tests/test_round3_live.py`（真實 PostgreSQL、正式模式）。每個修正都做了反向對照（拿掉修正時對應測試失敗，沒有 commit），第二輪的反向對照也重跑。缺陷登記 MS-D81～D90。

**改變的既有斷言（都變嚴格）：** `test_account_password_policy_live.py::test_changed_default_admin_email_with_a_strong_old_admin_starts_directly` 原本斷言開發期設定的舊管理員在正式模式可登入，這正是 O8-1，改為 403 → 正式環境 CLI 重設 → 200；`test_config_security.py` 的五個常見字加一位數改為拒絕（另加一個含隨機段的值保留原本的邊界）；`test_password_policy_round2.py` 的 `Alice-Chen-2026`、`Bob.Wang.2026!` 對無關帳號改為 `common_words`；`test_credential_lifecycle_live.py` 的 head revision 改為 `8c3f5a1e9d27`（新 migration）。

**仍然保留的限制：** 組合估計是模型：前 3,000 名常見字的兩字組合仍有約兩成被接受（MS-D82），要再收緊可提高組合估計的門檻或要求管理員密碼更長，交 Owner 決定；只有英文字典，其他語言的字按字母數估計；升級後需要重設非種子帳號的密碼（MS-D81 的代價）；MS-D35、D79 不變。

## 8. 第四輪（第 9 輪審核之後，起點 `f945727`）

第 9 輪（審核者 Q、R）仍判 S1 未過：中文情境的管理員弱密碼（`Guanliyuan@2026`、「管理員」的注音鍵位 `Ej03xu3m06@2026`）可以當正式 ADMIN 密碼（Q9-2、R9-1），外洩清單上的值加內部分隔符就不在清單上（R9-2），升級後舊 token 仍有效（Q9-1）；另有 6 個 Low。這一輪仍先找每一類的根因，再用產生的變體與審核者的整份題庫量測，不再逐一加例子。

**RC-I　來源只在入口檢查。** 第三輪記錄了憑證來源，但只在登入時檢查；token 一旦發出，之後的每個請求只檢查狀態與憑證版本。從沒有來源檢查的版本升級時，升級前發給開發期後門的 token 仍可建立新的 ADMIN（Q9-1）。修正：`get_current_user` 在正式類環境每個請求都套用同一條來源規則（`credential_provenance_problem`），不合格回 401。沒有另加提高 `credential_version` 的 migration：請求時的檢查涵蓋所有舊 token，包括以 SQL 清掉來源的情況，migration 只會在升級那一刻作用一次。

**RC-J　每份清單各自正規化。** 外洩清單、常見字、已知字各自轉小寫、去裝飾，沒有共用的正規化，所以「清單上的值」只對其中一種寫法成立（R9-2，也讓 README 說得過頭，R9-6）。修正：`app/core/password_forms.py` 的 `lookup_keys` 是每份清單查詢前唯一的正規化（casefold、去掉看起來是打字加的內部分隔符，各自反寫）；`cover` 用同樣的分隔符判斷。

**RC-K　只有英文的字典與讀法。** 同一個字的其他寫法沒有被讀回成字：注音鍵位、聲調數字、其他文字的仿字與羅馬化、進階 l33t；組合估計只有英文字典，拼音按字母計價（10 個字母 ≈ 26^10），數字只認年份（Q9-2、R9-1）。修正：① `spellings` 產生每種讀法並帶價格（注音、聲調、羅馬化 ×2；l33t 依符號常見度 2～8 倍；仿字用 UTS #39 對照表，1,367 個字），每種讀法都跑字詞規則、外洩清單與組合估計，估計加上讀法的價格；有價格的讀法不跑 zxcvbn 為基礎的兩條估計（那兩條不知道讀法的價格，會讓隨機值被誤拒）；② `app/core/password_multilingual.py`：漢語拼音音節表、注音標準鍵盤、威妥瑪／通用／護照拼音、俄文與韓文鍵盤、中文角色字與常見密碼字、台灣常見姓氏（約 70 組、依常見度排序），全部離線、自寫；③ 組合估計加入外洩清單詞庫（71,213 字，以 SHA-256 釘住）與中文詞、姓氏字典，整段都是音節的字母段每個音節 200，數字段讀成愛情數字、重複、順序、日期（含民國年）、台灣手機號（10^8）。少於 4 個字母的詞只在整段字母時使用，詞庫的短詞至少 200（詞庫有大量兩三個字母的片段，不設下限時隨機值的每個短字母段都幾乎免費）；姓氏表的短詞在姓名寫法（全小寫、首字大寫、全大寫）時用自己的排名，量測顯示姓氏也套下限時審核者的姓名模板又有 13/300 被接受。④ 管理員規則（最短長度或只收產生的密碼）是待決的 Owner 決定，程式只留一個掛勾 `config.role_password_issue`（回傳 None，每個呼叫點都傳角色），沒有加規則。

**RC-L　啟動檢查只看存在，不看狀態；檢查與寫入不是同一步。** trigger 只確認名稱存在（停用、function 被換掉都看不出來，Q9-3）；alembic_version 只確認有沒有（空表、stamp 與 schema 不符、未知 revision 都變成 traceback，Q9-4）；只差大小寫的同名設定由環境變數順序決定哪個生效（Q9-5）；被拒的啟動已經寫入新的種子管理員（Q9-6）；HTTP 層沒有擋控制字元，NUL 與單獨的代理字元變成 500，FastAPI 的 422 還回傳送出的值（R9-5）。修正：trigger 比對啟用狀態、型別、function 名稱、語言與內容，不符就重建、所有帳號憑證版本加 1、寫稽核；有其他 trigger 或 `session_replication_role` 不是 origin 時正式類拒絕啟動。`check_version_table` 在升級前比對 alembic_version 與 schema，異常就結束碼 1、只印說明、不改資料、不建議 stamp。`conflicting_setting_names` 讓衝突的設定拒絕啟動。種子順序改成所有會拒絕的檢查都在寫帳號之前，被拒時 rollback、只 commit 拒絕的稽核；log 如實描述。請求的密碼欄位在 schema 驗證時拒絕控制字元與單獨的代理字元，422 不回傳送出的值；政策本身也以 `invalid_characters` 拒絕。

**量測（固定種子；審核者的題庫原樣重跑，帳號 email 與名稱同審核者的設定）：**

| 題庫 | 第四輪前（`f945727`）被接受 | 現在被接受 |
|---|---|---|
| 審核者 R 拼音 600 | 115 | 0 |
| 審核者 R 外洩值加分隔符 1,000 | 103 | 0 |
| 審核者 R battery1 121 | 13 | 9（產品型號 8、手機號 1） |
| 審核者 R battery2 36 | 16 | 2 |
| 審核者 Q 題庫 4,322 | 822 | 185（見下） |
| 審核者在 E2E 用的 13 個值 | 13 | 1（產品型號） |
| 產生的台灣姓名變體 600（70 組姓氏拼法 × 30 個名字） | 545 | 26 |
| 對照：隨機 12～20 字元 4,000 | 3,950 | 3,949 |
| 對照：隨機英數 12、16 字元 1,000 | 882 | 881 |

審核者 Q 題庫中仍被接受的 185 個：兩個非英文字加年份 120/315、台灣手機號加字 39/150、產品型號 16/69、其他鍵盤配置的路徑 4/156、土耳其文字 3/907、進階 l33t 2/99、拼音 1/179。注音 233、台灣姓名＋年份 300、民國日期＋字 299、日期＋名字 500 全部 0。最壞一次檢查 0.05 秒。對照組多出的 2 個誤拒來自 l33t 與注音讀法（MS-D104）；單元測試釘住 `_round3_issue` 對另一組隨機值 0 誤拒。

**證據：** `tests/unit/test_password_policy_round4.py`（每一類都有產生的變體與隨機對照）、`tests/test_round4_live.py`（真實 PostgreSQL、正式模式：Q9-1、Q9-3 六種狀態、Q9-4 六種狀態、Q9-5 兩種順序、Q9-6、R9-5 六種字元 × 三個端點）。每個修正都做了反向對照（拿掉修正時對應測試失敗，沒有 commit），第二、三輪的反向對照也重跑。缺陷登記 MS-D91～D107。

**改變的既有斷言（都變嚴格，理由寫在 commit 說明）：** 外洩清單規則先執行，現在去掉分隔符也查得到 `System-Admin-2026`、`Hello-World-2026!` 這類值，所以拒絕原因可能是 `breached`；原本檢查原因的測試（round2 兩處、round3 一處、兩個 live 測試）改為接受兩種原因，並直接斷言原本要證明的性質（已知字規則、組合估計低於 10^12）。DATABASE_URL 兩種寫法值不同時，原本依順序選一個，現在一律拒絕、兩個 URL 都不用。被拒的啟動不再替換種子管理員的範例密碼（Q9-6），測試改為斷言被拒的啟動沒有寫入、下一次未被拒的啟動才替換。種子管理員的 log 不再說「已在 production 變更」。

**仍然保留的限制：** 組合估計是模型。產品名＋型號（MS-D100）、較少見的姓氏或名字加日期（MS-D101）、兩個非英文字加年份、手機號加字、其他鍵盤配置（MS-D102）都在 10^12 上下，加更多例子只會一直找到下一個；要結束這類爭議，需要 Owner 決定管理員密碼的客觀規則（最短長度或只收產生的密碼）。staging 寫入的憑證在 production 被信任（MS-D103，M1）。Unicode License v3 全文要在發佈前補進 repo（MS-D105）。

## 9. 第五輪（Owner 規則：管理員密碼至少 16 字元，起點 `abc7533`）

**Owner 決定（2026-12-18）：** 問「管理員密碼要改成至少 16 字元嗎？」，Owner 答「改好了，用 16 字元」。這是凍結驗收表 S1「預設或過弱的管理員密碼」的可量測規則（MS-D108）。驗收表本身沒有改。

**RC-M　S1 沒有客觀標準。** 第一到第四輪都用估計判斷「過弱」，每一輪審核都能在 10^12 附近再找到一類值（MS-D100～D102）；第四輪留下掛勾 `config.role_password_issue` 等 Owner 決定。修正：掛勾加上規則：角色是 ADMIN（任何寫法，與 `app.core.rbac` 同一個正規化）且少於 16 個字元，拒絕，原因 `admin_min_length`。這條規則加在所有既有規則之後，不取代估計、清單或來源檢查。`PASSWORD_POLICY_VERSION` 改為 5。

**字元怎麼算（`config.password_character_count`）：** 只算 bcrypt 用的前 72 個位元組；先做與其他規則相同的對應（`canonical_secret` 用的：去掉 Cf 格式字元與 SASLprep 對應為空的字元）；再分別做 NFC 與 NFKC，取較少的 Unicode 碼位數，不算組合記號（Mn、Me）與格式字元（Cf）。委託說「與政策相同的 NFC 正規化」，實際上政策用的是 NFKC（加 SASLprep 對應）；只用 NFKC 時，一個連字（例如 `ﬃ`）會變成 3 個字母而湊到 16，所以取兩種正規化中較少的。零寬字元、變體選擇符、不會合成的組合記號都不算。中文字、全形字、emoji 各算 1；`é` 先組合或分開寫都算 1。代價：泰文、印地文等以組合記號寫母音的文字要打得更長。

**每個 ADMIN 憑證生效的地方：**

| 地方 | 行為 | 測試 |
|---|---|---|
| 正式啟動的 `DEFAULT_ADMIN_PASSWORD` | 設定檢查以 ADMIN 角色執行；少於 16 字元拒絕啟動、結束碼 1、無 traceback、不印值 | unit `test_default_admin_password_of_fifteen_characters_*`；live 5 種（ASCII 15、多位元組 15、零寬字元補到 16、組合記號補到 16、NFKC 連字 16）結束碼 1；16 字元啟動並記錄 |
| `POST /users` 建立 ADMIN | 422 `admin_min_length`，不建帳號；` admin `、`admin` 同樣 | live `test_creating_an_admin_needs_sixteen_characters_*` |
| `PATCH /users/{id}` 改 ADMIN 密碼 | 422 `admin_min_length`，舊密碼仍有效 | live `test_an_admin_password_change_*` |
| `PATCH /users/{id}` 改角色為 ADMIN | 正式類環境：同一請求要帶新密碼（以 ADMIN 檢查），或目前的密碼有有效的證明；否則 422 `admin_rule_not_verified`，角色與 credential_version 都不變。選「拒絕」而不是「先改再要求重設」：帳號一刻都不會以可能太短的密碼持有 ADMIN | unit `test_a_role_change_to_admin_*`；live `test_a_role_change_to_admin_needs_*` |
| `python -m app.cli reset-password` | 以帳號角色檢查，所有環境（開發設定也拒絕），結束碼 1、不印值 | live（正式與開發設定） |
| 正式登入既有 ADMIN | 不到 16 字元：403 `AUTH_PASSWORD_CHANGE_REQUIRED`，稽核原因 `admin_min_length`，無 token | live `test_an_existing_admin_with_a_shorter_password_*` |
| 正式環境每個請求 | 沒有有效證明的 ADMIN 回 401，包括規則之前簽的 token | live `test_every_request_of_an_admin_without_a_verified_password_is_refused` |
| 正式啟動 | 列出沒有有效證明的 ADMIN（最多 20 個），與來源清單同樣格式 | unit、live |

**每個請求怎麼檢查（RC-N　hash 看不出長度）：** 伺服器只存 bcrypt hash，請求時沒有明文。第四輪的來源檢查能在每個請求執行，是因為來源寫在資料列上；長度也要同樣處理。新 migration `b5e7d2c4a961`（沒有改任何舊 migration）加 `users.admin_rule_attestation`：在有明文、且確認符合 16 字元規則時（建立、改密碼、註冊、CLI、種子管理員、正式登入），寫入以 `JWT_SECRET_KEY` 衍生的金鑰對目前 hash 做的 HMAC-SHA256。它只對那個 hash 有效：其他路徑改了 `password_hash`（包括 SQL），值就不符；mapper event 在 `password_hash` 改變而同一次 flush 沒有新值時清空它；沒有金鑰寫不出有效值，複製別的帳號的值也無效。`get_current_user` 在正式類環境對 ADMIN 每個請求比對，不符回 401。任何角色的密碼符合規則都會記錄，所以之後升為 ADMIN 不必重設。代價（MS-D109）：換 `JWT_SECRET_KEY` 後每個 ADMIN 要重新登入一次（token 本來也會全部失效）；升級後每個 ADMIN 都要重新登入一次，不到 16 字元的用 CLI 或由其他管理員重設。

**量測（固定種子；第四輪的審核者題庫原樣重跑，帳號 email 與名稱同第四輪；`m0-rootcause-impl-raw/round5/weakset-admin-before.txt`、`-after.txt`）：**

| 題庫 | 第五輪前（`abc7533`），任何角色 | 第五輪後，其他角色 | 第五輪後，ADMIN |
|---|---|---|---|
| 審核者 Q 題庫 4,322 | 185 | 185 | 167 |
| 審核者 R battery1 121 | 9 | 9 | 5 |
| 審核者 R battery2 36 | 2 | 2 | 0 |
| 審核者在 E2E 用的 13 個值 | 1 | 1 | 0 |
| 審核者 R 拼音 600、外洩值加分隔符 1,000 | 0 | 0 | 0 |
| MS-D101 姓名題庫 900（600＋300） | 77 | 77 | 69 |
| 對照：隨機 12、14 字元 2,000 | 1,949 | 1,949 | 0（預期：少於 16） |
| 對照：隨機 16、20 字元 2,000 | 2,000 | 2,000 | 2,000 |
| 對照：隨機英數 16 字元 500 | 468 | 468 | 468 |

ADMIN 仍被接受的 241 個都是 16～27 字元（產品型號 16、姓名 69、兩個非英文字加年份 117、手機號加字 34、其他鍵盤配置 4、拼音 1）。16 字元規則擋下的是少於 16 字元的 33 個。**長度規則讓 S1 有了可量測、每條路徑都有測試的標準，但不讓這些題庫歸零**：MS-D100～D102 對 ADMIN 只標「少於 16 字元的部分已修」，16 字元以上的殘留照實保留（是否另加規則待 Owner 確認，建議 M1）；其他角色沒有新規則，數字不變，phase M1。隨機 16 字元以上的值沒有多一個被拒。

**證據：** `tests/unit/test_admin_password_rule_round5.py`（15／16 邊界各 150 個產生的值、12～15 每種長度、16 字元以上的弱值仍被其他規則拒絕、200 個產生的常見字組合、多位元組、零寬與組合記號補長、NFKC 展開、bcrypt 截斷、證明綁定 hash 與金鑰、改角色、啟動清單）、`tests/test_round5_live.py`（真實 PostgreSQL、正式模式，上表每一列）。反向對照 23 個，除第 20、21 個外各自讓對應測試失敗；第 20、21 個（只拿掉種子建立或只拿掉種子設定的記錄）因另一處仍會記錄而單獨不失敗，兩處一起拿掉（第 23 個）時失敗。第二、三、四輪的反向對照也重跑。正式模式容器（同一個 `requirements.lock` 的映像疊上這次的程式碼）也驗證：四種少於 16 字元的 `DEFAULT_ADMIN_PASSWORD` 結束碼 1、無 traceback、不印值；16 字元可啟動；`POST /users` 15 字元 ADMIN 422；既有 15 字元 ADMIN 登入 403 並列在啟動清單；容器內 CLI 15 字元結束碼 1、20 字元重設後登入 200。紀錄見第五輪（`m0-rootcause-impl-raw/round5/`）。

**改變的既有斷言（都變嚴格，或是新的 head revision 值）：** `test_config_security.py` 有 5 個 12 字元、1 個 14 字元的值原本被接受為 `DEFAULT_ADMIN_PASSWORD`，現在依規則拒絕（`admin_min_length`）；它們對其他角色的原本邊界移到新測試 `test_the_earlier_twelve_character_boundary_values_stay_accepted_for_other_roles` 保留。head revision 改為 `b5e7d2c4a961`（`test_startup_round3.py`、`test_round3_live.py`、`test_credential_lifecycle_live.py`），原本對 `8c3f5a1e9d27` 上一版的斷言保留。沒有測試資料用到少於 16 字元的 ADMIN 密碼（共用的強密碼 27 字元、範例 19 字元），所以沒有改測試資料的值。

## 10. 第六輪（第 10 輪審核 S、T 之後，起點 `fcb84c4`）

第 10 輪（審核者 S、T）的發現：一個碼位被算成 2～3 個字元，12～15 個字元的 ADMIN 密碼在每條路徑都被接受（T10-1，Medium，S1 依嚴格讀法 FAIL）；看不見的填充字元與行／段落分隔符被算進長度，公開範例值中間插入 3 個 U+3164 可以當 `DEFAULT_ADMIN_PASSWORD`（T10-2、S10-2）；計數依 Python 的 Unicode 版本而不同，未指派與私用區字元可以用在密碼（T10-3）；「字元」的定義沒寫明（T10-4）；第五輪引入的回歸：與重設密碼重疊的舊密碼登入拿到重設之後仍有效的 token（S10-1）；並行的改角色與改密碼可以在資料庫留下 12 字元密碼的 ADMIN（S10-3，每請求檢查擋住，未生效）；三個沒有測試擋住的變異（S10-4 的 M8、T10-5 的 T-M07、T-M24）。登記為 MS-D110～D117。

**RC-O　算的是轉換後的字串，不是使用者打的字。** 第五輪對 NFC 與 NFKC 兩種轉換後的字串數碼位，扣掉 Mn、Me、Cf。轉換可以產生比原文更多的單位：U+1D15E～U+1D164、U+1D1BB～U+1D1C0（音樂符號，composition exclusion）在 NFC 就分解成基本字＋一兩個 Mc 間距記號，兩種轉換都一樣，取較少也沒用；一個打出來的字被算成 2 或 3。而「不算的字」是用一般類別的黑名單（Mn、Me、Cf 加 SASLprep 清單）列的，類別是 Lo、So、Zs、Zl、Zp 但看不見的字（Hangul filler、Braille 空白、各種空白、分隔符）都算（T10-2、S10-2）。修正：新模組 `app/core/password_characters.py` 定義「字元」，`config.password_character_count` 只呼叫它：

1. 不算：Default_Ignorable_Code_Point 全部（從 Unicode 15.1 DerivedCoreProperties 釘成範圍表，不依執行中的 Python）、所有 Cf、SASLprep「對應為空」清單（包括類別 Pd 的 U+1806）、White_Space 全部（包括一般空格）、Zs／Zl／Zp、Braille 空白 U+2800 與音樂的空符頭 U+1D159。
2. 其餘以 UAX #29 的 extended grapheme cluster 計算，但凡是較簡單的規則只會算得更少的地方都取較少：Mn、Mc、Me 與其他 Grapheme_Extend／SpacingMark 字元不自成一個字；可組成一個音節的韓文字母算 1；兩個區域指示字元（國旗）算 1；零寬連接符之後的字與前一個字算 1 個（emoji ZWJ 序列，例如一家人，算 1；字母之間的連接符也讓兩個字母算 1，比 UAX #29 嚴；前面沒有字的連接符不連接任何字）；virama 之後的字母與前一個字算 1 個（印度文字的連字，所有有 virama 的文字，不只 UAX #29 GB9c 的 6 種）；Prepend 字元與後一個字算 1 個。
3. 原文、NFC、NFKC 三種寫法各算一次取最少，而且不超過原文本身算得到的碼位數。所以任何正規化都不會多出一個字，NFKC 會展開的相容字元（連字、`ﷺ`）算 1。
4. 只算 bcrypt 用的前 72 個位元組（與第五輪相同）。

例：`a`、`é`（一個或兩個碼位）、`管`、全形字、一個 emoji、一面國旗、帶膚色的 emoji、一家人的 ZWJ 序列、keycap `1`＋U+FE0F＋U+20E3、天城文 `कि` 與連字 `क्ष` 各算 1；空格、U+3164、U+200B 算 0；`U+1D164` 算 1（第五輪 3）。T10-4 的回答：Owner 說的「16 字元」照這個定義，是畫面上看到的字數，用最保守的數法。代價：泰文、印地文等以記號寫母音的文字，同樣的字要打得更長；連接符夾在字母之間的密碼也算得更少。

**RC-P　字元的性質來自執行中的 Python。** 一般類別、正規化、組合類別都讀 `unicodedata`，支援矩陣的三個 Python 分別是 Unicode 14.0、15.0、15.1；一個在 3.11 未指派、在 3.13 是 Mn 的碼位，在 3.11 算 1、在 3.13 算 0（T10-3）。修正：所有角色的密碼都不能含未指派的碼位（Cn，含 noncharacter）、私用區字元（Co）或 Unicode 14.0 之後才指派的碼位（15.0 與 15.1 新增的 5,116 個，以範圍表釘住），請求回 422（請求 schema，與控制字元同一處，回應不含值）、設定檢查與 CLI 拒絕（`invalid_characters`）。剩下的字在三個版本中，這裡用到的每個性質都相同；Unicode 的穩定政策保證已指派字元的正規化不變。測試 `test_every_code_point_is_classified_and_normalised_the_same_on_every_supported_python` 對全部 1,112,064 個碼位計算這些性質與計數的 SHA-256，CI 的 3.11、3.12、3.13 各跑一次，三者必須等於同一個釘住的值（本機三個版本都算出 `f1e01db7…`）；換成其他 Unicode 版本的 Python（例如 3.14 的 16.0）時 `test_the_running_python_has_a_supported_unicode_database` 會失敗，要重新檢查再更新。選擇對所有角色拒絕而不只 ADMIN：沒有鍵盤會打出這些字，私用區字元在不同系統顯示不同，拒絕的代價幾乎為零；既有帳號的密碼若含這類字元，登入回 422，要用 CLI 或由管理員重設。

**RC-Q　「讀到的憑證」與「寫入的結果」不在同一個交易邊界。** 第五輪登入在驗證舊密碼之後用 ORM 寫證明並 commit，再讀 `credential_version` 簽 token；commit 之後讀到的是資料庫最新值，所以並行的重設密碼先 commit 時，舊密碼的 token 帶著重設之後的版本（S10-1，只影響沒有有效證明的帳號，ADMIN 因證明綁 hash 而 401）。`PATCH /users/{id}` 與 CLI 讀帳號時沒有鎖，兩個請求各自以舊狀態檢查（S10-3）。修正：

- 登入：token 用與驗證過的 hash 在同一個 SELECT 讀到的 `credential_version` 與角色；證明以 `UPDATE … WHERE id = … AND password_hash = <驗證過的 hash>` 寫入，與重設重疊時這個 UPDATE 等重設 commit 後不符合任何列，登入回 401（`AUTH_INVALID_CREDENTIALS`），不發 token。
- `PATCH /users/{id}`：`SELECT … FOR UPDATE`（並取代 session 中已有的同一列），同一帳號的兩個更新一前一後執行，後者看到前者的結果；另外在寫入前檢查結果本身（改了角色或密碼的帳號不會留下沒有有效證明的 ADMIN，否則整個請求回滾、422 `admin_rule_not_verified`）。CLI `reset-password` 也 `FOR UPDATE`。不用資料庫 CHECK：證明是 HMAC，資料庫算不出來；鎖住列就讓檢查與寫入在同一個交易裡。沒有新 migration。
- 證明版本改為 2（`ADMIN_RULE_ATTESTATION_VERSION`）：第五輪寫的證明可能屬於被多算的 12～15 字元密碼，所以不再有效，升級後每個 ADMIN 要重新登入一次（種子管理員在正式啟動時重新記錄）；`PASSWORD_POLICY_VERSION` 改為 6。

**測試缺口（S10-4、T10-5）：** M8（證明改用 `len(password) >= 16`）、T-M07（不先去掉 SASLprep 清單，U+1806 被算）、T-M24（種子設定時不記錄）現在各有測試會失敗。

**量測（審核者 T 的題庫原樣重跑，`m0-rootcause-impl-raw/round6/`）：**

| 題庫 | 第六輪前（`fcb84c4`，T 的結果） | 第六輪後 |
|---|---|---|
| T 的邊界值 210,557 個：ADMIN 接受且少於 16 碼位 | 7,511 | 0 |
| 同上：ADMIN 接受且字形群（`regex` 的 `\X`）或可見字少於 16 | 89,436 | 0 |
| 同上：新計數大於字形群、可見字或碼位數的值 | — | 0 |
| T 的「只被 16 字元規則擋下的弱值（12～15 字元）加一個字」7,176 組：ADMIN 接受且少於 16 字元（第六輪的計數） | 2,032（另有 44 個是 15 個字加一個音樂符號＝16 字元） | 0（仍被接受的 42 個都是 15 個字加一個音樂符號＝16 字元，另 2 個現在以 `breached` 拒絕） |

ADMIN 新拒絕的 105,153 個邊界值：`admin_min_length` 90,631（填充字元、空白、間距記號、膚色修飾符、國旗、ZWJ 序列、音樂符號不再補長度）、`invalid_characters` 14,463（私用區、noncharacter、未指派字元）、59 個去掉填充字元後被其他規則認出（`guessable` 49、`common_word` 8、`common_words` 2）；新接受 0 個。在 Python 3.11 跑（計數所用的每個字元性質在 3.11、3.12、3.13 相同，見 RC-P 的摘要測試）。

**證據：** `tests/unit/test_password_characters_round6.py`（每個碼位最多算 1、計數不超過原文碼位、全部碼位的版本摘要、每種空白與看不見的字、文件寫的每個例子、Cn／Co／14.0 之後的碼位對每個角色拒絕、M8、U+1806、第五輪證明失效）、`tests/test_round6_live.py`（真實 PostgreSQL、正式模式：正式啟動四種、API 與 CLI、登入與重設重疊三種角色、`PATCH` 改角色與改密碼並行、CLI 改密碼與 `PATCH` 改角色並行、升級後種子管理員重新記錄）。並行測試是確定性的：先用一個開著的交易鎖住列，等請求在鎖上等待後才放開。反向對照（沒有 commit，每次還原）：第六輪 21 個，17 個各自讓對應測試失敗；4 個單獨不失敗，都是刻意的重疊：兩個計數上限（原文的碼位數、原文的字形群；正規化後的字形群已經不會多算，與「間距記號自成一字」一起改壞時 17 個測試失敗）、`PATCH` 寫入前的結果檢查（列鎖已讓第二個請求看到第一個的結果；與第五輪「改角色時忽略證明」一起改壞時失敗）、token 用驗證時讀到的版本（列鎖與條件 UPDATE 已讓重疊的登入拿不到 token；commit 之後到讀版本之間的時間窗沒有確定性的測試，照實記錄）。第五輪 22 個重跑：結果與第五輪相同，除了第 9 個（改角色時忽略證明）現在單獨不失敗，因為新的結果檢查也會拒絕；第 20、21 個與第五輪相同單獨不失敗，兩處一起拿掉時失敗（紀錄：第六輪 `m0-rootcause-impl-raw/round6/`）。

**改變的既有斷言（變嚴格）：** `tests/unit/test_admin_password_rule_round5.py` 的參數 `("\u3000", 1)` 改為 `("\u3000", 0)`：全形空格以前算 1，所以 15 個字加 4 個全形空格被接受；現在空白不算，同一個值被拒（`admin_min_length`）。斷言本身不變，只是預期從「接受」變成「拒絕」。

## 11. 第七輪（第 11 輪審核 U、V 之後，起點 `9f7f143`）

第 11 輪（審核者 U、V）沒有找到 16 字元規則的繞過，也沒有新的 Critical／High。新發現：數字類字元讓強度檢查丟例外、強密碼被誤拒（U11-1）；token 版本那一行沒有測試保護（V11-1、U11-2）；存的 hash 不是 bcrypt 時登入回 500（U11-3）；其餘是量測補充與觀察（U11-4、U11-5、V11-2～V11-5）。登記為 MS-D118～D126。16 字元規則與 MS-D100～D102 的處置沒有改。

**RC-R　同一個字串用兩套字元類別判斷。** `password_composition.py` 用正規表示式切段（`\d` 只含十進位數字，其他數字類字元落在字母段），再用 `str.isdigit()` 決定段的種類；128 個 `isdigit()` 為真但不是十進位數字的字元（U+2783 等）讓字母段被當成數字段，`int()` 丟 ValueError，密碼以 `check_failed` 被拒（fail closed，沒有放行）。修正：每個字元只判斷一次類別（十進位數字、字母、其他），切段與種類都用它，`int()` 只會拿到十進位數字；非十進位的數字類字元當符號，旁邊的字母照原本的字讀。新舊比較 24,000 個含數字類字元的值：只有 `check_failed` 變成接受（59 個），其他決定沒有改變。MS-D86 的模糊測試加入每一個數字類字元（Nd、Nl、No 與其他有數值的字元）。

**RC-Q 的測試缺口（V11-1、U11-2）。** 第六輪說「commit 之後到讀版本之間的時間窗沒有確定性的測試」。現在有：測試專用入口 `tests/login_barrier_app.py`（只有 live 測試以 uvicorn 啟動它，應用程式不會載入）在登入驗證 hash 之後、或寫完證明 commit 之後，以另一條連線 commit 重設密碼，然後才讓登入簽 token。token 帶的必須是重設前的版本，`GET /me` 必須 401。把程式改成簽 token 前再讀一次版本，6 個案例全部失敗。程式沒有改。

**RC-S　登入假設存的 hash 一定是本程式寫的。** 資料庫可以被 SQL 直接寫入；passlib 對不認得或不完整的 hash 丟例外，登入沒有接住（啟動程式有接住）。修正：登入先問存的 hash 能不能驗證（缺少、不認得的格式、格式壞掉，包括只有鹽的 bcrypt），不能就回與密碼錯誤相同的 401、寫稽核、log 一行說明，不發 token、沒有 traceback。

**存活變異的判斷（V11-2）：** 第六輪變異中「拿掉釘住的 White_Space 清單」、「拿掉 Zs／Zl／Zp 類別判斷」、「拿掉不超過原文碼位數的上限」是等價變異，「`PATCH` 結果檢查改成什麼都不做」是刻意與列鎖重疊；兩兩一起改壞時測試失敗。下一輪不必重複判斷。

**反向對照（沒有 commit，每次在複本還原）：** ① 舊的切段 → U11-1 的 5 個新測試失敗；② 簽 token 前再讀版本 → 6 個失敗（另做一次拿掉版本斷言、只看 `/me`：仍 6 個失敗）；③ 原本的登入 → U11-3 的 2 個 live 測試失敗（500）。紀錄在第七輪的工作筆記。

**改變的既有測試：** `tests/unit/test_password_policy_round3.py` 只新增測試與 import，沒有改既有斷言。`tests/test_round5_live.py::test_default_admin_password_below_sixteen_characters_stops_the_production_start`：隨機值截成 11 或 13 個字後偶爾少一種字元類別，前提斷言（其他規則都接受）失敗（CI 第一次跑 py3.13／pg17 遇到；本機量測每種約 0.3%）；改為重抽到其他規則都接受為止，與第六輪對自己的 live 值的做法相同，斷言不變。
