# SAI-MS 附錄 P 第 P9 節：完整追溯表

- 版本：隨 `SAI-MS v1.1.0` 提議（PROPOSED，**未啟用**）。屬附錄 P 的一部分（入口 `docs/SAI_Product_Experience_and_Engineering.md`），啟用後為 NORMATIVE。`docs/SAI.md` 第 16.5 節引用本表。
- 範圍：附錄 P 全部 105 條需求（`MS-PRD/UX/FE/BE/NFR/QA-*`）。優先、phase 以附錄 P 需求表為準；本表若與需求表不一致，以需求表為準並修正本表。
- 「計劃書」指 `docs/LLM_API_FinOps_V1.1_Strict_Plan.md`；「Owner 決定 N」指 §25 序言的 6 項決定；「Owner 2026-12-13」見 `docs/SAI.md` 第 13 節。
- 「畫面」欄的 `S-xxx` 指 `docs/sai-p/P4_Screen_Specs.md` 的章節。
- 「驗收種類與位置」：`auto`／`review`／`user` 定義見附錄 P 第 P0.2 節；每條的「情境 → 期望 → 門檻」寫在需求表或畫面規格的「驗收門檻」小節。
- 實作 phase 開始後（MS-QA-001），本表加「測試位置」與「證據」兩欄。

## 1. 需求 → J、計劃書、畫面、phase、驗收

