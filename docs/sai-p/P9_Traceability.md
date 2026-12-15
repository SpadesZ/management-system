# SAI-MS 附錄 P 第 P9 節：完整追溯表

- 版本：隨 `SAI-MS v1.2.0-rc.3` 提議（FINAL_ACTIVATION_CANDIDATE，**未啟用**；`v1.2.0-rc.2` 由本版取代，狀態 SUPERSEDED，從未啟用；`v1.2.0-rc.1` 最終審查未通過，狀態 FAILED）。屬附錄 P 的一部分（入口 `docs/SAI_Product_Experience_and_Engineering.md`），啟用後為 NORMATIVE。`docs/SAI.md` 第 16.5 節引用本表。
- 範圍：附錄 P 全部 140 條需求（`MS-PRD/UX/FE/BE/NFR/QA-*`）。優先、phase 以附錄 P 需求表為準；本表若與需求表不一致，以需求表為準並修正本表。
- 「計劃書」指 `docs/LLM_API_FinOps_V1.1_Strict_Plan.md`；「Owner 決定 N」指 §25 序言的 6 項決定；「Owner 2026-12-13」見 `docs/SAI.md` 第 13 節。
- 「畫面」欄的 `S-xxx` 指 `docs/sai-p/P4_Screen_Specs.md` 的章節。
- 「驗收種類與位置」：`auto`／`review`／`user` 定義見附錄 P 第 P0.2 節；每條的「情境 → 期望 → 門檻」寫在需求表或畫面規格的「驗收門檻」小節。
- 實作 phase 開始後（MS-QA-001），本表加「測試位置」與「證據」兩欄。
- 第 2 輪審核（MS-R2）後新增 13 條（MS-PRD-012～014、MS-UX-059～061、MS-BE-026～030、MS-NFR-011～012），J 擴為 J1～J12（`docs/SAI.md` 第 19.3 節）。第 3 輪審核（MS-R3）後新增 7 條（MS-PRD-015～016、MS-UX-062、MS-BE-031～033、MS-NFR-013），J 擴為 J1～J13（`docs/SAI.md` 第 19.4 節）。第 4 輪審核（MS-R4）與 Chief Auditor 2026-12-13 整合審查後新增 14 條（MS-PRD-017、MS-BE-034～045、MS-NFR-014；其中 MS-BE-034～044 在 `docs/sai-p/P11_Outbound_Connection_Security.md`）；需求列沒有刪除或降級（`docs/SAI.md` 第 19.5 節）。【rc.2 更正】rc.1 原本在這裡寫「沒有刪除或降級任何既有需求」，但 rc.1 改寫 S-023 時誤刪了 S-051、S-053、S-054、S-055、S-056 五個畫面規格與 S-023 的兩項說明與驗收，使 MS-UX-051、053～056 的驗收指向不存在的章節；rc.2 從 `7d625bc` 原文還原（`docs/SAI.md` 第 19.6 節）。rc.2 沒有新增或刪除需求 ID（仍是 139 條）；新增的是 API 端點 EP-F6、EP-F7 與 P11 測試 OB-T18～OB-T23。需求列與規格、驗收的一致性由 repo 內的檢查器 `tools/sai_check/` 對照基準 `7d625bc` 驗證。每一項審核發現到需求與驗收的對照在任務紀錄 `sai-review/MS-final-mapping.md`（不屬規格）。rc.3 依 rc.2 最終審查 MS-RC2-REVIEW 與 Chief Auditor 2026-12-15 指示新增 1 條 MS-BE-046（帳號復原，M1 Must），需求共 140 條；新增 API 端點 EP-A13～EP-A16、EP-C6、EP-U10，P11 測試 OB-T24～OB-T26，安全不變式 SI-7；沒有刪除或降級任何需求（`docs/SAI.md` 第 19.7 節）。檢查器另以 rc.2 內容 `65946e2` 為第二個比較基準。「K16」等指 `docs/SAI.md` 第 17 節衝突表；「PX-14」等指附錄 P 第 P10 節。

## 1. 需求 → J、計劃書、畫面、phase、驗收

