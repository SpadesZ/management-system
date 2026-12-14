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
        act = read(F['active'])
        res = run({F['active']: replace_once(act, 'active_version: null', 'active_version: "SAI-MS v1.2.0-rc.2"')})
        self.assertTrue(has(res, 'ACTIVE', 'active_version'), res.fails)

    def test_deferred_decision_without_gate_fails(self):
        sai = read(F['sai'])
        row = next(l for l in sai.splitlines() if l.startswith('| PX-14 '))
        c = check.cells(row)
        res = run({F['sai']: replace_once(sai, row, '| ' + ' | '.join([c[0], c[1], '—'] + c[3:]) + ' |')})
        self.assertTrue(has(res, 'GATE', 'PX-14'), res.fails)


if __name__ == '__main__':
    unittest.main()
