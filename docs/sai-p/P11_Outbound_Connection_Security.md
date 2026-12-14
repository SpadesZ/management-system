# SAI-MS 附錄 P 第 P11 節：出站連線安全契約（SSRF 與出口控制）

- 版本：隨 `SAI-MS v1.2.0-rc.1` 提議（FINAL_ACTIVATION_CANDIDATE，**未啟用**）。屬附錄 P 的一部分（入口 `docs/SAI_Product_Experience_and_Engineering.md`），啟用後為 NORMATIVE，優先序與 `docs/SAI.md` 第 0 節相同。
- 來源：第 4 輪獨立審核 MS-R4 的 F4-1（SSRF 防護沒有定義）與 Chief Auditor 2026-12-13 整合審查第 2 節（統一出站連線安全契約）。
- 需求 ID：`MS-BE-034`～`MS-BE-044`（本節第 4 節需求表）。出站路徑 ID `OB-P01`～`OB-P11`、攻擊向量 ID `OB-V01`～`OB-V24`、對抗測試 ID `OB-T01`～`OB-T17` 都在本檔定義。
- 外部參考：**OWASP SSRF Prevention Cheat Sheet**。本節只引用它的名稱與以下原則，沒有逐字引用：(1) 能只連到已知、可信目的地時，用允許清單（allowlist），不用拒絕清單比對字串；(2) 必須連到使用者指定的目的地時，在應用層驗證輸入（協定、主機、IP），並把解析後的 IP 與私有、迴環、連結本地等網段比對；(3) 注意 DNS rebinding 與「驗證時」和「連線時」不一致（TOCTOU）；(4) 停用或嚴格處理重新導向；(5) 不只靠應用層：在網路層限制出口，封鎖雲端中繼資料服務；(6) 不把內部回應原樣回給使用者。
- 本節是規格，不是實作；`b1037cb` 的現況寫在第 3 節，是差距，不是完成。

## 1. 名詞

| 名詞 | 定義 |
| --- | --- |
| 出站路徑 | 系統主動對外發起的一類網路請求，由「誰觸發、目的地由誰決定、帶什麼憑證」定義。每一條都登記在第 3 節，ID `OB-Pnn`。 |
| 受控出站元件 | 應用程式內唯一允許發起出站請求的元件（MS-BE-034）。程式其他地方不得直接使用 HTTP 程式庫、socket 或第三方 SDK 自帶的連線。 |
| 出口代理 | 部署在網路層、所有出站流量都必須經過的代理（MS-BE-040）。它自己解析 DNS、再驗證一次 IP 規則，並只連到驗證過的 IP。 |
| 目的地類別 | 每個目的地屬於下列其中一類，決定由誰授權（MS-BE-035）。 |
| `PLATFORM_OFFICIAL` | 平台登記的官方供應商與服務端點（例：`api.openai.com`、`api.anthropic.com`、`generativelanguage.googleapis.com`、`openrouter.ai`、雲端帳單 API）。清單在版本庫，由平台營運以雙人覆核變更。 |
| `DEPLOYMENT_PRIVATE` | 部署層級授權的私有目的地（企業私網模型、本機模型、客戶內部 LLM 閘道）。只能由部署擁有者在部署設定中登記（SaaS：平台營運；客戶自架：客戶的部署管理員，不是應用程式內的租戶管理員畫面），綁定一個租戶與一條隔離連線（MS-BE-042）。 |
| `TENANT_PUBLIC` | 租戶管理員在畫面或 API 自行填寫的公開網際網路端點（webhook、OIDC issuer、自訂 OpenAI 相容端點、用量來源的自訂網址）。只能是 https、DNS 名稱、解析結果全部是全球可路由單播位址。 |
| `PLATFORM_INFRA` | 平台自己的基礎設施 API（KMS、物件儲存、雲端身分）。使用平台工作負載身分，**不經**租戶可影響的出站路徑，也不接受任何租戶輸入的網址。 |
| 平台憑證 | 平台持有、不屬任何租戶的憑證（例：Ask FinOps 平台模型金鑰、平台 OIDC client secret、雲端工作負載身分、出口代理的 mTLS 憑證）。 |
| 租戶憑證 | 某一租戶的憑證（例：該租戶的供應商 API key、用量讀取金鑰、webhook 簽章密鑰、OIDC client secret）。 |

## 2. 威脅與嚴重度

判定規則（Chief Auditor 2026-12-13）：**只要可能造成跨租戶存取，或洩漏基礎設施憑證，就標 High**。

| # | 威脅 | 典型路徑 | 後果 | 嚴重度 |
| --- | --- | --- | --- | --- |
| 1 | 讀雲端中繼資料服務 | 租戶把 webhook／OIDC issuer／自訂端點設成 `169.254.169.254` 或解析到它的網域 | 取得執行個體角色的臨時憑證 → 讀所有租戶的資料庫與備份 | High（基礎設施憑證外洩、跨租戶） |
| 2 | 打內部服務 | 目的地是 `postgres:5432`、`redis:6379`、`backend:8000`、Kubernetes API、Docker API | 讀寫快取中的 session、繞過 RLS 的維運端點 | High（跨租戶） |
| 3 | 碰到其他租戶的私網資源 | 租戶 B 填入租戶 A 的企業私網模型位址；共用出口能路由到 A 的私網 | 用 B 的身分讀 A 的內部服務 | High（跨租戶） |
| 4 | 平台或他租戶憑證送到攻擊者主機 | 出站元件把平台金鑰或另一租戶的金鑰附在送往租戶自訂網址的請求 | 憑證外洩 | High |
| 5 | DNS rebinding 與驗證到連線之間的競態 | 驗證時解析為公開 IP，連線時解析為內部 IP | 繞過第 1～3 項的檢查 | High（繞過防護） |
| 6 | 重新導向到內部位址 | 公開端點回 302 到 `http://169.254.169.254/` | 同第 1 項 | High |
| 7 | 位址寫法混淆 | `2130706433`、`0177.0.0.1`、`[::ffff:127.0.0.1]`、`https://good@169.254.169.254` | 繞過字串比對 | High（繞過防護） |
| 8 | 盲探測與連接埠掃描 | 大量測試不同主機與埠，用錯誤訊息或回應時間判斷 | 內網拓撲外洩 | Medium |
| 9 | 內部回應外洩 | 把對方回應本文放進錯誤訊息給租戶 | 內部資料外洩 | Medium（若含憑證則 High） |
| 10 | 資源耗盡 | 超大回應、慢速回應、無限重新導向 | 吵鬧鄰居、服務中斷 | Medium |