| ID | 優先 | Phase | J | 計劃書章節／Owner 決定 | 畫面 | 驗收種類與位置 |
| --- | --- | --- | --- | --- | --- | --- |
| MS-PRD-001 | Must | M1 | 全部 | §25.9 M1；Owner 決定 2 | 全部 | auto＋review |
| MS-PRD-002 | Must | M1b | J6 | 附錄 P1.5 MVP 第 4 項；Owner 2026-12-13（商用定位） | S-056 | review |
| MS-PRD-003 | Must | M3 | J5 | §7 對帳；§25.9 M3 | S-016 | auto＋review |
| MS-PRD-004 | Must | M5 | — | §2 部署；§21；§25.9 M5 | — | review |
| MS-PRD-005 | Must | 全部 | — | SAI 第 2 節、第 14 節第 6 條 | 全部 | review |
| MS-PRD-006 | Must | M6 | J1～J10、J12、J13 | §25.9 M6；附錄 P 新增（P1.8 驗證計畫；PX-15） | 全部 | user（附錄 P 第 P1.8 節判定規則） |
| MS-PRD-007 | Must | M5 | — | 附錄 P PX-4 | — | review |
| MS-PRD-008 | Should | M5 | — | 附錄 P1.5 採購門檻【假設】 | — | review |
| MS-PRD-009 | Must（SAML）／Should（SCIM） | M5 | J1 | §5 角色；§25.9 M1 身分（延伸） | S-010、S-023 | auto |
| MS-PRD-010 | Must | M5 | — | 附錄 P PX-5 | S-023 | auto＋review |
| MS-PRD-011 | Must | M5 | J10 | §15 LLM 使用邊界 | S-022、S-023 | review |
| MS-PRD-012 | Must | M1（API 與 CLI）／M1b（S-060 畫面）／M5（試用到期流程） | J11 | Owner 決定 2；Owner 2026-12-13（商用定位）；附錄 P 新增（P1.7）；PX-10、PX-13 | S-060、S-010 | auto |
| MS-PRD-013 | Must | M5 | J11 | §10 保留政策（延伸）；§21（備份失效）；Owner 決定 2；附錄 P 新增（P1.7）；PX-13 | S-060 | auto＋review |
| MS-PRD-014 | Must | M5 | J12 | §17 稽核（延伸）；Owner 決定 2；附錄 P 新增（P1.7） | S-061、S-060、S-020 | auto |
| MS-PRD-015 | Must | M3 | J4、J6 | §25.9 M3（接授權的真實供應商資料與用量收集、帳單匯入）；§25.2；§25.4；§1 Gateway 規則的範圍見 K3；附錄 P 新增（P1.9） | S-056、S-023、S-016、S-009、S-013、S-018 | auto |
| MS-PRD-016 | Must | M5 | 全部 | 附錄 P 新增（P1.8 驗證計畫的資料來源）；Owner 2026-12-13（商用定位）；§15 資料外送邊界（延伸） | S-023 | auto |
| MS-PRD-017 | Should | M1（M1～M4 每個閘門） | — | 附錄 P 新增（MS-R4 F1-1）；Owner 2026-12-13（商用定位，延伸）；MS-PRD-005 | — | review |
| MS-UX-001 | Must | M1b | J1～J8 | §5 角色與資料域 | 全部（導覽） | auto |
| MS-UX-002 | Must | M1b | J1～J8 | 附錄 P2.2 | 全部（導覽） | auto |
| MS-UX-003 | Should | M1b | J4 | —（附錄 P 新增） | 頂列 | auto |
| MS-UX-004 | Should | M1b | J4、J8 | §19 列表篩選 | 全部列表 | auto |
| MS-UX-009 | Must | M1b | J1、J4 | §4 成本 Dashboard；§10 Dashboard 只查 summary | S-009 | auto＋review（規格 §S-009 驗收門檻） |
| MS-UX-010 | Must | M1 | J1 | §25.9 M1 身分；§19 POST /auth/login；附錄 P 新增（主網域「找到你的組織」，PX-14） | S-010 | auto＋review（規格 §S-010 驗收門檻） |
| MS-UX-011 | Must | M1b | J1 | §6 額度；§19 GET /me | S-011 | auto＋review（規格 §S-011 驗收門檻） |
| MS-UX-012 | Must | M1b | J2、J3 | §4 申請與多層審核；§19 approval-requests；審核發現 F M-1 | S-012A、S-012B（審核鏈來自 S-059） | auto＋review（規格 §S-012A、§S-012B 驗收門檻） |
| MS-UX-013 | Must | M2 | J4 | §7 雙軌成本；§25.1；§25.6 | S-013 | auto＋review（規格 §S-013 驗收門檻） |
| MS-UX-014 | Must | M2 | J4、J5 | §6 預算；§25.5 參考案例 1、2 | S-014 | auto＋review（規格 §S-014 驗收門檻） |
| MS-UX-015 | Must | M2 | J4 | §4 AI 付費帳號與 license；§25.2 資源池；§25.5 | S-015 | auto＋review（規格 §S-015 驗收門檻） |
| MS-UX-016 | Must | M3 | J5 | §7 對帳；§25.6 帳單 | S-016 | auto＋review（規格 §S-016 驗收門檻） |
| MS-UX-017 | Must | M1b | J6、J7 | §13 API Key 安全；§19 api-keys；§25.7 | S-017 | auto＋review（規格 §S-017 驗收門檻） |
| MS-UX-018 | Must | M1b | J4 | §6 權限與額度衝突規則 | S-018 | auto＋review（規格 §S-018 驗收門檻） |
| MS-UX-019 | Must | M1b | J7 | §13 停用主要 key；§16；§23 雙重防護 | S-019 | auto＋review（規格 §S-019 驗收門檻） |
| MS-UX-020 | Must | M1b | J8、J12 | §17 audit_logs；MS-PRD-014（平台支援動作） | S-020 | auto＋review（規格 §S-020 驗收門檻） |
| MS-UX-021 | Must | M4 | J9 | §25.8；Owner 決定 5；§25.9 M4 | S-021 | auto＋review（規格 §S-021 驗收門檻） |
| MS-UX-022 | Should | M1b | J10 | §1 一句話原則；§15 | S-022 | auto＋review（規格 §S-022 驗收門檻） |
| MS-UX-023 | Must | M1b | J6 | §4 使用者、部門、角色管理 | S-023、S-023A、S-023B、S-023C、S-023D | auto＋review（規格 §S-023、§S-023A～§S-023D 驗收門檻） |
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
| MS-UX-054 | Must | M1 | J6 | §25.7 第 1～5 步（第 3 步由 Owner 核准；改由租戶擁有者核准是 K16 提議）；§25.9 M1；Owner 決定 1 | S-054 | auto＋review（規格 §S-054 驗收門檻） |
| MS-UX-055 | Must | M1b（存取紀錄）／M4（個人效率） | J1、J9 | §25.8；Owner 決定 5；§25.9 驗收 10 | S-055 | auto＋review（規格 §S-055 驗收門檻） |
| MS-UX-056 | Must | M1b | J6 | 附錄 P MS-PRD-002 | S-056 | auto＋review（規格 §S-056 驗收門檻） |
| MS-UX-057 | Must | M1b | J3、J7 | §16 告警類型（通知） | S-057 | auto＋review（規格 §S-057 驗收門檻） |
| MS-UX-058 | Must | M1b | J7 | §13 雙人覆核；§23 | S-058 | auto＋review（規格 §S-058 驗收門檻） |
| MS-UX-059 | Must | M1b | J2、J3 | §4 申請與多層審核 | S-059 | auto＋review（規格 §S-059 驗收門檻；附錄 P 第 P6.11 節驗收表） |
| MS-UX-060 | Must | M1b（租戶列表、建立）／M5（生命週期動作、支援 session） | J11、J12 | Owner 決定 2；附錄 P 新增（P1.7、P2.3） | S-060 | auto＋review（規格 §S-060 驗收門檻） |
| MS-UX-061 | Must | M5 | J12 | 附錄 P 新增（P1.7 支援存取規則）；§17 稽核（延伸） | S-061 | auto（規格 §S-061 驗收門檻） |
| MS-UX-062 | Must | M1b（用途登記頁籤）／M4（疑似違規調查頁籤） | J13 | §25.8（疑似違規只是調查訊號、不自動懲處）；§25.9 M4（用途治理）；Owner 決定 5；SAI 第 15 節第 10 項 | S-062、S-055、S-050 | auto＋review（規格 §S-062 驗收門檻） |
| MS-FE-001 | Must | M1b | 全部 | §19 API 規格 | — | auto |
| MS-FE-002 | Must | M1 | J1 | §25.10（同源，不改 allow_credentials）；§25.9 M1 身分 | S-010 | auto |
| MS-FE-003 | Must | M1b | J1～J8 | §5 角色與資料域 | 全部 | auto |
| MS-FE-004 | Should | M1b | 全部 | —（附錄 P 新增） | 全部 | review |
| MS-FE-005 | Must | M1b | 全部 | —（附錄 P 新增） | 全部 | auto |
| MS-FE-006 | Must | M1b | J1～J13 | §20 測試與驗收矩陣 | 全部 | auto（J9～J13 自各自 phase 閘門起） |
| MS-FE-007 | Must | M1b（實驗室指標）／M5（真實使用者指標） | J4 | §2 SLO（Dashboard） | S-009、S-013、S-012B | auto |
| MS-FE-008 | Must | M1b | J4、J8 | §10 查詢策略 | S-052、S-020 | auto |
| MS-FE-009 | Should | M1b | 全部 | §17 可觀測性 | — | auto |
| MS-FE-010 | Must | M1b | — | M0 S4、T1（延續） | — | auto |
| MS-FE-011 | Must | M1b | — | §13 前端不可取得完整 key（延伸） | — | auto（含 CSP 報告陽性測試，EP-X1） |
| MS-FE-012 | Must | M1b | — | §2 部署 | — | auto |
| MS-FE-013 | Must | M1b | J1～J8 | —（附錄 P 新增） | 全部 | auto |
| MS-FE-014 | Should | M1b | J10 | §15 | S-022 | auto |
| MS-BE-001 | Must | M1b | — | §19 API 規格基準（路徑前綴與棄用期是 K17 提議；公開註冊關閉是 K18） | S-023 | auto＋review |
| MS-BE-002 | Must | M1b | — | §19 | — | auto |
| MS-BE-003 | Must | M1b | 全部 | §14 標準錯誤格式與 provider error mapping | 全部（錯誤狀態） | auto |
| MS-BE-004 | Must | M1b | J4、J8 | §19 列表 API 必須支援項目（游標分頁是 K17 提議） | 全部列表 | auto |
| MS-BE-005 | Must | M1b | J2、J3 | §3 冪等；§11（Gateway 永久去重；一般 API 保存 24 小時是附錄 P 新增） | S-012A | auto |
| MS-BE-006 | Must | M1b | J6 | §13 顯示與存取限制 | S-017 | auto |
| MS-BE-007 | Should | M3 | J5 | —（附錄 P 新增） | S-023 | auto |
| MS-BE-010 | Must | M1 | 全部 | §25.9 M1；Owner 決定 2；§25.3 身分唯一鍵（P6.10 第 6 步） | — | auto（附錄 P 第 P6.10 節驗收表） |
| MS-BE-011 | Must | M1 | 全部 | §5；§20 Manager 不能查其他部門；§25.9 M1「審批跨部門可讀」先修（F M-1 回歸測試在本條驗收）；M0 第 6 輪發現 | S-018、S-023、S-012B | auto |
| MS-BE-012 | Must | M1 | J1 | M0 S1（M0 修）；§25.9 M1 身分 | S-010 | auto |
| MS-BE-013 | Must | M1 | J1 | §25.9 M1 身分 | S-010、S-023 | auto |
| MS-BE-014 | Must | M1 | J1 | §25.9 M1 身分 | S-010 | auto |
| MS-BE-015 | Must（資料範圍）／Should（外部模型） | M1b | J10 | §1；§5 scope filter；§15 | S-022 | auto（P6.5 驗收） |
| MS-BE-016 | Must | M1 | J1 | §25.9 M1 身分 | S-010、S-023A | auto（P6.6 驗收 1～6） |
| MS-BE-017 | Must | M1 | J1 | §25.9 M1 身分；§25.7 | S-023 | auto（P6.7 驗收） |
| MS-BE-018 | Must | M1b | J7 | §13；§23 | S-017、S-019、S-058 | auto |
| MS-BE-019 | Must | M1 | J1、J9 | §25.8；Owner 決定 5；§25.9 驗收 10 | S-055 | auto |
| MS-BE-020 | Must | M1 | — | §25.6 遷移；M0 R2 | — | auto |
| MS-BE-021 | Must | M2 | J5、J8 | §2 Background Jobs；§10 彙總任務；§18 | S-050、S-053 | auto（P6.8 驗收） |
| MS-BE-022 | Must | M2 | J4、J5 | §7 精度；§25.5 捨入 | S-014 | auto |
| MS-BE-023 | Must | M1b | — | §17 每個請求必帶欄位 | — | auto |
| MS-BE-024 | Must | M1b | J8 | §17 audit_logs | S-020 | auto |
| MS-BE-025 | Must | M5 | — | §23 上線門檻（延伸） | — | review |
| MS-BE-026 | Must | M1b | J2、J3 | §4 申請與多層審核 | S-059、S-012A、S-012B | auto（附錄 P 第 P6.11 節驗收表） |
| MS-BE-027 | Must | M1 | J11、J12 | §5 角色與資料域（延伸）；Owner 決定 2 | S-060、S-061 | auto |
| MS-BE-028 | Must | M1 | J1 | §25.9 M1 身分；Owner 決定 2；M0 C2 不變（M1 起生效）；K18 | S-010、S-023 | auto |
| MS-BE-029 | Must（基準）／Could（逐租戶金鑰） | M5 | — | §13 金鑰加密（延伸）；§21 備份；§23；PX-11 | — | auto＋review（附錄 P 第 P6.12 節） |
| MS-BE-030 | Must | M1b | 全部 | §19 API 規格基準（K17） | 全部 | auto（附錄 P 第 P6.9 節） |
| MS-BE-031 | Must | M1 | J1 | §25.9 M1 租戶隔離與身分；Owner 決定 2；附錄 P 新增（P6.10 認證前的租戶解析） | S-010 | auto（附錄 P 第 P6.10 節驗收表） |
| MS-BE-032 | Must | M1 | J1 | §25.9 M1 身分；§25.10 CORS（K20）；Owner 決定 2；PX-14 | S-010、S-023、S-056、S-060 | auto（附錄 P 第 P6.13 節驗收表） |
| MS-BE-033 | Must | M4 | J13 | §25.8；§25.9 M4（用途治理）；Owner 決定 5 | S-062、S-055 | auto |
| MS-BE-034 | Must | M1 | J6、J10 | §13 API Key 安全（延伸）；§15 LLM 使用邊界（延伸）；§25.9 M1 租戶隔離（延伸）；附錄 P 新增（P11；MS-R4 F4-1；Chief Auditor 2026-12-13 第 2 節） | — | auto（P11 OB-T16） |
| MS-BE-035 | Must | M1 | J6、J10 | §25.9 M1 租戶隔離（延伸）；§15；附錄 P 新增（P11；MS-R4 F4-1；Chief Auditor 2026-12-13 第 2 節） | S-017、S-023 | auto（P11 OB-T01～OB-T11、OB-T18、OB-T21） |
| MS-BE-036 | Must | M1 | J6 | §25.9 M1 租戶隔離（延伸）；附錄 P 新增（P11；MS-R4 F4-1；Chief Auditor 2026-12-13 第 2 節） | S-017、S-023C、S-023D | auto（P11 OB-T01～OB-T04、OB-T10、OB-T11） |
| MS-BE-037 | Must | M1 | J6 | §25.9 M1 租戶隔離（延伸）；附錄 P 新增（P11；MS-R4 F4-1；Chief Auditor 2026-12-13 第 2 節） | — | auto（P11 OB-T05、OB-T06、OB-T20、OB-T22） |
| MS-BE-038 | Must | M1 | J6 | §25.9 M1 租戶隔離（延伸）；附錄 P 新增（P11；MS-R4 F4-1；Chief Auditor 2026-12-13 第 2 節） | — | auto（P11 OB-T07） |
| MS-BE-039 | Must | M1 | J6、J10 | §13 API Key 安全（延伸）；§15；附錄 P 新增（P11；MS-R4 F4-1；Chief Auditor 2026-12-13 第 2 節） | — | auto（P11 OB-T12） |
| MS-BE-040 | Must | M1（部署設定與預備環境）／M5（正式環境證明） | — | §2 部署（延伸）；§23 上線門檻（延伸）；附錄 P 新增（P11；MS-R4 F4-1；Chief Auditor 2026-12-13 第 2 節） | — | auto＋review（P11 OB-T14、OB-T19、OB-T22） |
| MS-BE-041 | Must | M1 | J6 | §14 錯誤規範（逾時）；附錄 P 新增（P11；MS-R4 F4-1；Chief Auditor 2026-12-13 第 2 節） | — | auto（P11 OB-T08、OB-T09、OB-T13） |
| MS-BE-042 | Must | M1（契約）／M3（企業私網連接器） | J6 | Owner 決定 2（多租戶）；附錄 P PX-5、PX-16；附錄 P 新增（P11；MS-R4 F4-1；Chief Auditor 2026-12-13 第 2 節） | S-017、S-023 | auto（P11 OB-T15、OB-T21） |
| MS-BE-043 | Must | M1 | — | §20 測試與驗收矩陣（延伸）；附錄 P 新增（P11；MS-R4 F4-1；Chief Auditor 2026-12-13 第 2 節） | — | review＋auto（P11 OB-T16、OB-T23） |
| MS-BE-044 | Must | M1 | J7 | §16 告警；§17 稽核；附錄 P 新增（P11；MS-R4 F4-1；Chief Auditor 2026-12-13 第 2 節） | S-019、S-020 | auto（P11 OB-T17） |
| MS-BE-045 | Must | M1 | — | §25.9 M1（「先修 M0 最終審核找到的 3 項」之一：compose 埠綁定）；`docs/SAI.md` 第 16.6 節 | — | auto＋review |
| MS-BE-046 | Must | M1 | J1 | §25.9 M1 身分；附錄 P 新增（P6.14 帳號復原；Chief Auditor 2026-12-15、MS-RC2-REVIEW F-1）；`docs/SAI.md` 第 20.2 節 SI-7 | S-010、S-023A | auto（P6.14 驗收） |
| MS-NFR-001 | Must | M5 | — | §2 SLO | — | auto＋review（負載測試含出口代理一跳，P11 MS-BE-040） |
| MS-NFR-002 | Must | M2 | J4 | §2 Dashboard summary；其餘附錄 P 新增（推導） | S-009、S-013 | auto |
| MS-NFR-003 | Must（M2：全平台 50 req/s）／Should（M5：全平台 150 req/s） | M2／M5 | — | §2 寫入能力（讀成全平台總量，K21）；PX-3 | — | auto（附錄 P 第 P7.5 節） |
| MS-NFR-004 | Must | M1b | — | §17 核心指標 | — | auto＋review |
| MS-NFR-005 | Must | M5 | J7 | §16 告警風暴控制 | S-050 | auto |
| MS-NFR-006 | Must | M5 | — | §21 備份與災難復原；§23 | — | review |
| MS-NFR-007 | Must | M5 | — | §25.9 M5 | — | auto |
| MS-NFR-008 | Must | M5 | — | §10 保留政策；§18 expires_at | S-023、S-055 | auto |
| MS-NFR-009 | Must | M1b（配額）／M5（負載證明） | 全部 | §2 SLO（多租戶延伸）；Owner 決定 2 | S-053、S-022 | auto |
| MS-NFR-010 | Must | M1b | J3、J7 | §16（通知） | S-057 | auto |
| MS-NFR-011 | Must | M5 | — | §16 告警（延伸）；§23；PX-13 | 狀態頁 | review＋auto |
| MS-NFR-012 | Must | M5 | — | §2 SLO（延伸，只定 Gateway 99.9%）；PX-13 | — | auto＋review |
| MS-NFR-013 | Should | M5 | — | 附錄 P 新增（PX-4、PX-5 的成本輸入）；§2 基礎設施（延伸） | S-060（平台端報告） | review＋auto |
| MS-NFR-014 | Must | M2（Gateway 路徑）／M3（用量來源路徑） | J4 | §2 非功能（延伸）；§16 告警；§17 可觀測性；附錄 P 新增（MS-R4 F5-1） | S-009、S-013 | auto |
| MS-QA-001 | Must | 每個 phase | 全部 | SAI 第 10 節；§25.9 | — | review |
| MS-QA-002 | Must | 每個 phase | 全部 | §20；M0 T2、R3（延續） | — | auto |
| MS-QA-003 | Must | M1b 起每個 phase | 全部 | Owner 2026-12-13（頂級水準） | 全部 | review |
| MS-QA-004 | Must | M6 | J1～J8 | §25.9 M6；Owner 2026-12-13 | 全部 | user |
| MS-QA-005 | Must | M5 | — | §23（延伸） | — | review |
| MS-QA-006 | Must | 每個 phase | — | SAI 第 11 節 | — | review |

