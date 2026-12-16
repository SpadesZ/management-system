"""Tests and negative controls for tools/sai_check/check.py.

Run: python3 -m unittest discover -s tools/sai_check -p 'test_*.py'
Each negative control changes one file in memory (the repository is never modified)
and asserts that the checker reports the expected failure.
"""
import json
import os
import re
import unittest

import check

REPO = check.git(check.HERE, 'rev-parse', '--show-toplevel').strip()
with open(os.path.join(check.HERE, 'baseline.json'), encoding='utf-8') as f:
    CFG = json.load(f)
F = CFG['files']


def read(path):
    with open(os.path.join(REPO, path), encoding='utf-8') as f:
        return f.read()


def run(overrides):
    return check.run(REPO, overrides=overrides, cfg=CFG)


def has(res, *parts):
    return any(all(p in f for p in parts) for f in res.fails)


def remove_screen(p4, sid):
    m = re.search(r'^### %s\b.*$' % re.escape(sid), p4, re.M)
    assert m, sid
    nxt = re.search(r'^#{1,3} ', p4[m.end():], re.M)
    end = m.end() + (nxt.start() if nxt else len(p4) - m.end())
    return p4[:m.start()] + p4[end:]


def replace_once(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


class CurrentTree(unittest.TestCase):
    def test_current_tree_passes(self):
        res = run({})
        self.assertEqual(res.fails, [], '\n'.join(res.fails))


class RestoredScreens(unittest.TestCase):
    """Negative control: removing any one restored screen section must fail."""

    def test_each_restored_screen_removal_fails(self):
        p4 = read(F['p4'])
        for sid in CFG['restored_screens']:
            with self.subTest(screen=sid):
                res = run({F['p4']: remove_screen(p4, sid)})
                self.assertTrue(has(res, 'REGRESSION', 'screen_removed', sid), res.fails)
                self.assertTrue(has(res, 'SCREEN', sid, '必須還原'), res.fails)
                # the section summary must not claim PASS when the section failed
                self.assertFalse(any(p.startswith('[SCREEN]') for p in res.passes), res.passes)
                self.assertTrue(has(res, 'TRACE', sid), res.fails)
                self.assertTrue(has(res, 'SCREEN', '畫面標題 33'), res.fails)

    def test_restored_screen_must_equal_baseline(self):
        p4 = read(F['p4'])
        m = re.search(r'^### S-054\b.*$', p4, re.M)
        changed = p4[:m.end()] + '\n\n- **註**：新增一行' + p4[m.end():]
        res = run({F['p4']: changed})
        self.assertTrue(has(res, 'SCREEN', 'S-054', '逐字'), res.fails)

    def test_heading_kept_but_fields_dropped_fails(self):
        p4 = read(F['p4'])
        m = re.search(r'^### S-056\b.*$', p4, re.M)
        nxt = re.search(r'^#{1,3} ', p4[m.end():], re.M)
        hollow = p4[:m.end()] + '\n\n（見追溯表）\n\n' + p4[m.end() + nxt.start():]
        res = run({F['p4']: hollow})
        self.assertTrue(has(res, 'screen_field_removed', 'S-056'), res.fails)
        self.assertTrue(has(res, 'SCREEN', 'S-056', '缺必要欄位'), res.fails)


class References(unittest.TestCase):
    def test_dangling_screen_reference_fails(self):
        main = read(F['main'])
        res = run({F['main']: main + '\n另見 S-099。\n'})
        self.assertTrue(has(res, 'REF', 'S-099'), res.fails)

    def test_dangling_endpoint_and_test_reference_fails(self):
        p11 = read(F['p11'])
        res = run({F['p11']: p11 + '\n另見 EP-Z9 與 OB-T99。\n'})
        self.assertTrue(has(res, 'REF', 'EP-Z9'), res.fails)
        self.assertTrue(has(res, 'REF', 'OB-T99'), res.fails)

    def test_dangling_section_anchor_fails(self):
        sai = read(F['sai'])
        res = run({F['sai']: sai + '\n見附錄 P 第 P6.99 節與 P11 第 9.9 節。\n'})
        self.assertTrue(has(res, 'ANCHOR', 'P6.99'), res.fails)
        self.assertTrue(has(res, 'ANCHOR', 'P11 9.9'), res.fails)


class Requirements(unittest.TestCase):
    def _row(self, text, rid):
        return next(l for l in text.splitlines() if l.startswith('| %s |' % rid))

    def test_missing_acceptance_fails(self):
        main = read(F['main'])
        row = self._row(main, 'MS-BE-028')
        c = check.cells(row)
        blank = '| ' + ' | '.join(c[:-1] + ['']) + ' |'
        res = run({F['main']: replace_once(main, row, blank)})
        self.assertTrue(has(res, 'ACCEPTANCE', 'MS-BE-028'), res.fails)

    def test_unauthorized_requirement_removal_fails(self):
        main, p9 = read(F['main']), read(F['p9'])
        overrides = {F['main']: replace_once(main, self._row(main, 'MS-BE-028') + '\n', ''),
                     F['p9']: replace_once(p9, self._row(p9, 'MS-BE-028') + '\n', '')}
        res = run(overrides)
        self.assertTrue(has(res, 'REGRESSION', 'requirement_removed', 'MS-BE-028'), res.fails)

    def test_authorized_removal_is_accepted_only_with_complete_entry(self):
        main, p9 = read(F['main']), read(F['p9'])
        base = {F['main']: replace_once(main, self._row(main, 'MS-BE-028') + '\n', ''),
                F['p9']: replace_once(p9, self._row(p9, 'MS-BE-028') + '\n', '')}
        entry = {'id': 'AUTH-T1', 'kind': 'requirement_removed', 'target': 'MS-BE-028',
                 'owner_statement': 'test fixture only', 'evidence': 'test', 'approved_at': '2026-12-14'}
        ok = dict(base, **{CFG['owner_authorizations']: json.dumps({'schema_version': 1, 'authorizations': [entry]})})
        res = run(ok)
        self.assertFalse(has(res, 'requirement_removed', 'MS-BE-028'), res.fails)
        self.assertTrue(any('MS-BE-028' in e for e in res.excused))
        bad = dict(entry, owner_statement='')
        nok = dict(base, **{CFG['owner_authorizations']: json.dumps({'schema_version': 1, 'authorizations': [bad]})})
        res = run(nok)
        self.assertTrue(has(res, 'AUTH', 'AUTH-T1'), res.fails)
        self.assertTrue(has(res, 'requirement_removed', 'MS-BE-028'), res.fails)

    def test_priority_downgrade_fails(self):
        main = read(F['main'])
        row = self._row(main, 'MS-BE-013')
        res = run({F['main']: replace_once(main, row, row.replace('| Must |', '| Should |', 1))})
        self.assertTrue(has(res, 'requirement_weakened', 'MS-BE-013', '優先'), res.fails)

    def test_phase_postponement_fails(self):
        main = read(F['main'])
        row = self._row(main, 'MS-BE-028')
        res = run({F['main']: replace_once(main, row, row.replace('| M1 |', '| M2 |', 1))})
        self.assertTrue(has(res, 'requirement_weakened', 'MS-BE-028', 'phase'), res.fails)

    def test_fewer_acceptance_assertions_fails(self):
        main = read(F['main'])
        row = self._row(main, 'MS-BE-014')
        c = check.cells(row)
        first = c[-1].split('；auto')[0]
        res = run({F['main']: replace_once(main, row, '| ' + ' | '.join(c[:-1] + [first]) + ' |')})
        self.assertTrue(has(res, 'requirement_weakened', 'MS-BE-014', '驗收斷言'), res.fails)


class LockedContent(unittest.TestCase):
    def test_restored_s023a_phrase_removal_fails(self):
        p4 = read(F['p4'])
        res = run({F['p4']: replace_once(p4, '  7. auto：MS-BE-028 驗收全部 PASS', '  7. （略）')})
        self.assertTrue(has(res, 'phrase_removed', 'S-023A'), res.fails)

    def test_screen_field_removal_fails(self):
        p4 = read(F['p4'])
        s = p4.index('### S-022')
        k = p4.index('- **鍵盤**', s)
        e = p4.index('\n', k) + 1
        res = run({F['p4']: p4[:k] + p4[e:]})
        self.assertTrue(has(res, 'SCREEN', 'S-022', '鍵盤'), res.fails)


class Integrity(unittest.TestCase):
    def test_normative_hash_mismatch_fails(self):
        p11 = read(F['p11'])
        res = run({F['p11']: p11 + '\n'})
        self.assertTrue(has(res, 'HASH', 'P11_Outbound_Connection_Security.md'), res.fails)

    def test_preserved_plan_change_fails(self):
        path = 'docs/M0_Acceptance_Matrix.md'
        res = run({path: read(path) + '\n'})
        self.assertTrue(has(res, 'PRESERVED', path), res.fails)

    def test_activation_without_approval_fails(self):
        # v1.2.1: active_version must equal the recorded Owner approval (rc.3); pointing it at any
        # other version (the candidate under check, or the superseded rc.2) fails.
        act = read(F['active'])
        for other in (CFG['candidate_version'], 'SAI-MS v1.2.0-rc.2'):
            with self.subTest(version=other):
                res = run({F['active']: replace_once(act, '\nactive_version: "%s"' % CFG['active']['version'],
                                                     '\nactive_version: "%s"' % other)})
                self.assertTrue(has(res, 'ACTIVE', 'active_version'), res.fails)

    def test_deferred_decision_without_gate_fails(self):
        sai = read(F['sai'])
        row = next(l for l in sai.splitlines() if l.startswith('| PX-14 '))
        c = check.cells(row)
        res = run({F['sai']: replace_once(sai, row, '| ' + ' | '.join([c[0], c[1], '—'] + c[3:]) + ' |')})
        self.assertTrue(has(res, 'GATE', 'PX-14'), res.fails)


def section_text(text, start, end):
    s = re.search(start, text, re.M)
    e = re.search(end, text[s.end():], re.M)
    return text[s.start(): s.end() + e.start()]


def row(text, prefix, within=None):
    scope = within or text
    return next(l for l in scope.splitlines() if l.startswith(prefix))


def set_cell(line, i, value):
    c = check.cells(line)
    c[i] = value
    return '| ' + ' | '.join(c) + ' |'


def git_show(rev, path):
    return check.git(REPO, 'show', '%s:%s' % (rev, path))


class Rc3DeviceCookie(unittest.TestCase):
    """rc.3 (MS-RC2-REVIEW F-1): the known-device cookie rules are locked."""

    def test_device_cookie_rule_removal_fails(self):
        main = read(F['main'])
        sec = section_text(main, r'^### P6\.6\.1', r'^### P6\.7')
        r = row(main, '| 不能略過的東西 |', sec)
        res = run({F['main']: replace_once(main, r + '\n', '')})
        self.assertTrue(has(res, 'phrase_removed', 'P6.6.1', '不能略過的東西'), res.fails)

    def test_device_cookie_lifetime_extension_fails(self):
        main = read(F['main'])
        res = run({F['main']: replace_once(main, '自發放起絕對 90 天，使用不會延長', '自發放起絕對 180 天，使用時延長')})
        self.assertTrue(has(res, 'phrase_removed', 'P6.6.1', '90 天'), res.fails)
        self.assertTrue(has(res, 'phrase_reintroduced', 'P6.6.1-no-extend', '使用時延長'), res.fails)

    def test_device_cookie_skipping_mfa_fails(self):
        main = read(F['main'])
        res = run({F['main']: replace_once(main, '它不能讓任何人少做任何一步驗證。', '帶有效已知裝置 cookie 時可略過 MFA。')})
        self.assertTrue(has(res, 'phrase_reintroduced', 'P6.6.1-no-extend', '可略過 MFA'), res.fails)

    def test_device_rotation_and_cap_removal_fails(self):
        main = read(F['main'])
        res = run({F['main']: replace_once(main, '每位使用者最多 10 個有效已知裝置', '每位使用者的已知裝置數量不限')})
        self.assertTrue(has(res, 'phrase_removed', 'P6.6.1', '最多 10 個'), res.fails)


class Rc3AccountRecovery(unittest.TestCase):
    """rc.3: account recovery (MS-BE-046, P6.14, SI-7) cannot be removed or turned into a backdoor."""

    def test_ms_be_046_removal_fails(self):
        main, p9 = read(F['main']), read(F['p9'])
        res = run({F['main']: replace_once(main, row(main, '| MS-BE-046 |') + '\n', ''),
                   F['p9']: replace_once(p9, row(p9, '| MS-BE-046 |') + '\n', '')})
        self.assertTrue(has(res, 'REQUIRED', 'MS-BE-046'), res.fails)
        self.assertTrue(has(res, 'REQ', '需求數 139'), res.fails)

    def test_recovery_backdoor_fails(self):
        main = read(F['main'])
        res = run({F['main']: replace_once(main, '沒有萬用密碼、沒有寫死的帳號', '允許以部署環境變數重設任一管理員密碼')})
        self.assertTrue(has(res, 'phrase_removed', 'P6.14', '沒有萬用密碼'), res.fails)

    def test_single_admin_rule_removal_fails(self):
        main = read(F['main'])
        s = main.index('- 最後一位啟用中的 ADMIN 不能被手動停用或移除 ADMIN 角色')
        e = main.index('\n', s) + 1
        res = run({F['main']: main[:s] + main[e:]})
        self.assertTrue(has(res, 'phrase_removed', 'P6.14', '最後一位啟用中的 ADMIN'), res.fails)

    def test_si7_removal_fails(self):
        sai = read(F['sai'])
        res = run({F['sai']: replace_once(sai, row(sai, '| SI-7 |') + '\n', '')})
        self.assertTrue(has(res, 'REQUIRED', 'SI-7'), res.fails)
        self.assertTrue(has(res, 'phrase_removed', 'SI-7'), res.fails)

    def test_new_endpoint_removal_fails(self):
        main = read(F['main'])
        res = run({F['main']: replace_once(main, row(main, '| EP-A16 |') + '\n', '')})
        self.assertTrue(has(res, 'REQUIRED', 'EP-A16'), res.fails)


class Rc3Outbound(unittest.TestCase):
    """rc.3 (MS-RC2-REVIEW F-2 and the CONNECT clarification)."""

    def _57(self, p11):
        return section_text(p11, r'^### 5\.7', r'^### 5\.8')

    def test_ob_p03_reopened_fails(self):
        p11 = read(F['p11'])
        r = row(p11, '| OB-P03 |', self._57(p11))
        bad = set_cell(r, 3, '照現況可用，但只給部署管理員（自架時由部署者決定）')
        res = run({F['p11']: replace_once(p11, r, bad)})
        self.assertTrue(has(res, 'phrase_reintroduced', 'P11-5.7-rows', '照現況可用'), res.fails)
        self.assertTrue(has(res, 'phrase_reintroduced', 'P11-5.7-rows', '只給部署管理員'), res.fails)

    def test_ob_p03_role_removed_fails(self):
        p11 = read(F['p11'])
        r = row(p11, '| OB-P03 |', self._57(p11))
        c = check.cells(r)
        bad = set_cell(set_cell(r, 3, '關閉，直到 OB-P03 閘門 PASS'), 4, '任何登入者都可以測試')
        res = run({F['p11']: replace_once(p11, r, bad)})
        self.assertTrue(has(res, 'phrase_removed', 'P11-5.7-OB-P03', 'integration.manage'), res.fails)

    def test_ob_p02_self_hosted_without_si5_fails(self):
        p11 = read(F['p11'])
        r = row(p11, '| OB-P02 |', self._57(p11))
        bad = set_cell(r, 3, '照現況可用；指向私網或迴環時依 MS-BE-042 登記為 `DEPLOYMENT_PRIVATE`（自架可用 `allow_loopback`）')
        res = run({F['p11']: replace_once(p11, r, bad)})
        self.assertTrue(has(res, 'phrase_reintroduced', 'P11-5.7-rows', '照現況可用'), res.fails)
        self.assertTrue(has(res, 'phrase_removed', 'P11-5.7-OB-P02', 'SI-5'), res.fails)

    def test_connect_section_removal_fails(self):
        p11 = read(F['p11'])
        sec = section_text(p11, r'^### 5\.8', r'^### 5\.9')
        res = run({F['p11']: replace_once(p11, sec, '')})
        self.assertTrue(has(res, 'phrase_removed', 'P11-5.8', '只有憑證注入點能解密'), res.fails)

    def test_proxy_header_overclaim_correction_removed_fails(self):
        p11 = read(F['p11'])
        s = p11.index('【rc.3 更正】HTTPS 經 CONNECT 通道時')
        e = p11.index('（OB-T24）。', s) + len('（OB-T24）。')
        res = run({F['p11']: p11[:s] + p11[e:]})
        self.assertTrue(has(res, 'phrase_removed', 'P11-5.6'), res.fails)

    def test_fail_closed_default_weakened_fails(self):
        p11 = read(F['p11'])
        res = run({F['p11']: replace_once(p11, '未設定或無法辨識 → 視為正式環境', '未設定時視為開發環境')})
        self.assertTrue(has(res, 'phrase_removed', 'P11-5.9'), res.fails)

    def test_new_outbound_test_removal_fails(self):
        p11 = read(F['p11'])
        res = run({F['p11']: replace_once(p11, row(p11, '| OB-T25 |') + '\n', '')})
        self.assertTrue(has(res, 'REQUIRED', 'OB-T25'), res.fails)
        self.assertTrue(has(res, 'GATE', 'OB-T'), res.fails)


class Rc3Regression(unittest.TestCase):
    """rc.3 (MS-RC2-REVIEW F-3): numeric thresholds and the rc.2 content are regression bases."""

    def test_threshold_weakened_fails(self):
        main = read(F['main'])
        res = run({F['main']: replace_once(main, '最大值 ≤ 60 秒', '最大值 ≤ 600 秒')})
        self.assertTrue(has(res, 'phrase_removed', 'P6.7', '≤ 60 秒'), res.fails)

    def test_session_revocation_threshold_weakened_fails(self):
        main = read(F['main'])
        r = row(main, '| MS-BE-014 |')
        res = run({F['main']: replace_once(main, r, r.replace('≤ 1 秒', '≤ 60 秒'))})
        self.assertTrue(has(res, 'phrase_removed', 'MS-BE-014', '≤ 1 秒'), res.fails)

    def test_rc2_base_assertion_reduction_fails(self):
        p11 = read(F['p11'])
        cur = row(p11, '| MS-BE-040 |')
        old = row(git_show('300b5de747ceda3f3738e5b73fcf74e26bf78a63', F['p11']), '| MS-BE-040 |')  # rc.1 content: not in 7d625bc
        res = run({F['p11']: replace_once(p11, cur, set_cell(cur, -1, check.cells(old)[-1]))})
        self.assertTrue(has(res, 'requirement_weakened', 'MS-BE-040', '65946e2'), res.fails)

    def test_rc2_freeze_modified_fails(self):
        path = 'docs/sai-freeze/SAI-MS-v1.2.0-rc.2.freeze.yaml'
        res = run({path: read(path) + '\n'})
        self.assertTrue(has(res, 'PRESERVED', path), res.fails)

    def test_sha_rewrite_map_modified_fails(self):
        path = 'docs/sai-freeze/SHA-REWRITE-2026-12-14.tsv'
        res = run({path: read(path) + 'x\tx\n'})
        self.assertTrue(has(res, 'PRESERVED', path), res.fails)

    def test_rc2_version_block_changed_fails(self):
        act = read(F['active'])
        s = act.index('  - id: "SAI-MS v1.2.0-rc.2"')
        e = act.index('  - id: "SAI-MS v1.2.0-rc.1"')
        blk = act[s:e]
        m = re.search(r'blob: ([0-9a-f]{40})', blk)
        changed = act[:s] + blk.replace(m.group(1), '0' * 40, 1) + act[e:]
        res = run({F['active']: changed})
        self.assertTrue(has(res, 'PRESERVED', 'SAI-MS v1.2.0-rc.2'), res.fails)


def version_block_span(text, vid):
    s = text.index('  - id: "%s"' % vid)
    m = re.search(r'^  - id: ', text[s + 5:], re.M)
    return s, (s + 5 + m.start()) if m else len(text)


class V121ActiveVersion(unittest.TestCase):
    """v1.2.1: exactly one ACTIVE version, equal to the recorded Owner approval; its record is frozen."""

    def test_active_version_null_fails(self):
        act = read(F['active'])
        res = run({F['active']: replace_once(act, '\nactive_version: "%s"' % CFG['active']['version'], '\nactive_version: null')})
        self.assertTrue(has(res, 'ACTIVE', 'active_version'), res.fails)

    def test_candidate_marked_active_fails(self):
        act = read(F['active'])
        s, e = version_block_span(act, CFG['candidate_version'])
        blk = act[s:e]
        bad = act[:s] + blk.replace('    status: FINAL_ACTIVATION_CANDIDATE', '    status: ACTIVE', 1) + act[e:]
        res = run({F['active']: bad})
        self.assertTrue(has(res, 'ACTIVE', 'ACTIVE 版本'), res.fails)
        self.assertTrue(has(res, 'ACTIVE', CFG['candidate_version'], '狀態 ACTIVE'), res.fails)

    def test_rc3_block_edit_fails(self):
        act = read(F['active'])
        s, e = version_block_span(act, CFG['active']['version'])
        blk = act[s:e]
        bad = act[:s] + blk.replace('兩個中風險列為實作前必修。"', '兩個中風險列為實作前必修（已處理）。"', 1) + act[e:]
        res = run({F['active']: bad})
        self.assertTrue(has(res, 'PRESERVED', CFG['active']['version'], '整個版本區塊'), res.fails)

    def test_rc3_approval_sha_changed_fails(self):
        act = read(F['active'])
        s, e = version_block_span(act, CFG['active']['version'])
        blk = act[s:e]
        cc = CFG['active']['candidate_commit']
        bad = act[:s] + blk.replace('      candidate_commit: %s' % cc, '      candidate_commit: %s' % ('0' * 40), 1) + act[e:]
        res = run({F['active']: bad})
        self.assertTrue(has(res, 'ACTIVE', 'approval_record'), res.fails)
        self.assertTrue(has(res, 'PRESERVED', CFG['active']['version']), res.fails)

    def test_rc3_approval_statement_without_sha_fails(self):
        act = read(F['active'])
        cc = CFG['active']['candidate_commit']
        s, e = version_block_span(act, CFG['active']['version'])
        blk = act[s:e]
        stmt = re.search(r'      approval_statement: "[^"]*"', blk).group(0)
        bad = act[:s] + blk.replace(stmt, stmt.replace(cc, cc[:7]), 1) + act[e:]
        res = run({F['active']: bad})
        self.assertTrue(has(res, 'ACTIVE', '原話', cc), res.fails)

    def test_second_rc3_entry_fails(self):
        act = read(F['active'])
        s, e = version_block_span(act, CFG['active']['version'])
        res = run({F['active']: act[:e] + act[s:e] + act[e:]})
        self.assertTrue(has(res, 'ACTIVE', '重複登記'), res.fails)

    def test_rc3_freeze_manifest_modified_fails(self):
        path = CFG['active']['freeze_manifest']
        res = run({path: read(path) + '\n'})
        self.assertTrue(has(res, 'PRESERVED', path), res.fails)


class V121Regression(unittest.TestCase):
    """v1.2.1: the active rc.3 content (1c3e5b9) is a regression base."""

    def test_rc3_only_requirement_removal_fails(self):
        main, p9 = read(F['main']), read(F['p9'])
        res = run({F['main']: replace_once(main, row(main, '| MS-BE-046 |') + '\n', ''),
                   F['p9']: replace_once(p9, row(p9, '| MS-BE-046 |') + '\n', '')})
        self.assertTrue(has(res, 'requirement_removed', 'MS-BE-046', CFG['active']['candidate_commit'][:12]), res.fails)

    def test_rc3_screen_assertion_reduction_fails(self):
        p4 = read(F['p4'])
        # S-010 items 11 and 12 exist only since rc.3; removing them drops below the rc.3 count
        # (13) but not below 7d625bc or 65946e2, so only the new base 1c3e5b9 catches it.
        s = p4.index('  11. auto（rc.3）：勾選「這是共用電腦」登入')
        e = p4.index('  13. auto（rc.3）：MFA 頁「改用復原碼」')
        res = run({F['p4']: p4[:s] + p4[e:]})
        self.assertTrue(has(res, 'acceptance_reduced', 'S-010', CFG['active']['candidate_commit'][:12]), res.fails)


class V121N1(unittest.TestCase):
    """v1.2.1 (MS-RC3-REVIEW N-1): recovery clears the unknown-source state and gives a bound known source."""

    def test_recovery_allowance_section_removal_fails(self):
        main = read(F['main'])
        sec = section_text(main, r'^### P6\.14\.1', r'^## P7\.')
        res = run({F['main']: replace_once(main, sec, '')})
        self.assertTrue(has(res, 'phrase_removed', 'N1-P6.14.1'), res.fails)
        self.assertTrue(has(res, 'ANCHOR', 'P6.14.1'), res.fails)

    def test_clearing_on_recovery_removed_fails(self):
        main = read(F['main'])
        res = run({F['main']: replace_once(main, '清除該帳號 P6.6 的未知來源計數與全部來源鎖（範圍與 EP-C2 解鎖相同），並', '')})
        self.assertTrue(has(res, 'phrase_removed', 'N1-P6.14', '清除該帳號 P6.6 的未知來源計數'), res.fails)

    def test_allowance_skipping_mfa_fails(self):
        main = read(F['main'])
        res = run({F['main']: replace_once(main, '密碼（復原時設的新密碼）；必要 MFA 角色的 MFA；', '帶許可時可略過 MFA；')})
        self.assertTrue(has(res, 'phrase_removed', 'N1-P6.14.1', '必要 MFA 角色的 MFA'), res.fails)
        self.assertTrue(has(res, 'phrase_reintroduced', 'N1-P6.14.1-no-bypass', '可略過 MFA'), res.fails)

    def test_allowance_lifetime_extended_fails(self):
        main = read(F['main'])
        res = run({F['main']: replace_once(main, '自發放起 30 分鐘【假設】，絕對效期，使用不會延長', '自發放起 30 天，使用時延長')})
        self.assertTrue(has(res, 'phrase_removed', 'N1-P6.14.1', '30 分鐘'), res.fails)
        self.assertTrue(has(res, 'phrase_reintroduced', 'N1-P6.14.1-no-bypass', '使用時延長'), res.fails)

    def test_allowance_failure_budget_raised_fails(self):
        main = read(F['main'])
        res = run({F['main']: replace_once(main, '經它失敗累計 3 次即作廢', '經它失敗累計 30 次即作廢')})
        self.assertTrue(has(res, 'phrase_removed', 'N1-P6.14.1', '3 次即作廢'), res.fails)

    def test_sustained_attack_acceptance_removed_fails(self):
        main = read(F['main'])
        s = main.index('10. （v1.2.1，MS-RC3-REVIEW N-1：持續低速攻擊下只有一位 ADMIN）')
        e = main.index('\n', s) + 1
        res = run({F['main']: main[:s] + main[e:]})
        self.assertTrue(has(res, 'phrase_removed', 'N1-P6.14', '測試時鐘跑 7 天'), res.fails)

    def test_max_24h_correction_removed_fails(self):
        main = read(F['main'])
        s = main.index('【v1.2.1 更正（MS-RC3-REVIEW N-1）】')
        e = main.index('這是唯一新增的出路，沒有其他繞過方式', s) + len('這是唯一新增的出路，沒有其他繞過方式')
        res = run({F['main']: main[:s] + main[e:]})
        self.assertTrue(has(res, 'phrase_removed', 'N1-P6.6', '等待不會結束'), res.fails)

    def test_requirement_text_reverted_fails(self):
        main = read(F['main'])
        cur = row(main, '| MS-BE-046 |')
        old = row(git_show(CFG['active']['candidate_commit'], F['main']), '| MS-BE-046 |')
        res = run({F['main']: replace_once(main, cur, old)})
        self.assertTrue(has(res, 'phrase_removed', 'N1-MS-BE-046'), res.fails)

    def test_s010_recovery_login_copy_removed_fails(self):
        p4 = read(F['p4'])
        s = p4.index('- **復原完成後的登入**')
        e = p4.index('\n', s) + 1
        res = run({F['p4']: p4[:s] + p4[e:]})
        self.assertTrue(has(res, 'phrase_removed', 'N1-S-010', '仍要新密碼與兩步驟驗證'), res.fails)

    def test_owner_confirmation_rows_required(self):
        sai = read(F['sai'])
        res = run({F['sai']: replace_once(sai, row(sai, '| OC-9 |') + '\n', '')})
        self.assertTrue(has(res, 'REQUIRED', 'OC-9'), res.fails)


if __name__ == '__main__':
    unittest.main()