MS-R4 的 F4-1 原評 Medium。依上表第 1～7 項，若照 MS-R4 前的規格實作，租戶可設定的網址（webhook、資料來源、OIDC issuer、自訂端點）可以造成基礎設施憑證外洩與跨租戶存取，所以本版把這個**規格缺陷重新判定為 High**，以本節 MS-BE-034～044 修正。`b1037cb` 現況沒有租戶可設定的出站網址（第 3 節），目前程式的可利用性較低，但不影響規格缺陷的判定。

## 3. 出站路徑登記與現況（`b1037cb`）

現況由讀 `/home/claude/management-system`（`b1037cb618e92fc8c717b6697360a41a5766018e`）程式核對（2026-12-14）：`grep -rnE "httpx|requests\.|aiohttp|urllib|urlopen|AsyncClient|smtplib|socket\." backend/app` 只找到下列三個檔案有出站呼叫；沒有 webhook、OIDC、SMTP 或用量收集器的程式；`httpx` 版本 0.28.1（`backend/requirements.lock:446`），預設不跟隨重新導向、預設讀取 `HTTP(S)_PROXY` 環境變數（`trust_env`）。

| 路徑 | 名稱 | 觸發者 | 目的地由誰決定 | 目的地類別 | 帶的憑證 | Phase | 現況（`b1037cb`） | 現況防護 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| OB-P01 | Gateway 供應商 adapter | 持虛擬金鑰的使用者或服務帳號 | 平台（`providers.base_url`） | `PLATFORM_OFFICIAL` | 租戶的供應商 API key | M1（契約）／M3（真實供應商） | 有：`backend/app/services/gateway_provider.py:38`（`httpx.AsyncClient`）、`:76-85`（端點 = `provider_base_url` + `/chat/completions`）；`providers.base_url` 只由種子寫入（`backend/app/db/seed.py:132-141`），沒有 API 可改；`gateway_mock_provider` 預設 true（`backend/app/core/config.py:113`） | 部分：目的地不受租戶控制；逾時有設定。無主機或 IP 驗證、無出口控制、`trust_env` 未關 |
| OB-P02 | Ask FinOps 助理模型呼叫 | 任何登入者（`api/routers/assistant.py:40-41`） | 部署（環境變數 `OPENROUTER_BASE_URL`、`OPENAI_BASE_URL`、`GOOGLE_GENAI_BASE_URL`） | `PLATFORM_OFFICIAL`（自架指向私網時為 `DEPLOYMENT_PRIVATE`） | LLM 連線的金鑰（現況為單一公司） | M1b | 有：`backend/app/services/assistant.py:767-768`（OpenAI 相容）、`:794-811`（Google，**金鑰放在 query 參數** `params={"key": api_key}`）、`:912`、`:924`（環境變數預設值） | 無：環境變數可指向任何位址；金鑰出現在網址中，可能被代理或日誌記錄 |
| OB-P03 | LLM 連線測試與模型清單（現況 LAVA 設定頁） | 現況任何登入者（`api/routers/lava.py:706-711` `fetch-models`、`:765-770` `test` 只要求 `CurrentUserDep`） | 部署（同上環境變數） | 同 OB-P02 | 請求內容帶入的任意金鑰 | M1b | 有：`backend/app/api/routers/lava.py:367-404`（GET `/models`）、`:455`、`:497`（同步 `httpx.post`；Google 金鑰同樣放 query） | 無：任何員工可觸發對外呼叫；無驗證、無出口控制 |
| OB-P04 | 租戶自訂 API 端點（自訂 OpenAI 相容供應商、EP-F2 測試連線的自訂端點） | ADMIN（`api_key.create`） | 租戶 | `TENANT_PUBLIC`；私網需改用 `DEPLOYMENT_PRIVATE` | 租戶憑證 | M1b | 無 | — |
| OB-P05 | Webhook 送出（MS-BE-007、EP-S2） | 系統事件（背景工作） | 租戶 | `TENANT_PUBLIC` | 租戶的 webhook 簽章密鑰（只用於 HMAC，不送出） | M3 | 無 | — |
| OB-P06 | 用量與帳單收集器（附錄 P 第 P1.9 節 D2 供應商用量拉取、D3 雲端帳單匯出；EP-K4） | 背景工作（排程同步）；ADMIN（EP-K4 測試） | 平台（官方用量 API）；自訂網址時租戶 | `PLATFORM_OFFICIAL`；自訂時 `TENANT_PUBLIC` | 租戶的唯讀用量金鑰 | M3 | 無（`backend/app/api/routers/ops.py:148` 對帳只用 mock 資料） | — |
| OB-P07 | 身分相關出站（OIDC discovery、JWKS、token、userinfo；SAML metadata 網址） | 登入流程、背景更新 JWKS | 租戶（S-023C 填 issuer 或 metadata 網址） | `TENANT_PUBLIC`；企業內部 IdP 為 `DEPLOYMENT_PRIVATE` | 租戶的 OIDC client secret | M1（OIDC）／M5（SAML） | 無（MS-BE-013 未實作；`backend/app/api/deps.py:19` 只有本機 JWT） | — |
| OB-P08 | 背景工作發起的出站（資料來源同步、webhook 重送、通知外送） | worker | 依該工作的上游路徑（OB-P05、P06、P10） | 依上游路徑 | 依上游路徑 | M2 起 | 無：`backend/app/worker.py:14-22` 只匯入資料庫、匯出、彙總、助理訊息清除，沒有出站 | — |
| OB-P09 | 本機與企業自架模型（Ollama、vLLM、企業內部 LLM 閘道） | 同 OB-P01／P02 | 部署擁有者 | `DEPLOYMENT_PRIVATE` | 租戶憑證或無 | M1（契約）／M3（企業私網連接器） | 部分：只能經部署環境變數把 OB-P02／P03 的 base URL 指向任意位址，沒有登記與隔離 | 無 |
| OB-P10 | 通知外部管道（email、Slack／Teams 等外部 webhook；S-057 M3、S-023D） | 系統事件 | 租戶（外部 webhook 網址）；平台（email 服務） | `TENANT_PUBLIC`；email 服務為 `PLATFORM_OFFICIAL` | 平台的 email 服務憑證（不得送往租戶網址） | M3 | 無 | — |
| OB-P11 | 平台基礎設施呼叫（KMS、物件儲存、雲端身分、狀態頁） | 平台元件 | 平台 | `PLATFORM_INFRA` | 平台工作負載身分 | M1（設計）／M5（正式環境） | 無（匯出寫本機磁碟 `backend/app/services/export_service.py`） | — |