## 2. J1～J13 → 畫面與需求

### 2.1 每個工作的專屬需求

| J | 工作 | 畫面路徑 | 關鍵驗收門檻 | 專屬需求 ID |
| --- | --- | --- | --- | --- |
| J1 | 第一次登入，知道自己能用什麼 | S-010 → S-009 → S-011 | 登入後 ≤ 1 次點擊到「我的 API 存取」；內部測試中位數 ≤ 90 秒；未受邀建立帳號 0 筆 | MS-PRD-009、MS-BE-028、MS-UX-009、MS-UX-010、MS-UX-011、MS-UX-055、MS-FE-002、MS-BE-012、MS-BE-013、MS-BE-014、MS-BE-016、MS-BE-017、MS-BE-019、MS-BE-031、MS-BE-032、MS-BE-046 |
| J2 | 申請新模型或提高額度 | S-011 → S-012A | ≤ 3 步送出；審核者 ≤ 10 秒收到通知；送出前看到完整審核鏈 | MS-UX-012、MS-UX-059、MS-BE-005、MS-BE-026 |
| J3 | 審核申請（含多層審核） | S-057 → S-012B；規則在 S-059 | 通知到核准每層 ≤ 2 次點擊（1280px 與 360px）；少一層就生效 0 次 | MS-UX-012、MS-UX-034、MS-UX-057、MS-UX-059、MS-BE-005、MS-BE-026、MS-NFR-010 |
| J4 | 這個月花多少、花在哪 | S-009 → S-013 → S-052（不經 Gateway 時資料由 S-023 資料來源或 S-016 匯入） | ≤ 3 層到單筆；畫面合計＝API＝帳本，差異 0；標籤錯誤 0；不設 Gateway 時 24 小時內首頁出現本月花費 | MS-PRD-015、MS-UX-003、MS-UX-004、MS-UX-009、MS-UX-013、MS-UX-014、MS-UX-015、MS-UX-018、MS-UX-024、MS-UX-032、MS-UX-042、MS-UX-052、MS-FE-007、MS-FE-008、MS-BE-004、MS-BE-022、MS-NFR-002、MS-NFR-014 |
| J5 | 月底對帳 | S-016（① 匯入 → ② 比對 → ③ 處理差異 → ④ 匯出）→ S-053 | 匯入到匯出 ≤ 4 步；重複匯入新增 0 列；差異 > 0.01 的列 100% 列出 | MS-PRD-003、MS-UX-014、MS-UX-016、MS-UX-024、MS-UX-032、MS-UX-053、MS-BE-007、MS-BE-021、MS-BE-022 |
| J6 | 新增供應商帳號與金鑰 | S-056 → S-017 | 精靈 ≤ 5 步；完整金鑰外洩 0 次 | MS-PRD-002、MS-UX-017、MS-UX-023、MS-UX-051、MS-UX-054、MS-UX-056、MS-BE-006、MS-BE-034、MS-BE-035、MS-BE-036、MS-BE-037、MS-BE-038、MS-BE-039、MS-BE-041、MS-BE-042 |
| J7 | 處理疑似外洩的金鑰 | S-057 或 S-050（深連結）→ S-019（確認框自動開啟） | 告警到停用 ≤ 2 次點擊（含確認）；停用後 ≤ 5 秒 Gateway 拒絕 | MS-UX-017、MS-UX-019、MS-UX-034、MS-UX-036、MS-UX-050、MS-UX-057、MS-UX-058、MS-BE-018、MS-NFR-005、MS-NFR-010、MS-BE-044 |
| J8 | 提供稽核證據 | S-020 → S-053 | 證據包整包雜湊可重算一致；AUDITOR 寫入 0 次 | MS-UX-004、MS-UX-020、MS-UX-053、MS-FE-008、MS-BE-004、MS-BE-021、MS-BE-024 |
| J9 | 了解 AI 是否值得 | S-021、S-055 | 無證據時顯示「未定義／沒有證據」，估算數字 0 處 | MS-UX-021、MS-UX-024、MS-UX-055、MS-BE-019 |
| J10 | 用自然語言問問題 | S-022 | 範圍外數字 0；注入改變範圍 0；寫入 0 | MS-PRD-011、MS-UX-022、MS-FE-014、MS-BE-015、MS-BE-034、MS-BE-035、MS-BE-039 |
| J11 | 開通與管理租戶（我方平台營運） | S-060 | 建立租戶 1 個表單、≤ 2 分鐘；生命週期動作同一人提出與核准 0 次；主控台出現租戶業務資料 0 個 | MS-PRD-012、MS-PRD-013、MS-UX-060、MS-BE-027 |
| J12 | 授權與檢視支援存取 | S-061 → S-020 | 建立授權 ≤ 3 次點擊；撤銷 ≤ 2 次（含確認）、≤ 60 秒生效；客戶可見動作數與平台紀錄差 0 | MS-PRD-014、MS-UX-060、MS-UX-061、MS-UX-020、MS-BE-027 |
| J13 | 處理疑似違規用途訊號（不懲處） | S-050 → S-062；當事人 S-055 | 告警到「標記為調查中」≤ 2 次點擊；未填原因看到個人資料 0 次；懲處類寫入 0 處 | MS-UX-062、MS-BE-033、MS-UX-050、MS-UX-055、MS-BE-019 |