| ID | 優先 | Phase | J | 計劃書章節／Owner 決定 | 畫面 | 驗收種類與位置 |
| --- | --- | --- | --- | --- | --- | --- |
| MS-PRD-001 | Must | M1 | 全部 | §25.9 M1；Owner 決定 2 | 全部 | auto＋review |
| MS-PRD-002 | Must | M1b | J6 | 附錄 P1.5 MVP 第 4 項；Owner 2026-12-13（商用定位） | S-056 | review |
| MS-PRD-003 | Must | M3 | J5 | §7 對帳；§25.9 M3 | S-016 | auto＋review |
| MS-PRD-004 | Must | M5 | — | §2 部署；§21；§25.9 M5 | — | review |
| MS-PRD-005 | Must | 全部 | — | SAI 第 2 節、第 14 節第 6 條 | 全部 | review |
| MS-PRD-006 | Must | M6 | J1～J10 | §25.9 M6 | 全部 | user |
| MS-PRD-007 | Must | M5 | — | 附錄 P PX-4 | — | review |
| MS-PRD-008 | Should | M5 | — | 附錄 P1.5 採購門檻【假設】 | — | review |
| MS-PRD-009 | Must（SAML）／Should（SCIM） | M5 | J1 | §5 角色；§25.9 M1 身分（延伸） | S-010、S-023 | auto |
| MS-PRD-010 | Must | M5 | — | 附錄 P PX-5 | S-023 | auto＋review |
| MS-PRD-011 | Must | M5 | J10 | §15 LLM 使用邊界 | S-022、S-023 | review |
| MS-UX-001 | Must | M1b | J1～J8 | §5 角色與資料域 | 全部（導覽） | auto |
| MS-UX-002 | Must | M1b | J1～J8 | 附錄 P2.2 | 全部（導覽） | auto |
| MS-UX-003 | Should | M1b | J4 | —（附錄 P 新增） | 頂列 | auto |
| MS-UX-004 | Should | M1b | J4、J8 | §19 列表篩選 | 全部列表 | auto |
| MS-UX-009 | Must | M1b | J1、J4 | §4 成本 Dashboard；§10 Dashboard 只查 summary | S-009 | auto＋review（規格 §S-009 驗收門檻） |
| MS-UX-010 | Must | M1 | J1 | §25.9 M1 身分；§19 POST /auth/login | S-010 | auto＋review（規格 §S-010 驗收門檻） |
| MS-UX-011 | Must | M1b | J1 | §6 額度；§19 GET /me | S-011 | auto＋review（規格 §S-011 驗收門檻） |
| MS-UX-012 | Must | M1b | J2、J3 | §4 申請與多層審核；§19 approval-requests；審核發現 F M-1 | S-012A、S-012B | auto＋review（規格 §S-012A、§S-012B 驗收門檻） |
| MS-UX-013 | Must | M2 | J4 | §7 雙軌成本；§25.1；§25.6 | S-013 | auto＋review（規格 §S-013 驗收門檻） |
| MS-UX-014 | Must | M2 | J4、J5 | §6 預算；§25.5 參考案例 1、2 | S-014 | auto＋review（規格 §S-014 驗收門檻） |
| MS-UX-015 | Must | M2 | J4 | §4 AI 付費帳號與 license；§25.2 資源池；§25.5 | S-015 | auto＋review（規格 §S-015 驗收門檻） |
| MS-UX-016 | Must | M3 | J5 | §7 對帳；§25.6 帳單 | S-016 | auto＋review（規格 §S-016 驗收門檻） |
| MS-UX-017 | Must | M1b | J6、J7 | §13 API Key 安全；§19 api-keys；§25.7 | S-017 | auto＋review（規格 §S-017 驗收門檻） |
| MS-UX-018 | Must | M1b | J4 | §6 權限與額度衝突規則 | S-018 | auto＋review（規格 §S-018 驗收門檻） |
| MS-UX-019 | Must | M1b | J7 | §13 停用主要 key；§16；§23 雙重防護 | S-019 | auto＋review（規格 §S-019 驗收門檻） |
| MS-UX-020 | Must | M1b | J8 | §17 audit_logs | S-020 | auto＋review（規格 §S-020 驗收門檻） |
| MS-UX-021 | Must | M4 | J9 | §25.8；Owner 決定 5；§25.9 M4 | S-021 | auto＋review（規格 §S-021 驗收門檻） |
| MS-UX-022 | Should | M1b | J10 | §1 一句話原則；§15 | S-022 | auto＋review（規格 §S-022 驗收門檻） |
| MS-UX-023 | Must | M1b | J6 | §4 使用者、部門、角色管理 | S-023 | auto＋review（規格 §S-023 驗收門檻） |
| MS-UX-024 | Must | M2（M1b 先做「估算」標籤與幣別分列） | J4、J5、J9 | §7；§25.1 第 2、5、6、12 條；§25.4；§25.5；§25.6 | S-009、S-013、S-014、S-015、S-052 | auto |
| MS-UX-030 | Must | M1b | 全部 | —（附錄 P 新增） | 全部 | auto |
| MS-UX-031 | Must | M1b | 全部 | §14 標準錯誤格式 | 全部 | auto＋review |
| MS-UX-032 | Must | M1b | J4、J5 | §7 精度（顯示到 6 位） | 全部 | auto |
| MS-UX-033 | Must | M1b | J1～J8 | —（附錄 P 新增；WCAG 2.2 AA） | 全部 | auto＋review |
| MS-UX-034 | Must | M1b | J3、J7 | —（附錄 P 新增） | S-012B、S-019、S-050 | auto |
| MS-UX-035 | Must | M1b | 全部 | §13 高風險操作 | 全部 | auto |
| MS-UX-036 | Must | M1b | J7 | §13 高風險操作；§23 雙重防護 | S-017、S-019、S-058、1.4 確認框 | auto |
| MS-UX-037 | Should | M1b | 全部 | —（附錄 P 新增） | 全部 | auto |
| MS-UX-040 | Must | M1b | 全部 | —（附錄 P 新增） | 全部 | auto＋review |
| MS-UX-041 | Must | M1b | 全部 | —（附錄 P 新增） | 全部 | auto＋review |
| MS-UX-042 | Should | M1b | J4 | —（附錄 P 新增） | S-009、S-013 | auto |
| MS-UX-043 | Could | M2 | — | —（附錄 P 新增） | 全部 | auto |
| MS-UX-050 | Must | M1b | J7 | §4 告警中心；§16 | S-050 | auto＋review（規格 §S-050 驗收門檻） |
| MS-UX-051 | Must | M1b | J6 | §4 模型與價格版本；§9；§25.3 取代與選取 | S-051 | auto＋review（規格 §S-051 驗收門檻） |
| MS-UX-052 | Must | M1b | J4 | §10 查 usage_events 必帶時間範圍；§17；§25.4 | S-052 | auto＋review（規格 §S-052 驗收門檻） |
| MS-UX-053 | Must | M1b | J5、J8 | §18 匯出治理 | S-053 | auto＋review（規格 §S-053 驗收門檻） |
| MS-UX-054 | Must | M1 | J6 | §25.7 第 1～5 步；§25.9 M1；Owner 決定 1 | S-054 | auto＋review（規格 §S-054 驗收門檻） |
| MS-UX-055 | Must | M1b（存取紀錄）／M4（個人效率） | J1、J9 | §25.8；Owner 決定 5；§25.9 驗收 10 | S-055 | auto＋review（規格 §S-055 驗收門檻） |
| MS-UX-056 | Must | M1b | J6 | 附錄 P MS-PRD-002 | S-056 | auto＋review（規格 §S-056 驗收門檻） |
| MS-UX-057 | Must | M1b | J3、J7 | §16 告警類型（通知） | S-057 | auto＋review（規格 §S-057 驗收門檻） |
| MS-UX-058 | Must | M1b | J7 | §13 雙人覆核；§23 | S-058 | auto＋review（規格 §S-058 驗收門檻） |
| MS-FE-001 | Must | M1b | 全部 | §19 API 規格 | — | auto |
| MS-FE-002 | Must | M1 | J1 | §25.10（同源，不改 allow_credentials）；§25.9 M1 身分 | S-010 | auto |
| MS-FE-003 | Must | M1b | J1～J8 | §5 角色與資料域 | 全部 | auto |
| MS-FE-004 | Should | M1b | 全部 | —（附錄 P 新增） | 全部 | review |
| MS-FE-005 | Must | M1b | 全部 | —（附錄 P 新增） | 全部 | auto |
| MS-FE-006 | Must | M1b | J1～J8 | §20 測試與驗收矩陣 | 全部 | auto |
| MS-FE-007 | Must | M1b | J4 | §2 SLO（Dashboard） | S-009、S-013、S-012B | auto |
| MS-FE-008 | Must | M1b | J4、J8 | §10 查詢策略 | S-052、S-020 | auto |
| MS-FE-009 | Should | M1b | 全部 | §17 可觀測性 | — | auto |
| MS-FE-010 | Must | M1b | — | M0 S4、T1（延續） | — | auto |
| MS-FE-011 | Must | M1b | — | §13 前端不可取得完整 key（延伸） | — | auto |
| MS-FE-012 | Must | M1b | — | §2 部署 | — | auto |
| MS-FE-013 | Must | M1b | J1～J8 | —（附錄 P 新增） | 全部 | auto |
| MS-FE-014 | Should | M1b | J10 | §15 | S-022 | auto |
| MS-BE-001 | Must | M1b | — | §19 API 規格基準 | — | auto |
| MS-BE-002 | Must | M1b | — | §19 | — | auto |
| MS-BE-003 | Must | M1b | 全部 | §14 標準錯誤格式與 provider error mapping | 全部（錯誤狀態） | auto |
| MS-BE-004 | Must | M1b | J4、J8 | §19 列表 API 必須支援項目 | 全部列表 | auto |
| MS-BE-005 | Must | M1b | J2、J3 | §3 冪等；§11 | S-012A | auto |
| MS-BE-006 | Must | M1b | J6 | §13 顯示與存取限制 | S-017 | auto |
| MS-BE-007 | Should | M3 | J5 | —（附錄 P 新增） | S-023 | auto |
| MS-BE-010 | Must | M1 | 全部 | §25.9 M1；Owner 決定 2 | — | auto |
| MS-BE-011 | Must | M1 | 全部 | §5；§20 Manager 不能查其他部門；M0 第 6 輪發現 | S-018、S-023 | auto |
| MS-BE-012 | Must | M1 | J1 | M0 S1（M0 修）；§25.9 M1 身分 | S-010 | auto |
| MS-BE-013 | Must | M1 | J1 | §25.9 M1 身分 | S-010、S-023 | auto |
| MS-BE-014 | Must | M1 | J1 | §25.9 M1 身分 | S-010 | auto |
| MS-BE-015 | Must（資料範圍）／Should（外部模型） | M1b | J10 | §1；§5 scope filter；§15 | S-022 | auto（P6.5 驗收） |
| MS-BE-016 | Must | M1 | J1 | §25.9 M1 身分 | S-010 | auto（P6.6 驗收） |
| MS-BE-017 | Must | M1 | J1 | §25.9 M1 身分；§25.7 | S-023 | auto（P6.7 驗收） |
| MS-BE-018 | Must | M1b | J7 | §13；§23 | S-017、S-019、S-058 | auto |
| MS-BE-019 | Must | M1 | J1、J9 | §25.8；Owner 決定 5；§25.9 驗收 10 | S-055 | auto |
| MS-BE-020 | Must | M1 | — | §25.6 遷移；M0 R2 | — | auto |
| MS-BE-021 | Must | M2 | J5、J8 | §2 Background Jobs；§10 彙總任務；§18 | S-050、S-053 | auto（P6.8 驗收） |
| MS-BE-022 | Must | M2 | J4、J5 | §7 精度；§25.5 捨入 | S-014 | auto |
| MS-BE-023 | Must | M1b | — | §17 每個請求必帶欄位 | — | auto |
| MS-BE-024 | Must | M1b | J8 | §17 audit_logs | S-020 | auto |
| MS-BE-025 | Must | M5 | — | §23 上線門檻（延伸） | — | review |
| MS-NFR-001 | Must | M5 | — | §2 SLO | — | auto＋review |
| MS-NFR-002 | Must | M2 | J4 | §2 SLO | S-009、S-013 | auto |
| MS-NFR-003 | Must（50 req/s）／Could（500 req/s） | M2／M5 | — | §2 寫入能力 | — | auto |
| MS-NFR-004 | Must | M1b | — | §17 核心指標 | — | auto＋review |
| MS-NFR-005 | Must | M5 | J7 | §16 告警風暴控制 | S-050 | auto |
| MS-NFR-006 | Must | M5 | — | §21 備份與災難復原；§23 | — | review |
| MS-NFR-007 | Must | M5 | — | §25.9 M5 | — | auto |
| MS-NFR-008 | Must | M5 | — | §10 保留政策；§18 expires_at | S-023、S-055 | auto |
| MS-NFR-009 | Must | M1b（配額）／M5（負載證明） | 全部 | §2 SLO（多租戶延伸）；Owner 決定 2 | S-053、S-022 | auto |
| MS-NFR-010 | Must | M1b | J3、J7 | §16（通知） | S-057 | auto |
| MS-QA-001 | Must | 每個 phase | 全部 | SAI 第 10 節；§25.9 | — | review |
| MS-QA-002 | Must | 每個 phase | 全部 | §20；M0 T2、R3（延續） | — | auto |
| MS-QA-003 | Must | M1b 起每個 phase | 全部 | Owner 2026-12-13（頂級水準） | 全部 | review |
| MS-QA-004 | Must | M6 | J1～J8 | §25.9 M6；Owner 2026-12-13 | 全部 | user |
| MS-QA-005 | Must | M5 | — | §23（延伸） | — | review |
| MS-QA-006 | Must | 每個 phase | — | SAI 第 11 節 | — | review |