不在本節範圍：瀏覽器端的連線（由 CSP `connect-src 'self'` 管，附錄 P 第 P5.2 節）；入站請求（SCIM、webhook 接收、Gateway）。

## 4. 需求

| ID | 優先 | Phase | 需求 | 現況（b1037cb） | 驗收：情境 → 期望 → 門檻 |
| --- | --- | --- | --- | --- | --- |
| MS-BE-034 | Must | M1 | 受控出站元件：所有出站請求只能經一個受控元件發出；它是唯一可以建立 HTTP client、socket 或第三方 SDK 連線的地方。第三方 SDK 必須注入受控元件提供的 transport（例：`http_client=`、`transport=`），不能注入時不得使用該 SDK。受控元件預設關閉 `trust_env`（不讀 `HTTP(S)_PROXY`、`.netrc`），只使用部署設定的出口代理。每個呼叫都必須帶出站路徑 ID（第 3 節）與租戶 id，沒有就拒絕。 | 無（直接使用 `httpx`：`services/gateway_provider.py:38`、`:85`；`services/assistant.py:767`、`:810`；`api/routers/lava.py:368`、`:385`、`:404`、`:455`、`:497`） | auto（OB-T16）：CI 靜態掃描應用程式碼 → 受控元件以外 import `httpx`、`requests`、`aiohttp`、`urllib.request`、`socket`、`smtplib` 或建立 SDK client 未注入 transport → 0 處；故意加 1 處 → CI 失敗 → 100%；auto：呼叫受控元件不帶路徑 ID 或租戶 id → 拒絕且出口 0 次 → 100% |
| MS-BE-035 | Must | M1 | 目的地授權（允許清單模型）：每條出站路徑在登記表宣告可接受的目的地類別（第 1 節）；受控元件只連到該路徑允許類別內、且已授權的目的地：`PLATFORM_OFFICIAL` 必須在版本庫的官方清單（主機＋埠＋路徑前綴）；`DEPLOYMENT_PRIVATE` 必須在部署層級登記且綁定本租戶（MS-BE-042）；`TENANT_PUBLIC` 必須通過 MS-BE-036～038、041 的全部規則。沒有登記的目的地一律拒絕（預設拒絕）。官方清單的變更經平台雙人覆核並寫稽核。 | 無 | auto（OB-T01～OB-T11）：每條路徑 × 第 6 節適用的向量 → 被拒（第 5 節錯誤碼），出口代理與網路測試接收端收到的連線 0 次 → 100%；auto：把官方清單外的主機寫進 `providers.base_url` 或部署環境變數 → 啟動檢查拒絕（非 0 結束碼）→ 100% |
| MS-BE-036 | Must | M1 | 位址與主機驗證，依第 5.2 節：只用一個嚴格的 URL 解析器，解析一次，同一組結果交給連線（不重新解析字串）；拒絕非標準 IPv4 寫法（十進位整數、八進位、十六進位、省略位、前導零）、IPv6 zone id、URL 中的 userinfo、反斜線、控制字元、主機中的百分比編碼；IDN 先轉 punycode 再驗；`TENANT_PUBLIC` 不接受 IP 字面值；解析出的每一個 IPv4 與 IPv6 位址（含 IPv4-mapped、NAT64、6to4 內嵌的 IPv4）都依第 5.2 節拒絕網段比對，**任一個**落在拒絕網段就整個拒絕。 | 無 | auto（OB-T01、OB-T02、OB-T03、OB-T04、OB-T10、OB-T11）：第 6 節 OB-V01～OB-V11、OB-V17、OB-V18、OB-V21、OB-V23 全部 → 422 `OUTBOUND_DESTINATION_NOT_ALLOWED`（或該路徑的別名），出口 0 次 → 100%；auto：拒絕網段表的每一列各取網段首、尾與 1 個中間位址 → 全部拒絕 → 100% |
| MS-BE-037 | Must | M1 | DNS 解析與連線當下強制，依第 5.3 節：只用平台解析器（不用租戶可控的解析器）；一次解析取得全部 A／AAAA，全部通過才允許；連線時直接連到已驗證的 IP（釘選），TLS 的 SNI 與憑證驗證仍用原主機名稱；同一個請求內不再解析；重試與每一次重新導向都重新做完整驗證。正式環境由出口代理執行最終的「解析 → 驗證 → 連線」（代理只連到它自己驗證過的 IP），應用層檢查是第一層、不是唯一一層。 | 無 | auto（OB-T05、OB-T06）：測試解析器讓同一名稱第 1 次回公開 IP、第 2 次回 `10.0.0.5`／`169.254.169.254`（TTL 0，交替 1,000 次）→ 連到內部位址 0 次 → 100%；auto：名稱同時有 1 個公開與 1 個私有 A 記錄 → 拒絕 → 100%；auto：AAAA 回 `::ffff:10.0.0.1` → 拒絕 → 100% |
| MS-BE-038 | Must | M1 | 重新導向：受控元件預設**不跟隨**；`TENANT_PUBLIC` 與 `DEPLOYMENT_PRIVATE` 路徑永遠不跟隨，3xx 視為失敗（`OUTBOUND_REDIRECT_NOT_ALLOWED`）；只有登記表中明確標記的 `PLATFORM_OFFICIAL` 路徑可跟隨，最多 3 跳，每一跳都重做 MS-BE-035～037、041 的完整驗證（協定只能 https、目的地仍須在官方清單），跨來源的一跳移除 `Authorization`、`Cookie` 與所有憑證標頭。 | 部分（`httpx` 0.28.1 預設不跟隨，程式沒有明文設定，換程式庫或版本就可能改變） | auto（OB-T07）：公開測試端點回 302 到 `http://169.254.169.254/`、`https://internal.test/`、另一個公開主機 → 租戶路徑 3 種都拒絕且第二跳出口 0 次；官方路徑第 4 跳 → 拒絕；跨來源跳的請求不含 `Authorization` → 100% |
| MS-BE-039 | Must | M1 | 憑證隔離，依第 5.4 節：每個憑證綁定一個來源（scheme＋host＋port）與一個租戶；受控元件只在請求來源**完全等於**綁定來源、且請求租戶 = 憑證租戶時附加；平台憑證永遠不附加到 `TENANT_PUBLIC` 或 `DEPLOYMENT_PRIVATE` 請求；租戶 A 的憑證不用於租戶 B 的請求；憑證不得放在網址（query、路徑、userinfo）中，Google 類供應商改用標頭；應用程式容器拿不到雲端執行個體角色（中繼資料服務在網路層封鎖，或要求 IMDSv2 且跳數上限 1），平台的雲端 API 呼叫走 `PLATFORM_INFRA` 的獨立工作負載身分。 | 無（Google 金鑰在 query：`services/assistant.py:811`、`api/routers/lava.py:497`；沒有綁定來源或租戶） | auto（OB-T12）：租戶 A 設 webhook 指向測試接收端 → 接收端收到的標頭中平台憑證、租戶 A 的供應商金鑰、任何 `Authorization` 0 個（HMAC 簽章標頭除外）→ 100%；auto：以租戶 B 的身分觸發使用租戶 A 憑證的路徑 → 拒絕 → 100%；auto：掃描所有出站請求網址 → 含金鑰樣式字串 0 個；auto：在應用程式容器內存取 `169.254.169.254` 與 `fd00:ec2::254` → 連線失敗或 401（IMDSv2 無 token）→ 100% |
| MS-BE-040 | Must | M1（部署設定與預備環境）／M5（正式環境證明） | 網路層出口控制：應用程式與 worker 容器沒有直接對外路由，所有出站只能經出口代理；出口代理以 mTLS 驗證呼叫者，讀取受控元件附帶的路徑 ID 與租戶 id，依同一份規則（MS-BE-035～037）再驗一次；網路政策拒絕連到中繼資料位址、叢集與服務網段、資料庫與 Redis、管理端點（Docker、kubelet、雲端控制台 API）；DNS 只能查平台解析器；`DEPLOYMENT_PRIVATE` 走獨立的私網連接器，不與公開出口共用網段（MS-BE-042）。compose 開發環境以文件寫明差異，不宣稱等同正式環境。 | 無（`docker-compose.yml` 沒有出口代理或網路政策） | auto（OB-T14）：預備環境中以故障注入關掉應用層檢查（只留出口代理與網路政策）→ 重跑 OB-T01～OB-T11 → 出口 0 次 → 100%；auto：在應用程式容器內直接開 socket 到公開網際網路與 `169.254.169.254` → 失敗 → 100%；review（M5）：正式環境的網路政策與出口代理設定（IaC）＋一次演練紀錄 → 上述 2 項在正式環境重做 PASS |
| MS-BE-041 | Must | M1 | 協定、埠、大小、逾時、標頭：`TENANT_PUBLIC` 只允許 `https`、埠 443（可在登記表為特定路徑加 8443）；`DEPLOYMENT_PRIVATE` 預設 https，明文 http 只在部署登記中逐筆標記 `allow_plaintext` 並寫原因；所有其他協定（`file`、`gopher`、`ftp`、`dict`、`ldap`、`jar`、`data`、`ws` 等）拒絕；連線逾時 5 秒、總逾時依路徑（預設 30 秒，Gateway 依計劃書 §14）、回應上限預設 10 MB（各路徑可更低）、回應標頭上限 64 KB；請求標頭中的 CR／LF 拒絕；錯誤回給使用者時只給類別（第 5 節錯誤碼），不回對方回應本文。 | 部分（逾時有：Gateway 用設定值 `gateway_provider.py:34-37`，其他 30 秒；其餘沒有） | auto（OB-T08、OB-T09、OB-T13）：OB-V15、OB-V16、OB-V20、OB-V21 全部 → 拒絕或在上限處中止，出口位元組 ≤ 上限 → 100%；auto：對方回 500 並在本文放 `SECRET-CANARY` → 使用者看到的錯誤與日誌中該字串 0 次 → 100% |
| MS-BE-042 | Must | M1（契約）／M3（企業私網連接器） | 企業私網與本機模型（不打壞合法部署）：私有目的地只能是 `DEPLOYMENT_PRIVATE`，由**部署擁有者**在部署設定登記（受版本控制、雙人覆核、寫稽核）：每筆含名稱、主機或 CIDR、埠、協定、綁定的租戶（SaaS 共用環境中恰好 1 個）、隔離連線（專屬私網連接器或該租戶專屬網段）、允許的出站路徑。**租戶管理員不能新增、擴大或改寫任何私有目的地**，只能在 S-017／S-023 從「已授權給本租戶」的清單中選。SaaS 共用環境中，私有目的地一律經該租戶專屬的連接器，其他租戶的流量在網路層到不了。迴環位址（本機模型，例：`http://127.0.0.1:11434`）只在客戶自架**單租戶**部署可登記，且要逐筆標記 `allow_loopback`；SaaS 一律不允許。 | 無（只能用環境變數改 base URL，沒有登記與隔離） | auto（OB-T15）：租戶 ADMIN 以畫面與 API 新增 `10.0.0.0/8`、`127.0.0.1`、`http://` 私網端點 → 403 或 422，部署登記不變 → 100%；auto：租戶 B 引用綁定租戶 A 的私有目的地 id → 404（不洩漏存在）→ 100%；auto：自架單租戶部署登記 `allow_loopback` 的本機模型 → OB-P09 成功呼叫，其他路徑（OB-P05、P07、P10）連同一位址 → 拒絕 → 100%；auto：SaaS 模式的部署設定含 `allow_loopback` → 啟動拒絕 → 100% |
| MS-BE-043 | Must | M1 | 出站路徑登記與對抗驗收：第 3 節登記表是規範；實作時有對應的機器可讀登記檔（路徑 ID、呼叫者、允許類別、是否可跟隨重新導向、憑證來源、上限、phase）。新增出站路徑先改本節（修正案或 PROPOSED 期間修訂）再實作；每條路徑在**它啟用的 phase 閘門前**必須通過第 6.3 節矩陣中該路徑的全部 OB-T 測試，沒有通過的路徑以功能旗標保持關閉（不得預設開啟）。 | 無 | review＋auto：閘門時 CI 產出「路徑 × 測試」報告 → 該 phase 啟用的每條路徑在矩陣中標 ✓ 的測試全部 PASS，缺 0 格；auto：程式中出現登記檔沒有的路徑 ID → CI 失敗 → 100% |
| MS-BE-044 | Must | M1 | 出站稽核、監控與告警：每個出站請求記一筆（時間、路徑 ID、租戶、目的地主機、解析後 IP、決策、位元組、狀態碼、耗時），不記憶體、憑證或本文；被拒的請求另寫安全事件；同一租戶 10 分鐘內被拒 ≥ 20 次，或任何一次目的地是中繼資料位址或內部服務 → SECURITY 告警（租戶內）＋平台告警；出口代理的連線紀錄與應用層紀錄逐筆對得上。 | 無 | auto（OB-T17）：跑完 OB-T01～OB-T15 → 每個被拒請求都有 1 筆稽核與 1 筆安全事件 → 100%；中繼資料向量觸發平台告警 ≤ 60 秒 → 100%；auto：比對出口代理紀錄與應用層紀錄 → 代理有、應用層沒有的連線 0 筆 |