### 2.2 所有工作共用的橫向需求

下列需求適用於所有（或 J1～J8 全部）工作，不在 2.1 逐列重複：

MS-PRD-001、MS-PRD-006、MS-UX-001、MS-UX-002、MS-UX-030、MS-UX-031、MS-UX-033、MS-UX-035、MS-UX-037、MS-UX-040、MS-UX-041、MS-FE-001、MS-FE-003、MS-FE-004、MS-FE-005、MS-FE-006、MS-FE-009、MS-FE-013、MS-BE-003、MS-BE-010、MS-BE-011、MS-BE-030、MS-NFR-009、MS-PRD-016、MS-QA-001、MS-QA-002、MS-QA-003、MS-QA-004

## 3. 各 phase、各優先級的需求數

Phase 依需求表「Phase」欄的第一個標記計算（例如「M1b（配額）／M5（負載證明）」算在 M1b）。混合優先級（例如「Must（SAML）／Should（SCIM）」）算在 Must。

| Phase（第一個標記） | 需求數 | Must | Should | Could |
| --- | --- | --- | --- | --- |
| M1 | 32 | 31 | 1 | 0 |
| M1b | 65 | 57 | 8 | 0 |
| M2 | 10 | 9 | 0 | 1 |
| M3 | 4 | 3 | 1 | 0 |
| M4 | 2 | 2 | 0 | 0 |
| M5 | 21 | 19 | 2 | 0 |
| M6 | 2 | 2 | 0 | 0 |
| 全部 | 1 | 1 | 0 | 0 |
| 每個 phase | 3 | 3 | 0 | 0 |
| 合計 | 140 | 127 | 12 | 1 |