## 2. J1～J10 → 畫面與需求

### 2.1 每個工作的專屬需求

| J | 工作 | 畫面路徑 | 關鍵驗收門檻 | 專屬需求 ID |
| --- | --- | --- | --- | --- |
| J1 | 第一次登入，知道自己能用什麼 | S-010 → S-009 → S-011 | 登入後 ≤ 1 次點擊到「我的 API 存取」；內部測試中位數 ≤ 90 秒 | MS-PRD-009、MS-UX-009、MS-UX-010、MS-UX-011、MS-UX-055、MS-FE-002、MS-BE-012、MS-BE-013、MS-BE-014、MS-BE-016、MS-BE-017、MS-BE-019 |
| J2 | 申請新模型或提高額度 | S-011 → S-012A | ≤ 3 步送出；審核者 ≤ 10 秒收到通知 | MS-UX-012、MS-BE-005 |
| J3 | 審核申請 | S-057 → S-012B | 通知到核准 ≤ 2 次點擊（1280px 與 360px） | MS-UX-012、MS-UX-034、MS-UX-057、MS-BE-005、MS-NFR-010 |
| J4 | 這個月花多少、花在哪 | S-009 → S-013 → S-052 | ≤ 3 層到單筆；畫面合計＝API＝帳本，差異 0；標籤錯誤 0 | MS-UX-003、MS-UX-004、MS-UX-009、MS-UX-013、MS-UX-014、MS-UX-015、MS-UX-018、MS-UX-024、MS-UX-032、MS-UX-042、MS-UX-052、MS-FE-007、MS-FE-008、MS-BE-004、MS-BE-022、MS-NFR-002 |
| J5 | 月底對帳 | S-016 → S-053 | 重複匯入新增 0 列；差異 > 0.01 的列 100% 列出 | MS-PRD-003、MS-UX-014、MS-UX-016、MS-UX-024、MS-UX-032、MS-UX-053、MS-BE-007、MS-BE-021、MS-BE-022 |
| J6 | 新增供應商帳號與金鑰 | S-056 → S-017 | 精靈 ≤ 5 步；完整金鑰外洩 0 次 | MS-PRD-002、MS-UX-017、MS-UX-023、MS-UX-051、MS-UX-054、MS-UX-056、MS-BE-006 |
| J7 | 處理疑似外洩的金鑰 | S-050 → S-019（確認框） | 告警到停用 ≤ 2 次點擊（含確認）；停用後 ≤ 5 秒 Gateway 拒絕 | MS-UX-017、MS-UX-019、MS-UX-034、MS-UX-036、MS-UX-050、MS-UX-057、MS-UX-058、MS-BE-018、MS-NFR-005、MS-NFR-010 |
| J8 | 提供稽核證據 | S-020 → S-053 | 證據包整包雜湊可重算一致；AUDITOR 寫入 0 次 | MS-UX-004、MS-UX-020、MS-UX-053、MS-FE-008、MS-BE-004、MS-BE-021、MS-BE-024 |
| J9 | 了解 AI 是否值得 | S-021、S-055 | 無證據時顯示「未定義／沒有證據」，估算數字 0 處 | MS-UX-021、MS-UX-024、MS-UX-055、MS-BE-019 |
| J10 | 用自然語言問問題 | S-022 | 範圍外數字 0；注入改變範圍 0；寫入 0 | MS-PRD-011、MS-UX-022、MS-FE-014、MS-BE-015 |