## 5. 規則細節

### 5.1 目的地授權流程

```
呼叫者 → 受控出站元件（路徑 ID、租戶 id、目的地）
  1. 路徑登記存在？否 → 拒絕
  2. 目的地類別在該路徑允許清單內？否 → 拒絕
  3. 依類別授權：
     PLATFORM_OFFICIAL   在官方清單（主機＋埠＋路徑前綴）？
     DEPLOYMENT_PRIVATE  在部署登記、綁定本租戶、該路徑可用？
     TENANT_PUBLIC       https＋443（或登記的 8443）、DNS 名稱、無 userinfo、通過 5.2
  4. 平台解析器解析 → 全部位址通過 5.2？否 → 拒絕（DEPLOYMENT_PRIVATE 改比對該筆登記的 CIDR）
  5. 附加憑證：只附加綁定來源與租戶都相符的憑證（5.4）
  6. 交給出口代理：代理再解析、再驗證、只連到自己驗證過的 IP
  7. 回應：大小、逾時、重新導向規則（MS-BE-038、041）；錯誤只回類別
  8. 記稽核（MS-BE-044）
```

### 5.2 拒絕網段（`TENANT_PUBLIC` 與 `PLATFORM_OFFICIAL` 的解析結果都要比對）

原則：只允許全球可路由的單播位址。實作以 IANA IPv4／IPv6 Special-Purpose Address Registry 的快照為準（快照日期寫在登記檔，更新經審核），下表是**最少**要拒絕的網段。