**對 M1 閘門的影響（Owner 待決 PX-6）**：§25.9 核准的 M1 範圍在附錄 P 對應 32 條（標 `M1`；第 3 輪後新增的 MS-BE-031 認證前租戶解析、MS-BE-032 租戶網址模型，以及 v1.2.0-rc.1 新增的出站安全 MS-BE-034～044 都直接支撐 §25.9 M1 的租戶隔離與身分；MS-BE-045 compose 埠綁定是 §25.9 M1 列的先修項；rc.3 新增的 MS-BE-046 帳號復原屬 §25.9 M1 身分，補上本機帳號與 MFA 遺失時的安全復原；MS-PRD-017 探索紀錄是 Should）。v1.1.0 是 18 條，增加的 14 條都來自 MS-R4、Chief Auditor 2026-12-13 與 2026-12-15 的發現，不是放寬也不是無關需求。若把 `M1b` 的 65 條全部併入 M1（PX-6 選項 A），M1 閘門要驗收的附錄 P 需求會從 32 條變 97 條，約 3.0 倍。建議選項 B（獨立 UX 閘門），見附錄 P 第 P10 節。

## 4. 計劃書章節 → 附錄 P 需求（反向覆蓋）

| 計劃書章節 | 主題 | 對應的附錄 P 需求 |
| --- | --- | --- |
| §1 | 系統定位與設計原則 | MS-UX-022、MS-BE-015、MS-PRD-015（「所有 LLM 請求必須經過 Gateway」只適用經 Gateway 的請求，非 Gateway 資料來源只能監控，K3）（「公司內部」定位擴為多租戶商用產品屬 Owner 決定 2 與 Owner 2026-12-13，對照列 `docs/SAI.md` 第 17 節 K19） |
| §2 | 技術架構與非功能需求 | MS-PRD-004、MS-FE-004、MS-FE-007、MS-FE-012、MS-BE-021、MS-NFR-001、MS-NFR-002（1 萬使用者上限【假設，PX-16】）、MS-NFR-003（§2 峰值讀成全平台總量，K21；附錄 P 第 P7.5 節）、MS-NFR-009、MS-NFR-012、MS-NFR-013、MS-NFR-014（資料新鮮度） |
| §3 | 核心流程 | MS-BE-005（另：由 M0 與 M2 的財務契約驗收（`docs/SAI.md` 第 6、7 節、§25.9 M2），不屬附錄 P） |
| §4 | 功能範圍 | MS-UX-009、MS-UX-012、MS-UX-015、MS-UX-023（S-023A～D）、MS-UX-050、MS-UX-051、MS-UX-059、MS-BE-026（申請與多層審核） |
| §5 | 角色、資料域、scope filter | MS-PRD-009、MS-UX-001、MS-FE-003、MS-BE-011、MS-BE-015、MS-BE-027、MS-BE-028 |
| §6 | 權限與額度衝突 | MS-UX-011、MS-UX-014、MS-UX-018 |
| §7 | 成本與帳務 | MS-PRD-003、MS-UX-013、MS-UX-016、MS-UX-024、MS-UX-032、MS-BE-022 |
| §8 | 資料模型 | —（資料模型由 §25.3 管，附錄 P 不另定） |
| §9 | model_prices 版本一致性 | MS-UX-051 |
| §10 | 分區與保留 | MS-UX-009、MS-UX-052、MS-FE-008、MS-BE-021、MS-NFR-008、MS-PRD-013 |
| §11 | Idempotency 與重試 | MS-BE-003（504 不盲重送，K22）、MS-BE-005（Gateway 依 §11 永久去重；一般 API 的 `Idempotency-Key` 保存 24 小時與唯一範圍是附錄 P 新增）（另：預留與重試的財務正確性另屬 M2 契約） |
| §12 | Budget Reservation 狀態機 | —（屬 M2 財務契約（§25.9 M2「保守預留」），附錄 P 只在 S-052 顯示預留狀態） |
| §13 | API Key 安全與高風險操作 | MS-UX-017、MS-UX-019、MS-UX-035、MS-UX-036、MS-UX-058、MS-FE-011、MS-BE-006、MS-BE-018、MS-BE-029、MS-BE-034～044（出站連線安全，附錄 P 第 P11 節；延伸 §13 金鑰安全到出站憑證隔離） |
| §14 | Gateway 錯誤規範 | MS-UX-031、MS-BE-003（504 與 §11 的取捨，K22）、MS-BE-041（`OUTBOUND_*` 錯誤碼） |
| §15 | LLM 使用邊界 | MS-PRD-011、MS-UX-022、MS-FE-014、MS-BE-015、MS-BE-034、MS-BE-039（助理模型呼叫經受控出站元件，OB-P02） |
| §16 | 告警 | MS-UX-019、MS-UX-050、MS-UX-057、MS-NFR-005、MS-NFR-010、MS-NFR-011、MS-NFR-014（新鮮度告警）、MS-BE-044（出站拒絕告警） |
| §17 | 可觀測性與稽核 | MS-UX-020、MS-UX-052、MS-FE-009、MS-BE-023、MS-BE-024、MS-NFR-004、MS-PRD-014、MS-UX-061、MS-BE-044（出站稽核）、MS-NFR-014（新鮮度指標）、MS-FE-011（CSP 報告，EP-X1） |
| §18 | 匯出治理 | MS-UX-053、MS-BE-021、MS-NFR-008 |
| §19 | API 規格基準 | MS-UX-004、MS-UX-010、MS-UX-011、MS-UX-012、MS-UX-017、MS-FE-001、MS-BE-001、MS-BE-002、MS-BE-004、MS-BE-030（`/api/v1` 前綴、游標分頁、棄用期是 K17 提議；「所有列表 API 必須支援 pagination」：附錄 P 第 P6.9.2 節所有列表端點都用游標分頁，唯一例外 EP-M2 全域搜尋列在 K17） |
| §20 | 測試與驗收矩陣 | MS-FE-006、MS-BE-011、MS-QA-002（另：各條必測項另屬既有與各 phase 驗收） |
| §21 | 備份與災難復原 | MS-PRD-004、MS-NFR-006（含區域故障，PX-12）、MS-BE-029（備份加密）、MS-PRD-013（備份失效日） |
| §23 | 上線門檻 | MS-UX-019、MS-UX-036、MS-UX-058、MS-BE-018、MS-BE-025、MS-BE-029、MS-NFR-006、MS-NFR-011、MS-QA-005 |
| §24 | V1.1 實作落地策略 | —（屬實作策略，不另立需求；「可執行的嚴謹骨架」「先釘死資料正確性與安全性」「可測試接口與可觀測欄位」由 MS-QA-001、MS-QA-002、MS-BE-023、MS-NFR-004 間接覆蓋；「保留演進到 ClickHouse／Kubernetes 的路徑」由 P6.8 判斷條件與 MS-NFR-003 的 M5 容量目標間接覆蓋） |
| §25.1 | 不變式 | MS-UX-013、MS-UX-024、MS-PRD-015（第 2、11 條：多來源不重複計算） |
| §25.2 | 契約（同一本帳） | MS-PRD-015、MS-UX-015 |
| §25.3 | 資料模型（身分唯一鍵） | MS-BE-010（附錄 P 第 P6.10 節第 6 步：既有表改含租戶的唯一鍵；§25.3 新表照原文） |
| §25.4 | 量測與歸屬 | MS-UX-024、MS-UX-052、MS-PRD-015（非 Gateway 來源的歸屬標籤） |
| §25.5 | 共享訂閱與分攤 | MS-UX-014、MS-UX-015、MS-UX-024、MS-BE-022 |
| §25.6 | 財務權威與遷移 | MS-UX-013、MS-UX-016、MS-UX-024、MS-BE-020 |
| §25.7 | 憑證治理 | MS-UX-017、MS-UX-054（第 3 步核准者依原文為 Owner；K16 提議）、MS-BE-017 |
| §25.8 | 任務、產出與價值 | MS-UX-021、MS-UX-055、MS-BE-019、MS-UX-062、MS-BE-033（疑似違規只是調查訊號、由人決定、不自動懲處） |
| §25.9 | Phase 驗收 | MS-PRD-001、MS-PRD-003、MS-PRD-004、MS-PRD-006、MS-PRD-009、MS-UX-010、MS-UX-021、MS-UX-054、MS-UX-055、MS-FE-002、MS-BE-010、MS-BE-012、MS-BE-013、MS-BE-014、MS-BE-016、MS-BE-017、MS-BE-019、MS-BE-027、MS-BE-028、MS-BE-031、MS-BE-032、MS-BE-046（M1 身分：帳號復原）、MS-BE-034～044（M1 租戶隔離：出站不得跨租戶或碰到平台基礎設施）、MS-BE-045（M1 先修項 compose 埠綁定，`docs/SAI.md` 第 16.6 節）、MS-PRD-017（每個閘門的探索紀錄）、MS-PRD-015（M3）、MS-UX-062、MS-BE-033（M4）、MS-NFR-007、MS-QA-001、MS-QA-004 |
| §25.10 | CORS 設定 | MS-FE-002、MS-BE-032（租戶子網域不使用萬用字元來源，K20） |
| Owner 決定 1 憑證選項 A | — | MS-UX-054 |
| Owner 決定 2 先租戶隔離 | — | MS-PRD-001、MS-PRD-012、MS-PRD-013、MS-PRD-014、MS-UX-060、MS-BE-010、MS-BE-027、MS-BE-028、MS-BE-029、MS-BE-031、MS-BE-032、MS-NFR-009 |
| Owner 決定 5 個人效率與 AI 分數 | — | MS-UX-021、MS-UX-055、MS-BE-019、MS-UX-062、MS-BE-033 |
| Owner 2026-12-13 頂級水準與商用定位 | — | MS-PRD-002、MS-PRD-006、MS-PRD-012、MS-PRD-013、MS-PRD-014、MS-PRD-015、MS-PRD-016、MS-UX-060、MS-UX-061、MS-NFR-011、MS-NFR-012、MS-NFR-013、MS-QA-003、MS-QA-004、MS-PRD-017（MS-R4 F1-1） |
| Owner 與 Chief Auditor 2026-12-13 最終候選版指示 | — | MS-BE-034～044（第 2 節出站安全）、MS-BE-045（MS-R4 F7-1）；治理第 4～6 節見 `docs/SAI.md` 第 20 節（不是附錄 P 需求） |
| Chief Auditor 2026-12-15 定點收斂指示 | — | MS-BE-046（帳號復原）、MS-BE-016（P6.6.1 已知裝置 cookie）、MS-BE-039、MS-BE-040、MS-BE-043（P11 第 5.7～5.9 節）；SI-7 見 `docs/SAI.md` 第 20.2 節 |