### 2.2 所有工作共用的橫向需求

下列需求適用於所有（或 J1～J8 全部）工作，不在 2.1 逐列重複：

MS-PRD-001、MS-PRD-006、MS-UX-001、MS-UX-002、MS-UX-030、MS-UX-031、MS-UX-033、MS-UX-035、MS-UX-037、MS-UX-040、MS-UX-041、MS-FE-001、MS-FE-003、MS-FE-004、MS-FE-005、MS-FE-006、MS-FE-009、MS-FE-013、MS-BE-003、MS-BE-010、MS-BE-011、MS-NFR-009、MS-QA-001、MS-QA-002、MS-QA-003、MS-QA-004

## 3. 各 phase、各優先級的需求數

Phase 依需求表「Phase」欄的第一個標記計算（例如「M1b（配額）／M5（負載證明）」算在 M1b）。混合優先級（例如「Must（SAML）／Should（SCIM）」）算在 Must。

| Phase（第一個標記） | 需求數 | Must | Should | Could |
| --- | --- | --- | --- | --- |
| M1 | 13 | 13 | 0 | 0 |
| M1b | 60 | 52 | 8 | 0 |
| M2 | 9 | 8 | 0 | 1 |
| M3 | 3 | 2 | 1 | 0 |
| M4 | 1 | 1 | 0 | 0 |
| M5 | 13 | 12 | 1 | 0 |
| M6 | 2 | 2 | 0 | 0 |
| 全部 | 1 | 1 | 0 | 0 |
| 每個 phase | 3 | 3 | 0 | 0 |
| 合計 | 105 | 94 | 10 | 1 |