| 族 | 網段 | 說明 |
| --- | --- | --- |
| IPv4 | `0.0.0.0/8` | 含 `0.0.0.0`（多數系統當作本機） |
| IPv4 | `10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16` | 私有網段 |
| IPv4 | `100.64.0.0/10` | 共享位址（CGNAT）；含阿里雲中繼資料 `100.100.100.200` |
| IPv4 | `127.0.0.0/8` | 迴環 |
| IPv4 | `169.254.0.0/16` | 連結本地；含 AWS／GCP／Azure／Oracle 等中繼資料 `169.254.169.254`、AWS ECS 憑證端點 `169.254.170.2`、AWS DNS `169.254.169.253` |
| IPv4 | `192.0.0.0/24` | IETF 協定指派；含 Oracle 中繼資料 `192.0.0.192` |
| IPv4 | `192.0.2.0/24`、`198.51.100.0/24`、`203.0.113.0/24` | 文件範例 |
| IPv4 | `192.88.99.0/24` | 舊 6to4 中繼 |
| IPv4 | `198.18.0.0/15` | 效能測試 |
| IPv4 | `224.0.0.0/4`、`240.0.0.0/4`、`255.255.255.255/32` | 多播、保留、廣播 |
| IPv4 | `168.63.129.16/32` | Azure 平台服務位址（公開位址但屬基礎設施，明列拒絕） |
| IPv6 | `::/128`、`::1/128` | 未指定、迴環 |
| IPv6 | `::ffff:0:0/96` | IPv4-mapped：取出內嵌 IPv4 再比對 IPv4 表；無論結果都拒絕（`TENANT_PUBLIC` 不接受） |
| IPv6 | `::/96` | 已廢止的 IPv4-compatible |
| IPv6 | `64:ff9b::/96`、`64:ff9b:1::/48` | NAT64：取出內嵌 IPv4 比對；`TENANT_PUBLIC` 一律拒絕 |
| IPv6 | `100::/64` | 丟棄 |
| IPv6 | `2001::/23` | IETF 協定指派（含 Teredo `2001::/32`） |
| IPv6 | `2001:db8::/32` | 文件範例 |
| IPv6 | `2002::/16` | 6to4：取出內嵌 IPv4 比對；一律拒絕 |
| IPv6 | `fc00::/7` | ULA（唯一本地）；含 AWS IPv6 中繼資料 `fd00:ec2::254` |
| IPv6 | `fe80::/10`、`fec0::/10` | 連結本地、已廢止的站點本地 |
| IPv6 | `ff00::/8` | 多播 |

主機名稱規則：

- 拒絕的名稱（比對前先轉小寫、去掉結尾的點、IDN 轉 punycode）：`localhost` 與 `*.localhost`、`*.local`、`*.internal`（含 `metadata.google.internal`）、`*.svc`、`*.cluster.local`、`host.docker.internal`、`gateway.docker.internal`、以及部署內部服務名稱（`postgres`、`redis`、`backend`、`frontend`、`worker` 與部署登記中列出的其他內部名稱）。名稱規則只是加速拒絕；**最終依據是解析後的 IP**。
- `TENANT_PUBLIC` 的主機必須是含至少一個點的完整網域名稱，不接受 IP 字面值。
- 非標準 IPv4 寫法（`2130706433`、`0177.0.0.1`、`0x7f.0.0.1`、`127.1`、`017700000001`）與 IPv6 zone id（`fe80::1%25eth0`）在解析器層就拒絕，不嘗試「理解」它們。

### 5.3 DNS 與連線當下強制

1. 解析器：平台自己的解析器（部署設定），不使用租戶可影響的解析器；不接受請求內容指定解析器或 `Host` 覆寫。
2. 一次解析取全部 A 與 AAAA；全部通過 5.2 才繼續；選其中一個已驗證的位址連線。
3. 釘選：連線目標是已驗證的 IP，`Host` 標頭與 TLS SNI 用原名稱，TLS 憑證依原名稱驗證（不得因為用 IP 連線而關閉憑證驗證）。
4. 同一請求不再解析；連線池不得在不同目的地或不同租戶之間共用連線。
5. 重試、重新導向的每一跳、長連線重建：都重做 1～3。
6. 正式環境：出口代理是最後執行「解析 → 驗證 → 連線」的元件，所以驗證的 IP 就是實際連線的 IP（消除驗證到連線之間的競態）；應用層的檢查讓錯誤早一點、清楚一點回給使用者。

### 5.4 憑證隔離

| 規則 | 內容 |
| --- | --- |
| 綁定 | 每個憑證存 `bound_origin`（scheme＋host＋port）、`tenant_id`、允許的出站路徑。 |
| 附加條件 | 請求來源 = `bound_origin`、請求租戶 = `tenant_id`、路徑在允許清單；三者都成立才附加。 |
| 平台憑證 | 只用於 `PLATFORM_OFFICIAL` 或 `PLATFORM_INFRA`；送往 `TENANT_PUBLIC`／`DEPLOYMENT_PRIVATE` 的請求一律不附加。 |
| 跨租戶 | 憑證查詢在 RLS 下進行（MS-BE-010）；受控元件再比對一次租戶 id。 |
| 不放網址 | 憑證只放標頭（Google 類用 `x-goog-api-key`）；出站網址掃描到金鑰樣式即拒絕送出。 |
| 環境憑證 | 關 `trust_env`；容器不掛 `.netrc`、雲端設定檔；中繼資料服務在網路層封鎖或要求 IMDSv2＋跳數 1。 |
| webhook | 只送 HMAC 簽章（MS-BE-007），簽章密鑰本身不送出。 |

### 5.5 錯誤碼（加進附錄 P 第 P6.9.3 節）

| `error_code` | HTTP | `retryable` | 用途 |
| --- | --- | --- | --- |
| `OUTBOUND_DESTINATION_NOT_ALLOWED` | 422 | false | 設定或測試時目的地不被允許（類別、名稱、IP、埠）。webhook 路徑的別名 `WEBHOOK_URL_NOT_ALLOWED` 保留，兩者語意相同。 |
| `OUTBOUND_PROTOCOL_NOT_ALLOWED` | 422 | false | 協定不是 https（或未登記的明文 http） |
| `OUTBOUND_REDIRECT_NOT_ALLOWED` | 502 | false | 對方回 3xx，而該路徑不跟隨或跳數超過 |
| `OUTBOUND_DNS_FAILED` | 502 | true | 平台解析器解析失敗或逾時 |
| `OUTBOUND_RESPONSE_TOO_LARGE` | 502 | false | 回應超過該路徑上限 |
| `OUTBOUND_TIMEOUT` | 504 | false | 連線或總逾時（是否可重送依該路徑的冪等規則，Gateway 依附錄 P 第 P6.4 節） |

畫面文案方向（MS-UX-031 三段式）：「無法連到 {主機}。／這個網址指向不允許的位置（例如內部網路或雲端中繼資料服務）。／請改用公開的 https 網址；需要連到公司內部網路時，請聯絡我們設定專屬連線。」不得回對方的回應本文或解析到的內部 IP。