**對 M1 閘門的影響（Owner 待決 PX-6）**：§25.9 核准的 M1 範圍在附錄 P 對應 13 條（標 `M1`）。若把 `M1b` 的 60 條全部併入 M1（PX-6 選項 A），M1 閘門要驗收的附錄 P 需求會從 13 條變成 73 條，約為 5.6 倍。建議選項 B（獨立 UX 閘門），見附錄 P 第 P10 節。

## 4. 計劃書章節 → 附錄 P 需求（反向覆蓋）

| 計劃書章節 | 主題 | 對應的附錄 P 需求 |
| --- | --- | --- |
| §1 | 系統定位與設計原則 | MS-UX-022、MS-BE-015 |
| §2 | 技術架構與非功能需求 | MS-PRD-004、MS-FE-007、MS-FE-012、MS-BE-021、MS-NFR-001、MS-NFR-002、MS-NFR-003、MS-NFR-009 |
| §3 | 核心流程 | MS-BE-005（另：由 M0 與 M2 的財務契約驗收（`docs/SAI.md` 第 6、7 節、§25.9 M2），不屬附錄 P） |
| §4 | 功能範圍 | MS-UX-009、MS-UX-012、MS-UX-015、MS-UX-023、MS-UX-050、MS-UX-051 |
| §5 | 角色、資料域、scope filter | MS-PRD-009、MS-UX-001、MS-FE-003、MS-BE-011、MS-BE-015 |
| §6 | 權限與額度衝突 | MS-UX-011、MS-UX-014、MS-UX-018 |
| §7 | 成本與帳務 | MS-PRD-003、MS-UX-013、MS-UX-016、MS-UX-024、MS-UX-032、MS-BE-022 |
| §8 | 資料模型 | —（資料模型由 §25.3 管，附錄 P 不另定） |
| §9 | model_prices 版本一致性 | MS-UX-051 |
| §10 | 分區與保留 | MS-UX-009、MS-UX-052、MS-FE-008、MS-BE-021、MS-NFR-008 |
| §11 | Idempotency 與重試 | MS-BE-005（另：預留與重試的財務正確性另屬 M2 契約） |
| §12 | Budget Reservation 狀態機 | —（屬 M2 財務契約（§25.9 M2「保守預留」），附錄 P 只在 S-052 顯示預留狀態） |
| §13 | API Key 安全與高風險操作 | MS-UX-017、MS-UX-019、MS-UX-035、MS-UX-036、MS-UX-058、MS-FE-011、MS-BE-006、MS-BE-018 |
| §14 | Gateway 錯誤規範 | MS-UX-031、MS-BE-003 |
| §15 | LLM 使用邊界 | MS-PRD-011、MS-UX-022、MS-FE-014、MS-BE-015 |
| §16 | 告警 | MS-UX-019、MS-UX-050、MS-UX-057、MS-NFR-005、MS-NFR-010 |
| §17 | 可觀測性與稽核 | MS-UX-020、MS-UX-052、MS-FE-009、MS-BE-023、MS-BE-024、MS-NFR-004 |
| §18 | 匯出治理 | MS-UX-053、MS-BE-021、MS-NFR-008 |
| §19 | API 規格基準 | MS-UX-004、MS-UX-010、MS-UX-011、MS-UX-012、MS-UX-017、MS-FE-001、MS-BE-001、MS-BE-002、MS-BE-004 |
| §20 | 測試與驗收矩陣 | MS-FE-006、MS-BE-011、MS-QA-002（另：各條必測項另屬既有與各 phase 驗收） |
| §21 | 備份與災難復原 | MS-PRD-004、MS-NFR-006 |
| §23 | 上線門檻 | MS-UX-019、MS-UX-036、MS-UX-058、MS-BE-018、MS-BE-025、MS-NFR-006、MS-QA-005 |
| §25.1 | 不變式 | MS-UX-013、MS-UX-024 |
| §25.4 | 量測與歸屬 | MS-UX-024、MS-UX-052 |
| §25.5 | 共享訂閱與分攤 | MS-UX-014、MS-UX-015、MS-UX-024、MS-BE-022 |
| §25.6 | 財務權威與遷移 | MS-UX-013、MS-UX-016、MS-UX-024、MS-BE-020 |
| §25.7 | 憑證治理 | MS-UX-017、MS-UX-054、MS-BE-017 |
| §25.8 | 任務、產出與價值 | MS-UX-021、MS-UX-055、MS-BE-019 |
| §25.9 | Phase 驗收 | MS-PRD-001、MS-PRD-003、MS-PRD-004、MS-PRD-006、MS-PRD-009、MS-UX-010、MS-UX-021、MS-UX-054、MS-UX-055、MS-FE-002、MS-BE-010、MS-BE-012、MS-BE-013、MS-BE-014、MS-BE-016、MS-BE-017、MS-BE-019、MS-NFR-007、MS-QA-001、MS-QA-004 |
| §25.10 | CORS 設定 | MS-FE-002 |
| Owner 決定 1 憑證選項 A | — | MS-UX-054 |
| Owner 決定 2 先租戶隔離 | — | MS-PRD-001、MS-BE-010、MS-NFR-009 |
| Owner 決定 5 個人效率與 AI 分數 | — | MS-UX-021、MS-UX-055、MS-BE-019 |
| Owner 2026-12-13 頂級水準與商用定位 | — | MS-PRD-002、MS-QA-003、MS-QA-004 |