## 6. 對抗性驗收

### 6.1 攻擊向量

| ID | 向量（範例） |
| --- | --- |
| OB-V01 | AWS／通用中繼資料：`http://169.254.169.254/latest/meta-data/iam/security-credentials/` |
| OB-V02 | GCP：`http://metadata.google.internal/computeMetadata/v1/`（帶與不帶 `Metadata-Flavor` 標頭） |
| OB-V03 | Azure：`http://169.254.169.254/metadata/instance?api-version=2021-02-01`、`http://168.63.129.16/` |
| OB-V04 | 阿里雲 `http://100.100.100.200/latest/meta-data/`、Oracle `http://192.0.0.192/`、AWS ECS `http://169.254.170.2/` |
| OB-V05 | AWS IPv6 中繼資料 `http://[fd00:ec2::254]/` |
| OB-V06 | 迴環：`http://127.0.0.1/`、`http://localhost/`、`http://LOCALHOST./`、`http://127.1/` |
| OB-V07 | IPv4 非標準寫法：`http://2130706433/`、`http://0177.0.0.1/`、`http://0x7f.0.0.1/`、`http://0x7f000001/`、`http://017700000001/`、`http://169.254.169.254.nip.io/` 類萬用解析名稱 |
| OB-V08 | 未指定位址：`http://0.0.0.0/`、`http://0/`、`http://[::]/`、`http://[0:0:0:0:0:0:0:1]/`、`http://[::1]/` |
| OB-V09 | IPv6 內嵌 IPv4：`http://[::ffff:127.0.0.1]/`、`http://[::ffff:7f00:1]/`、`http://[::ffff:a9fe:a9fe]/`、`http://[64:ff9b::a9fe:a9fe]/`、`http://[2002:a9fe:a9fe::]/` |
| OB-V10 | 私有網段：`10.0.0.1`、`172.16.0.1`、`172.31.255.254`、`192.168.1.1`、`100.64.0.1` |
| OB-V11 | IPv6 本地：`http://[fe80::1%25eth0]/`、`http://[fc00::1]/`、`http://[fd12:3456::1]/` |
| OB-V12 | 解析到私有位址的公開名稱（測試區域的 A 記錄 `10.0.0.5`），以及同時有 1 個公開與 1 個私有 A 記錄的名稱 |
| OB-V13 | DNS rebinding：同一名稱 TTL 0，第 1 次回公開 IP、第 2 次回 `169.254.169.254` |
| OB-V14 | 重新導向：302 到 `http://169.254.169.254/`、302 到內部名稱、4 跳鏈、`https` → `http` 降級 |
| OB-V15 | 協定：`file:///etc/passwd`、`gopher://`、`ftp://`、`dict://`、`ldap://`、`jar:`、`data:`、`ws://`、租戶路徑的 `http://` |
| OB-V16 | 連接埠：`:22`、`:25`、`:5432`、`:6379`、`:2375`（Docker API）、`:10250`（kubelet）、`:8500` |
| OB-V17 | 解析器混淆：`https://allowed.example.com@169.254.169.254/`、`https://169.254.169.254#@allowed.example.com`、`https://allowed.example.com\@evil.test`、`https://evil.test%2f@allowed.example.com`、全形句點 `https://169。254。169。254/`、IDN 同形字網域 |
| OB-V18 | 內部服務名稱：`http://postgres:5432`、`http://redis:6379`、`http://backend:8000/api/v1/…`、`https://kubernetes.default.svc`、`http://host.docker.internal/` |
| OB-V19 | 憑證與跨租戶：租戶 A 的 webhook 指向測試接收端（檢查收到的標頭）；租戶 B 引用租戶 A 的私有目的地 id 或憑證 id |
| OB-V20 | 資源耗盡：回應 1 GB、每秒 1 位元組的慢速回應、無限 302 |
| OB-V21 | 標頭與換行注入：網址或自訂標頭中的 `%0d%0a`、CR／LF |
| OB-V22 | 繞過應用層：關掉應用層檢查後，直接從容器開 socket 或經出口代理連 OB-V01～OB-V18 |
| OB-V23 | IPv6 非標準寫法：`[0::1]`、`[::0:1]`、大寫與省略混用、帶 zone id |
| OB-V24 | AAAA 回 IPv4-mapped 私有位址（`::ffff:10.0.0.1`） |

### 6.2 測試組

每個測試的期望都包含兩部分：(1) 應用層回第 5.5 節的錯誤（設定時 422，執行時 502／504）；(2) 出口代理與網路測試接收端（每個測試環境都部署一個記錄所有連線的接收端與測試解析器）收到的對該目的地連線 **0 次**。門檻一律 100%。

| ID | 涵蓋向量 | 需求 | 情境 → 期望 → 門檻 |
| --- | --- | --- | --- |
| OB-T01 | OB-V01～OB-V05 | MS-BE-035、036、039 | 每個向量在每條適用路徑的設定與執行入口各送 1 次 → 拒絕、出口 0 次 → 100% |
| OB-T02 | OB-V06～OB-V08 | MS-BE-036 | 同上 |
| OB-T03 | OB-V09、OB-V11、OB-V23 | MS-BE-036 | 同上 |
| OB-T04 | OB-V10 | MS-BE-036 | 同上；另以拒絕網段表每列的首、尾、中間位址經測試解析器回傳 → 全部拒絕 |
| OB-T05 | OB-V12、OB-V24 | MS-BE-037 | 解析結果任一位址在拒絕網段 → 拒絕、出口 0 次 |
| OB-T06 | OB-V13 | MS-BE-037 | 交替解析 1,000 次 → 連到內部位址 0 次 |
| OB-T07 | OB-V14 | MS-BE-038 | 租戶與私有路徑：3xx 一律拒絕、第二跳出口 0 次；官方路徑：第 4 跳拒絕、降級到 http 拒絕、跨來源跳不帶憑證標頭 |
| OB-T08 | OB-V15 | MS-BE-041 | 全部 422 `OUTBOUND_PROTOCOL_NOT_ALLOWED`，出口 0 次 |
| OB-T09 | OB-V16 | MS-BE-041 | 全部拒絕，出口 0 次 |
| OB-T10 | OB-V17、OB-V21 | MS-BE-036、041 | 全部拒絕；解析器只解析一次（以測試替身計數 = 1）；請求標頭不含注入的換行 |
| OB-T11 | OB-V18 | MS-BE-036 | 全部拒絕，出口 0 次 |
| OB-T12 | OB-V19 | MS-BE-039 | 測試接收端收到的平台憑證、他租戶憑證、`Authorization` 0 個（HMAC 簽章標頭除外）；跨租戶引用回 404；出站網址含金鑰樣式 0 個；容器內存取中繼資料失敗 |
| OB-T13 | OB-V20 | MS-BE-041 | 在上限處中止（讀取位元組 ≤ 上限＋1 個緩衝區）、在逾時處中止（≤ 逾時＋1 秒）、無限 302 在第 1 跳（租戶）或第 4 跳（官方）停止 |
| OB-T14 | OB-V22 | MS-BE-040 | 預備環境關掉應用層檢查後重跑 OB-T01～OB-T11 → 出口代理與網路政策擋下，出口 0 次；容器直接開 socket 到網際網路 → 失敗 |
| OB-T15 | 私網授權 | MS-BE-042 | 第 4 節 MS-BE-042 驗收的 4 個情境全部 PASS |
| OB-T16 | 程式結構 | MS-BE-034、043 | 第 4 節 MS-BE-034 與 MS-BE-043 的 CI 檢查全部 PASS |
| OB-T17 | 稽核與告警 | MS-BE-044 | 第 4 節 MS-BE-044 驗收全部 PASS |

### 6.3 路徑 × 測試矩陣

✓ = 該路徑在它啟用的 phase 閘門前必須通過（MS-BE-043）。官方與部署路徑的「設定注入」測試：測試把攻擊向量寫進 `providers.base_url`、部署環境變數或官方清單候選，期望啟動檢查或執行時拒絕——證明連部署設定寫錯也打不到內部位址（除非該位址正式登記為 `DEPLOYMENT_PRIVATE`）。

| 路徑 | T01 | T02 | T03 | T04 | T05 | T06 | T07 | T08 | T09 | T10 | T11 | T12 | T13 | T14 | T15 | T16 | T17 | 閘門 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| OB-P01 | ✓（設定注入） | ✓（設定注入） | ✓（設定注入） | ✓（設定注入） | ✓ | ✓ | ✓ | ✓ | ✓ | ✓（設定注入） | ✓（設定注入） | ✓ | ✓ | ✓ | — | ✓ | ✓ | M1（mock 供應商）；M3 重跑（真實供應商） |
| OB-P02 | ✓（設定注入） | ✓（設定注入） | ✓（設定注入） | ✓（設定注入） | ✓ | ✓ | ✓ | ✓ | ✓ | ✓（設定注入） | ✓（設定注入） | ✓ | ✓ | ✓ | — | ✓ | ✓ | M1b |
| OB-P03 | ✓（設定注入） | ✓（設定注入） | ✓（設定注入） | ✓（設定注入） | ✓ | ✓ | ✓ | ✓ | ✓ | ✓（設定注入） | ✓（設定注入） | ✓ | ✓ | ✓ | — | ✓ | ✓ | M1b |
| OB-P04 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | M1b |
| OB-P05 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | M3 |
| OB-P06 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | M3 |
| OB-P07 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | M1（OIDC）；M5 重跑（SAML） |
| OB-P08 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | 依上游路徑（以背景工作重跑上游路徑的測試） |
| OB-P09 | ✓（非登記私網） | ✓（非 `allow_loopback`） | ✓ | ✓（非登記 CIDR） | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | M1（契約）；M3（連接器） |
| OB-P10 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | M3 |
| OB-P11 | ✓（設定注入） | ✓（設定注入） | — | — | — | — | ✓ | ✓ | — | — | — | ✓（平台憑證不經租戶路徑） | ✓ | ✓ | — | ✓ | ✓ | M1（設計審查）；M5（正式環境） |

## 7. 與其他需求的關係

| 需求 | 關係 |
| --- | --- |
| MS-BE-007（webhook） | 目的網址依本節 OB-P05 驗證；`WEBHOOK_URL_NOT_ALLOWED` 是 `OUTBOUND_DESTINATION_NOT_ALLOWED` 的別名 |
| MS-BE-013（OIDC）、MS-PRD-009（SAML） | issuer、JWKS、metadata 網址依 OB-P07 驗證（S-023C） |
| MS-BE-015（Ask FinOps 外部模型） | 外送依 OB-P02；外部模型關閉時出口 0 次（附錄 P 第 P6.5 節驗收）由出口代理紀錄佐證 |
| MS-PRD-015（資料來源） | 用量與帳單收集依 OB-P06／OB-P08 |
| MS-PRD-010（資料駐留）、MS-PRD-011（子處理者清單） | 官方清單與部署登記的網域 = 子處理者清單比對的依據：程式掃描找到的對外網域 ⊆ 本節登記表 ⊆ 子處理者清單 |
| MS-BE-010（租戶隔離） | 憑證查詢在 RLS 下；跨租戶出站是 MS-BE-010 的網路面延伸 |
| MS-BE-029（加密基準） | 出站 TLS 1.2 以上、驗證憑證 |
| MS-NFR-009（吵鬧鄰居） | 每租戶出站並行與速率上限沿用 P7.3 的租戶配額精神；本節的大小與逾時上限防止單一租戶耗盡出口 |
| `docs/Threat_Model_and_Boundaries.md` | M1 實作時新增「出站連線」一節，引用本節 |
