#!/usr/bin/env python3
"""SAI-MS specification consistency and regression checker (standard library only).

Usage (from any directory inside the repository):
  python3 tools/sai_check/check.py                      # check the working tree
  python3 tools/sai_check/check.py --rev <SHA>          # check the files of a commit
  python3 tools/sai_check/check.py --record-diff <A>    # also check that A..HEAD (or A..--rev)
                                                        # only touches the record files
  python3 tools/sai_check/check.py --activation-diff <A>  # SAI_ACTIVE.yaml: the candidate's
                                                        # normative_refs block is unchanged since A

Read only. Exit code 0 = every check passed, 1 = at least one failure.
The reviewed baseline commits (base_commit plus regression_bases), expected counts and locked
items (required phrases, locked phrases, forbidden phrases, required IDs, preserved files and
preserved version blocks) are in baseline.json.
When baseline.json has an "active" entry (v1.2.1 and later), exactly one version may be ACTIVE:
the recorded Owner approval. Its approval record, its hashes on the approved commit, its freeze
manifest and its whole version block (verbatim, against the activation commit) are checked.
Without that entry, no version may be ACTIVE and active_version must be null (rc.3 and earlier).
Intentional removals or weakening must be listed in the Owner authorization file;
without an entry they fail.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
REQ_ID = r'MS-(?:PRD|UX|FE|BE|NFR|QA)-\d{3}'
REQ_ROW = re.compile(r'^\| (' + REQ_ID + r') \|')
ASSERT_WORD = re.compile(r'\b(?:auto|review|manual|user)\b')
PHASE_ORDER = ['全部', '每個 phase', 'M0', 'M1', 'M1b', 'M2', 'M3', 'M4', 'M5', 'M6']
PRIO_RANK = {'Must': 3, 'Should': 2, 'Could': 1}
AUTH_KINDS = {'requirement_removed', 'requirement_weakened', 'screen_removed',
              'screen_field_removed', 'acceptance_reduced', 'phrase_removed', 'phrase_reintroduced'}


# ---------------------------------------------------------------- utilities

def git(repo, *args, binary=False, check=True):
    r = subprocess.run(['git', '-C', repo, *args], capture_output=True)
    if check and r.returncode:
        raise RuntimeError('git %s: %s' % (' '.join(args), r.stderr.decode(errors='replace').strip()))
    if r.returncode:
        return None
    return r.stdout if binary else r.stdout.decode('utf-8')


def blob_sha1(data):
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class Source:
    """Reads repository files from the working tree, a commit, or in-memory overrides."""

    def __init__(self, repo, rev=None, overrides=None):
        self.repo, self.rev, self.overrides = repo, rev, overrides or {}

    def raw(self, path):
        if path in self.overrides:
            v = self.overrides[path]
            return None if v is None else v.encode('utf-8')
        if self.rev:
            return git(self.repo, 'show', '%s:%s' % (self.rev, path), binary=True, check=False)
        full = os.path.join(self.repo, path)
        if not os.path.isfile(full):
            return None
        with open(full, 'rb') as f:
            return f.read()

    def text(self, path):
        d = self.raw(path)
        return None if d is None else d.decode('utf-8')


def parse_yaml(text):
    """Minimal YAML subset: block mappings, block lists, plain or quoted scalars, comments."""
    lines = []
    for raw in text.splitlines():
        s = _strip_comment(raw).rstrip()
        if s.strip():
            lines.append((len(s) - len(s.lstrip(' ')), s.strip()))
    obj, _ = _parse_block(lines, 0, lines[0][0] if lines else 0)
    return obj


def _strip_comment(line):
    q = None
    for i, ch in enumerate(line):
        if q:
            if ch == q:
                q = None
        elif ch in '"\'':
            q = ch
        elif ch == '#' and (i == 0 or line[i - 1] in ' \t'):
            return line[:i]
    return line


def _scalar(v):
    v = v.strip()
    if v in ('', 'null', '~'):
        return None
    if len(v) >= 2 and v[0] == v[-1] and v[0] in '"\'':
        return v[1:-1]
    return v


def _split_kv(s):
    m = re.match(r'^("[^"]*"|\'[^\']*\'|[^:]+?):(?:\s+(.*))?$', s)
    if not m:
        return None, None
    return _scalar(m.group(1)), (m.group(2) or '')


def _parse_block(lines, i, indent):
    if i < len(lines) and lines[i][1].startswith('- ') or (i < len(lines) and lines[i][1] == '-'):
        out = []
        while i < len(lines) and lines[i][0] == indent and (lines[i][1].startswith('- ') or lines[i][1] == '-'):
            rest = lines[i][1][2:] if lines[i][1] != '-' else ''
            k, v = _split_kv(rest)
            if k is not None and not rest.startswith(('"', "'")):
                sub = [(indent + 2, rest)]
                j = i + 1
                while j < len(lines) and lines[j][0] > indent:
                    sub.append(lines[j])
                    j += 1
                item, _ = _parse_block(sub, 0, indent + 2)
                out.append(item)
                i = j
            else:
                out.append(_scalar(rest))
                i += 1
        return out, i
    out = {}
    while i < len(lines) and lines[i][0] == indent:
        k, v = _split_kv(lines[i][1])
        if k is None:
            raise ValueError('cannot parse YAML line: %r' % lines[i][1])
        i += 1
        if v.strip() == '' and i < len(lines) and lines[i][0] > indent:
            out[k], i = _parse_block(lines, i, lines[i][0])
        elif v.strip() == '' and i < len(lines) and lines[i][0] == indent and lines[i][1].startswith('- '):
            out[k], i = _parse_block(lines, i, indent)
        else:
            out[k] = _scalar(v)
    return out, i


def section(text, start_pat, end_pat):
    s = re.search(start_pat, text, re.M)
    if not s:
        return ''
    e = re.search(end_pat, text[s.end():], re.M)
    return text[s.start(): s.end() + (e.start() if e else len(text) - s.end())]


def cells(line):
    parts = re.split(r'(?<!\\)\|', line.rstrip('\n'))
    return [c.strip() for c in parts[1:-1]]


def first_phase(p):
    m = re.match(r'(M\d+b?|全部|每個 phase)', p.strip())
    return m.group(1) if m else p.strip()


def first_prio(p):
    m = re.match(r'(Must|Should|Could)', p.strip())
    return m.group(1) if m else p.strip()


def requirements(texts):
    """{id: {'prio','phase','acc','path'}} from requirement tables."""
    out, dup = {}, []
    for path, t in texts:
        if t is None:
            continue
        for line in t.splitlines():
            m = REQ_ROW.match(line)
            if not m:
                continue
            c = cells(line)
            if len(c) < 6:
                continue
            rid = m.group(1)
            if rid in out:
                dup.append(rid)
            out[rid] = {'prio': c[1], 'phase': c[2], 'acc': c[-1], 'path': path}
    return out, dup


def screens(p4):
    """{screen id: {'labels': [...], 'body': str, 'asserts': int}}"""
    out = {}
    if p4 is None:
        return out
    parts = re.split(r'^(### S-\d{3}[A-D]?\b.*)$', p4, flags=re.M)
    for i in range(1, len(parts), 2):
        sid = re.match(r'### (S-\d{3}[A-D]?)', parts[i]).group(1)
        body = re.split(r'^#{1,3} ', parts[i + 1], flags=re.M)[0]
        labels = re.findall(r'^- \*\*([^*]+)\*\*', body, re.M)
        k = body.find('**驗收門檻**')
        out[sid] = {'labels': labels, 'body': body,
                    'asserts': len(ASSERT_WORD.findall(body[k:])) if k >= 0 else 0}
    return out


def headings(text):
    hs = set()
    for h in re.findall(r'^#{1,6} (.+)$', text or '', re.M):
        m = re.match(r'(P?\d+(?:\.\d+)*)[.\s]', h + ' ')
        if m:
            hs.add(m.group(1))
    return hs


# ------------------------------------------------------------------- checker

class Result:
    def __init__(self):
        self.passes, self.fails, self.excused = [], [], []

    def ok(self, msg, since=None):
        # a section summary is printed as PASS only if that section added no failure
        if since is None or len(self.fails) == since:
            self.passes.append(msg)

    def fail(self, cat, msg):
        self.fails.append('[%s] %s' % (cat, msg))


def load_authorizations(src, cfg, res):
    path = cfg['owner_authorizations']
    t = src.text(path)
    if t is None:
        res.fail('AUTH', '%s 不存在' % path)
        return set()
    try:
        data = json.loads(t)
    except ValueError as e:
        res.fail('AUTH', '%s 不是有效 JSON：%s' % (path, e))
        return set()
    allowed = set()
    for a in data.get('authorizations', []):
        need = ('id', 'kind', 'target', 'owner_statement', 'evidence', 'approved_at')
        missing = [k for k in need if not str(a.get(k) or '').strip()]
        if missing or a.get('kind') not in AUTH_KINDS:
            res.fail('AUTH', '授權項目不完整或 kind 不合法：%s（缺 %s）' % (a.get('id'), missing))
            continue
        allowed.add((a['kind'], a['target']))
    res.ok('[AUTH] Owner 授權檔可解析：%d 項有效授權' % len(allowed))
    return allowed


def version_block(text, vid):
    """Raw text of one versions[] entry of SAI_ACTIVE.yaml (from its '  - id:' line to the next)."""
    if text is None:
        return None
    m = re.search(r'^  - id: "%s"[ \t]*$' % re.escape(vid), text, re.M)
    if not m:
        return None
    n = re.search(r'^  - id: ', text[m.end():], re.M)
    return text[m.start(): m.end() + (n.start() if n else len(text) - m.end())]


APPROVAL_FIELDS = ('version_id', 'candidate_commit', 'freeze_manifest', 'normative_refs_verified', 'approved_by',
                   'approved_at', 'approval_statement', 'approval_evidence', 'chief_auditor_review',
                   'activation_criteria_check', 'open_decisions_not_effective')


def regression(res, kind, target, msg, allowed):
    if (kind, target) in allowed:
        res.excused.append('%s %s（已有 Owner 授權）' % (kind, target))
        res.ok('[AUTH] %s %s 有 Owner 授權' % (kind, target))
    else:
        res.fail('REGRESSION', '%s %s：%s（沒有 Owner 授權）' % (kind, target, msg))


def run(repo, rev=None, overrides=None, record_diff=None, activation_diff=None, cfg=None):
    if cfg is None:
        with open(os.path.join(HERE, 'baseline.json'), encoding='utf-8') as f:
            cfg = json.load(f)
    res = Result()
    src = Source(repo, rev, overrides)
    base = Source(repo, cfg['base_commit'])
    F = cfg['files']
    T = {k: src.text(v) for k, v in F.items()}
    for k, v in F.items():
        if T[k] is None:
            res.fail('FILE', '%s 不存在' % v)
    if res.fails:
        return res
    allowed = load_authorizations(src, cfg, res)

    # 1. requirements: preservation, weakening, acceptance present ------------
    m_req = len(res.fails)
    cur, dup = requirements([(F['main'], T['main']), (F['p11'], T['p11'])])
    for d in dup:
        res.fail('REQ', '重複定義 %s' % d)
    old, _ = requirements([(F['main'], base.text(F['main'])), (F['p11'], base.text(F['p11']))])
    if not old:
        res.fail('BASE', '讀不到基準 %s 的需求表（需要完整 git 歷史）' % cfg['base_commit'])
    if len(cur) != cfg['expected_counts']['requirements']:
        res.fail('REQ', '需求數 %d ≠ 預期 %d' % (len(cur), cfg['expected_counts']['requirements']))
    else:
        res.ok('[REQ] 需求 %d 條（入口 %d、P11 %d）' % (len(cur), sum(1 for v in cur.values() if v['path'] == F['main']),
                                                    sum(1 for v in cur.values() if v['path'] == F['p11'])))
    cur_scr, old_scr = screens(T['p4']), screens(base.text(F['p4']))
    bases = [(cfg['base_commit'], old, old_scr)]
    for extra in cfg.get('regression_bases', []):
        xs = Source(repo, extra)
        xr, _ = requirements([(F['main'], xs.text(F['main'])), (F['p11'], xs.text(F['p11']))])
        if not xr:
            res.fail('BASE', '讀不到比較基準 %s 的需求表（需要完整 git 歷史）' % extra)
        bases.append((extra, xr, screens(xs.text(F['p4']) or '')))
    for bc, bold, _ in bases:
        tag = '' if bc == cfg['base_commit'] else '（對照 %s）' % bc[:12]
        for rid, o in sorted(bold.items()):
            c = cur.get(rid)
            if c is None:
                regression(res, 'requirement_removed', rid, '基準有、候選版沒有' + tag, allowed)
                continue
            why = []
            if PRIO_RANK.get(first_prio(c['prio']), 0) < PRIO_RANK.get(first_prio(o['prio']), 0):
                why.append('優先 %s → %s' % (first_prio(o['prio']), first_prio(c['prio'])))
            po, pc = first_phase(o['phase']), first_phase(c['phase'])
            if po in PHASE_ORDER and pc in PHASE_ORDER and PHASE_ORDER.index(pc) > PHASE_ORDER.index(po):
                why.append('phase %s → %s（延後）' % (po, pc))
            if pc not in PHASE_ORDER:
                why.append('phase 無法辨識：%s' % c['phase'])
            no, nc = len(ASSERT_WORD.findall(o['acc'])), len(ASSERT_WORD.findall(c['acc']))
            if nc < no:
                why.append('驗收斷言 %d → %d' % (no, nc))
            if why:
                regression(res, 'requirement_weakened', rid, '；'.join(why) + tag, allowed)
    res.ok('[REQ] 對照基準 %s：%d 條基準需求逐條比對 ID、優先、phase、驗收斷言數' % (
        '、'.join('%s（%d 條）' % (b[0][:12], len(b[1])) for b in bases), len(old)), since=m_req)

    p_heads = headings(T['main']) | {'P4', 'P9', 'P11'}
    m_acc = len(res.fails)
    for rid, c in sorted(cur.items()):
        acc = c['acc']
        if not acc or acc in ('—', '-'):
            res.fail('ACCEPTANCE', '%s 沒有驗收' % rid)
            continue
        refs_s = re.findall(r'§(S-\d{3}[A-D]?)', acc)
        refs_p = re.findall(r'(?<![\w.])(P\d+(?:\.\d+)+)', acc)
        ok_direct = bool(ASSERT_WORD.search(acc))
        for s in refs_s:
            if s not in cur_scr:
                res.fail('TRACE', '%s 的驗收指向不存在的畫面規格 §%s' % (rid, s))
            elif cur_scr[s]['asserts'] == 0:
                res.fail('TRACE', '%s 的驗收指向的畫面 %s 沒有驗收門檻斷言' % (rid, s))
        for p in refs_p:
            if p not in p_heads:
                res.fail('TRACE', '%s 的驗收指向不存在的章節 %s' % (rid, p))
        if not ok_direct and not refs_s and not refs_p:
            res.fail('ACCEPTANCE', '%s 的驗收沒有可驗的斷言或可解析的驗收章節：%s' % (rid, acc[:60]))
    res.ok('[ACCEPTANCE] 每條需求的驗收欄非空，且有斷言或指向存在的畫面／章節驗收', since=m_acc)

    # 2. P9 traceability ------------------------------------------------------
    p9s1 = section(T['p9'], r'^## 1\.', r'^## 2\.')
    p9rows = {}
    for line in p9s1.splitlines():
        m = REQ_ROW.match(line)
        if m:
            c = cells(line)
            p9rows[m.group(1)] = c
    miss, extra = sorted(set(cur) - set(p9rows)), sorted(set(p9rows) - set(cur))
    if miss:
        res.fail('TRACE', 'P9 第 1 節缺：%s' % miss)
    if extra:
        res.fail('TRACE', 'P9 第 1 節多出需求表沒有的：%s' % extra)
    bad = 0
    for rid in sorted(set(cur) & set(p9rows)):
        c = p9rows[rid]
        if c[1] != cur[rid]['prio'] or c[2] != cur[rid]['phase']:
            bad += 1
            res.fail('TRACE', '%s：需求表（%s｜%s）≠ P9（%s｜%s）' % (rid, cur[rid]['prio'], cur[rid]['phase'], c[1], c[2]))
        if not c[-1] or c[-1] in ('—', '-'):
            bad += 1
            res.fail('TRACE', '%s：P9 驗收欄空白' % rid)
    if not (miss or extra or bad):
        res.ok('[TRACE] P9 第 1 節 %d 列與需求表 ID、優先、phase 一致，驗收欄都有填' % len(p9rows))

    # 3. P9 §3 counts and M1 gate statements ---------------------------------
    cnt = {}
    for rid, v in cur.items():
        k = first_phase(v['phase'])
        c = cnt.setdefault(k, Counter())
        c['n'] += 1
        c[first_prio(v['prio'])] += 1
    calc = {k: (v['n'], v['Must'], v['Should'], v['Could']) for k, v in cnt.items()}
    calc['合計'] = tuple(sum(v[i] for v in calc.values()) for i in range(4))
    s3 = section(T['p9'], r'^## 3\.', r'^## 4\.')
    table = {}
    for line in s3.splitlines():
        m = re.match(r'^\| (M\d+b?|全部|每個 phase|合計) \| (\d+) \| (\d+) \| (\d+) \| (\d+) \|', line)
        if m:
            table[m.group(1)] = tuple(int(x) for x in m.groups()[1:])
    gate_bad = [k for k in set(calc) | set(table) if calc.get(k) != table.get(k)]
    for k in sorted(gate_bad):
        res.fail('GATE', 'P9 第 3 節 %s：計算 %s ≠ 表 %s' % (k, calc.get(k), table.get(k)))
    m1, m1b = calc.get('M1', (0,))[0], calc.get('M1b', (0,))[0]
    for label, t in (('P9 第 3 節', s3), ('SAI K15', section(T['sai'], r'^\| K15 \|', r'^\| K16 \|'))):
        if ('從 %d 條變' % m1) not in t or ('%d 條' % (m1 + m1b)) not in t:
            res.fail('GATE', '%s 沒有寫「從 %d 條變 %d 條」' % (label, m1, m1 + m1b))
    if ('（%d 條）' % calc['合計'][0]) not in T['sai']:
        res.fail('GATE', 'SAI 沒有寫附錄 P 需求總數（%d 條）' % calc['合計'][0])
    if not gate_bad:
        res.ok('[GATE] P9 第 3 節各 phase 數量相符；M1 %d、M1b %d、合計 %d' % (m1, m1b, calc['合計'][0]))

    # 4. screen specifications -----------------------------------------------
    m_scr = len(res.fails)
    heads_n = len(re.findall(r'^### S-\d{3}[A-D]?\b', T['p4'], re.M))
    if heads_n != cfg['expected_counts']['screen_headings']:
        res.fail('SCREEN', '畫面標題 %d 個 ≠ 預期 %d' % (heads_n, cfg['expected_counts']['screen_headings']))
    merged = cfg['merged_screens']
    for bc, _, bscr in bases:
        tag = '' if bc == cfg['base_commit'] else '（對照 %s）' % bc[:12]
        for sid, o in sorted(bscr.items()):
            if sid not in cur_scr:
                regression(res, 'screen_removed', sid, '基準有完整畫面規格，候選版沒有這個標題' + tag, allowed)
                continue
            for lab in o['labels']:
                if lab not in cur_scr[sid]['labels']:
                    regression(res, 'screen_field_removed', '%s/%s' % (sid, lab), '欄位被刪' + tag, allowed)
            family = cfg['screen_splits'].get(sid, [sid])
            if bc != cfg['base_commit']:
                family = [sid]
            now = sum(cur_scr[s]['asserts'] for s in family if s in cur_scr)
            if now < o['asserts']:
                regression(res, 'acceptance_reduced', sid, '驗收斷言 %d → %d%s' % (o['asserts'], now, tag), allowed)
    for sid, s in sorted(cur_scr.items()):
        if sid in merged:
            if merged[sid] not in cur_scr or '併入' not in s['body']:
                res.fail('SCREEN', '%s 應是「併入 %s」的說明且 %s 存在' % (sid, merged[sid], merged[sid]))
            continue
        for alts in cfg['screen_minimum_fields']:
            if not any(a in s['labels'] for a in alts):
                res.fail('SCREEN', '%s 缺必要欄位 %s' % (sid, '／'.join(alts)))
        if s['asserts'] == 0:
            res.fail('SCREEN', '%s 的驗收門檻沒有斷言' % sid)
    for sid in cfg['screens_requiring_full_template']:
        labs = cur_scr.get(sid, {}).get('labels', [])
        lack = [f for f in cfg['screen_template_fields'] if f not in labs]
        if lack:
            res.fail('SCREEN', '%s 缺 12 欄模板欄位：%s' % (sid, lack))
    for sid, need in cfg['screen_required_fields'].items():
        lack = [f for f in need if f not in cur_scr.get(sid, {}).get('labels', [])]
        if lack:
            res.fail('SCREEN', '%s 缺欄位：%s' % (sid, lack))
    for sid, phrases in cfg['required_phrases'].items():
        body = cur_scr.get(sid, {}).get('body', '')
        for ph in phrases:
            if ph not in body:
                regression(res, 'phrase_removed', '%s/%s' % (sid, ph), '鎖定的說法不見了', allowed)
    for sid in cfg['restored_screens']:
        if sid not in cur_scr:
            res.fail('SCREEN', '%s 是必須還原的畫面，候選版沒有' % sid)
        elif sid in cur_scr and sid in old_scr and cur_scr[sid]['body'].strip('\n -') != old_scr[sid]['body'].strip('\n -'):
            res.fail('SCREEN', '%s 與基準原文不同（還原的畫面應逐字等於基準）' % sid)
    res.ok('[SCREEN] 畫面標題 %d 個；基準 %s 的畫面逐一比對標題、欄位、驗收斷言數；還原的 %s 與基準逐字相同'
           % (heads_n, '、'.join('%s（%d 個）' % (b[0][:12], len(b[2])) for b in bases),
              '、'.join(cfg['restored_screens'])), since=m_scr)

    # 4b. locked phrases, forbidden phrases, required IDs -----------------
    m_lock = len(res.fails)

    def scoped(rule):
        text = T[rule['file']]
        if rule.get('start'):
            text = section(text, rule['start'], rule.get('end') or r'\Z(?!x)')
        if rule.get('line'):
            text = '\n'.join(l for l in text.splitlines() if re.match(rule['line'], l))
        return text

    for rule in cfg.get('locked_phrases', []):
        body = scoped(rule)
        for ph in rule['phrases']:
            if ph not in body:
                regression(res, 'phrase_removed', '%s/%s' % (rule['id'], ph), '鎖定的規則或數字門檻不見了或被改', allowed)
    for rule in cfg.get('forbidden_phrases', []):
        body = scoped(rule)
        for ph in rule['phrases']:
            if ph in body:
                regression(res, 'phrase_reintroduced', '%s/%s' % (rule['id'], ph), rule.get('why', '禁止的說法又出現'), allowed)
    allt = '\n'.join(T[k] for k in ('sai', 'main', 'p4', 'p9', 'p11'))
    for ident in cfg.get('required_ids', []):
        if not re.search(r'^\| %s \|' % re.escape(ident), allt, re.M):
            res.fail('REQUIRED', '%s 沒有定義列（rc.3 新增的規範項目不得刪除）' % ident)
    res.ok('[LOCK] 鎖定規則 %d 組、禁止說法 %d 組、必要 ID %d 個都符合' % (
        len(cfg.get('locked_phrases', [])), len(cfg.get('forbidden_phrases', [])), len(cfg.get('required_ids', []))), since=m_lock)

    # 5. references resolve ---------------------------------------------------
    sai_hist = section(T['sai'], r'^### 19\.1', r'^### 19\.5')
    texts = {F['main']: T['main'], F['p4']: T['p4'], F['p9']: T['p9'], F['p11']: T['p11'],
             F['sai']: T['sai'].replace(sai_hist, '')}
    eps = set(re.findall(r'^\| (EP-[A-Z]\d+) \|', T['main'], re.M))
    obs = set(re.findall(r'^\| (OB-[PVT]\d{2}) \|', T['p11'], re.M))
    pxs = re.findall(r'^\| PX-(\d+) \|', T['main'], re.M)
    ks = re.findall(r'^\| K(\d+) \|', section(T['sai'], r'^## 17\.', r'^## 18\.'), re.M)
    sis = re.findall(r'^\| SI-(\d+) \|', section(T['sai'], r'^### 20\.2', r'^### 20\.3'), re.M)
    dangling = Counter()
    for path, t in texts.items():
        for rid in re.findall(REQ_ID, t):
            if rid not in cur:
                dangling[(rid, path)] += 1
        for s in re.findall(r'(?<![\w-])S-\d{3}[A-D]?(?!\w)', t):
            if s not in cur_scr:
                dangling[(s, path)] += 1
        for e in re.findall(r'(?<![\w-])EP-[A-Z]\d+', t):
            if e not in eps:
                dangling[(e, path)] += 1
        for o in re.findall(r'OB-[PVT]\d{2}', t):
            if o not in obs:
                dangling[(o, path)] += 1
        for p in re.findall(r'PX-(\d+)', t):
            if p not in pxs:
                dangling[('PX-' + p, path)] += 1
        for s in re.findall(r'(?<![\w-])SI-(\d+)', t):
            if s not in sis:
                dangling[('SI-' + s, path)] += 1
    for k in re.findall(r'(?<![\w-])K(\d+)(?!\w)', texts[F['sai']]):
        if k not in ks:
            dangling[('K' + k, F['sai'])] += 1
    for (ident, path), n in sorted(dangling.items()):
        res.fail('REF', '%s 不存在（%s，%d 次）' % (ident, path, n))
    if not dangling:
        res.ok('[REF] 需求、畫面 %d、端點 %d、OB %d、PX %d、K %d、SI %d 的引用全部解析得到（第 19.1～19.4 節歷史紀錄除外）'
               % (len(cur_scr), len(eps), len(obs), len(pxs), len(ks), len(sis)))

    # 6. section headings / anchors -------------------------------------------
    H = {k: headings(T[k]) for k in ('sai', 'p4', 'p11')}
    anchors = Counter()
    for path, t in texts.items():
        for m in re.finditer(r'第 (P\d+(?:\.\d+)*) 節', t):
            if m.group(1) not in p_heads:
                anchors[(m.group(1), path)] += 1
        for m in re.finditer(r'P11 第 (\d+(?:\.\d+)*) 節', t):
            if m.group(1) not in H['p11']:
                anchors[('P11 ' + m.group(1), path)] += 1
        for m in re.finditer(r'`docs/SAI\.md` 第 (\d+(?:\.\d+)*)(?:～(\d+(?:\.\d+)*))? 節', t):
            for g in m.groups():
                if g and g not in H['sai']:
                    anchors[('SAI ' + g, path)] += 1
    own = ((F['sai'], 'sai', r'(P11|P4|P9|附錄 P|Specs\.md`|Security\.md`|Traceability\.md`|計劃書)'),
           (F['p11'], 'p11', r'(SAI\.md`|附錄 P|SAI)'),
           (F['p4'], 'p4', r'(SAI\.md`|附錄 P|P11|SAI)'))
    for path, key, foreign in own:
        for m in re.finditer(r'(.{0,12})第 (\d+(?:\.\d+)*) 節', texts[path]):
            if re.search(foreign, m.group(1)):
                continue
            if m.group(2) not in H[key]:
                anchors[(m.group(2), path)] += 1
    for (a, path), n in sorted(anchors.items()):
        res.fail('ANCHOR', '章節「%s」不存在（%s，%d 次）' % (a, path, n))
    if not anchors:
        res.ok('[ANCHOR] 「第 P…節」「P11 第…節」「docs/SAI.md 第…節」與各檔內部的章節引用都對得到標題')

    # 7. numbering and gate coverage of decisions ---------------------------
    m_gate = len(res.fails)
    ec = cfg['expected_counts']
    for name, seq, n in (('PX', pxs, ec['PX']), ('K', ks, ec['K']), ('SI', sis, ec['SI'])):
        if [int(x) for x in seq] != list(range(1, n + 1)):
            res.fail('GATE', '%s 不是 1～%d 連續：%s' % (name, n, seq))
    for o, n in (('OB-P', ec['OB-P']), ('OB-V', ec['OB-V']), ('OB-T', ec['OB-T'])):
        got = sorted(int(x[4:]) for x in obs if x.startswith(o))
        if got != list(range(1, n + 1)):
            res.fail('GATE', '%s 不是 01～%02d：%s' % (o, n, got))
    s203 = section(T['sai'], r'^### 20\.3', r'^### 20\.4')
    k_rows = {}
    for line in s203.splitlines():
        m = re.match(r'^\| K(\d+) \|', line)
        if m:
            k_rows[m.group(1)] = cells(line)
    if list(k_rows) != ks:
        res.fail('GATE', '第 20.3 節的 K 與第 17 節不一致')
    for k, c in k_rows.items():
        if len(c) < 6 or not c[1]:
            res.fail('GATE', 'K%s 在第 20.3 節沒有完整處置（處置、類別、延後到、做法、閘門）' % k)
        elif not c[1].startswith('已解決') and (not c[4] or c[5] in ('', '—')):
            res.fail('GATE', 'K%s 延後但沒有暫行做法或必須決定的閘門' % k)
    s202 = section(T['sai'], r'^### 20\.2', r'^### 20\.3')
    px_rows = {}
    for line in s202.splitlines():
        m = re.match(r'^\| PX-(\d+) ', line)
        if m:
            px_rows[m.group(1)] = cells(line)
    for p in pxs:
        c = px_rows.get(p)
        if not c or len(c) < 3 or not c[1] or not c[2] or c[2] == '—':
            res.fail('GATE', 'PX-%s 在第 20.2 節沒有暫行做法與必須決定的閘門' % p)
    p11 = T['p11']
    blocks = [(name, section(p11, s, e)) for name, s, e in cfg['p11_matrix_sections']]
    for i in range(1, ec['OB-P'] + 1):
        pid = 'OB-P%02d' % i
        for name, block in blocks:
            if not re.search(r'^\| %s \|' % pid, block, re.M):
                res.fail('GATE', 'P11 第 %s 節沒有 %s 的列' % (name, pid))
    hdr = set(re.findall(r'\bT(\d{2})\b', ''.join(b.split('\n| ---')[0] for _, b in blocks)))
    lack = [t for t in ('%02d' % i for i in range(1, ec['OB-T'] + 1)) if t not in hdr]
    if lack:
        res.fail('GATE', 'P11 矩陣沒有涵蓋測試 OB-T%s' % '、OB-T'.join(lack))
    res.ok('[GATE] PX %d、K %d、SI %d、OB-P %d、OB-V %d、OB-T %d 編號連續；每個延後項目有暫行做法與閘門；每條出站路徑都在矩陣中'
           % (len(pxs), len(ks), len(sis), ec['OB-P'], ec['OB-V'], ec['OB-T']), since=m_gate)

    # 8. version pointer, freeze manifest, hashes ----------------------------
    try:
        act = parse_yaml(T['active'])
    except ValueError as e:
        res.fail('ACTIVE', 'SAI_ACTIVE.yaml 無法解析：%s' % e)
        return res
    acfg = cfg.get('active')
    if acfg is None:
        if act.get('active_version') is not None:
            res.fail('ACTIVE', 'active_version 不是 null（候選版不得啟用）')
    elif act.get('active_version') != acfg['version']:
        res.fail('ACTIVE', 'active_version %s ≠ 登記的 Owner 核准 %s（候選版不得啟用）' % (act.get('active_version'), acfg['version']))
    ids = [v.get('id') for v in act.get('versions', [])]
    for d in sorted({i for i in ids if ids.count(i) > 1}):
        res.fail('ACTIVE', '版本 id %s 重複登記' % d)
    vers = {v.get('id'): v for v in act.get('versions', [])}
    for vid, st in cfg['version_status'].items():
        got = (vers.get(vid) or {}).get('status')
        if got != st:
            res.fail('ACTIVE', '%s 狀態 %s ≠ 預期 %s' % (vid, got, st))
    actives = [v.get('id') for v in act.get('versions', []) if v.get('status') == 'ACTIVE']
    if acfg is None:
        if actives:
            res.fail('ACTIVE', '有版本是 ACTIVE')
    elif actives != [acfg['version']]:
        res.fail('ACTIVE', 'ACTIVE 版本 %s ≠ 只有登記的 Owner 核准 %s' % (actives, acfg['version']))
    if acfg is not None and cfg['candidate_version'] == acfg['version']:
        res.fail('ACTIVE', '受檢候選版 %s 不能是生效版本' % cfg['candidate_version'])
    cand = vers.get(cfg['candidate_version']) or {}
    refs = cand.get('normative_refs') or []
    paths = [r.get('path') for r in refs]
    if sorted(paths) != sorted(cfg['normative_paths']):
        res.fail('NORMREF', 'SAI_ACTIVE 候選版的規範引用 %s ≠ 預期 %s' % (paths, cfg['normative_paths']))

    def check_hashes(label, items, reader=src):
        n = 0
        for r in items:
            d = reader.raw(r.get('path'))
            if d is None:
                res.fail('HASH', '%s：%s 不存在' % (label, r.get('path')))
                continue
            n += 1
            if blob_sha1(d) != r.get('blob'):
                res.fail('HASH', '%s：%s blob %s ≠ 實際 %s' % (label, r.get('path'), r.get('blob'), blob_sha1(d)))
            if r.get('sha256') is not None and sha256(d) != r.get('sha256'):
                res.fail('HASH', '%s：%s sha256 不符' % (label, r.get('path')))
        return n

    if acfg is not None:
        m = len(res.fails)
        av = vers.get(acfg['version']) or {}
        ar = av.get('approval_record') or {}
        cc_a = acfg['candidate_commit']
        if av.get('spec_commit') != cc_a:
            res.fail('ACTIVE', '%s spec_commit %s ≠ 核准的 %s' % (acfg['version'], av.get('spec_commit'), cc_a))
        if av.get('freeze_manifest') != acfg['freeze_manifest']:
            res.fail('ACTIVE', '%s freeze_manifest ≠ %s' % (acfg['version'], acfg['freeze_manifest']))
        for k in APPROVAL_FIELDS:
            if not str(ar.get(k) or '').strip():
                res.fail('ACTIVE', '%s approval_record 缺 %s（第 20.1 節）' % (acfg['version'], k))
        if ar.get('version_id') != acfg['version'] or ar.get('candidate_commit') != cc_a \
                or ar.get('freeze_manifest') != acfg['freeze_manifest']:
            res.fail('ACTIVE', '%s approval_record 的 version_id／candidate_commit／freeze_manifest 與登記的核准不同' % acfg['version'])
        if not str(ar.get('approved_by') or '').startswith('Owner'):
            res.fail('ACTIVE', '%s approval_record.approved_by 不是 Owner' % acfg['version'])
        stmt = ar.get('approval_statement') or ''
        for ph in [cc_a] + acfg.get('statement_must_contain', []):
            if ph not in stmt:
                res.fail('ACTIVE', '%s 的 Owner 原話沒有「%s」（必須同時寫出版本與完整 SHA）' % (acfg['version'], ph))
        if not re.fullmatch(r'[0-9a-f]{40}', cc_a) or git(repo, 'cat-file', '-e', cc_a + '^{commit}', check=False) is None:
            res.fail('ACTIVE', '核准的 commit %s 不在 git 歷史中' % cc_a)
        else:
            n = check_hashes('生效版 %s @%s' % (acfg['version'], cc_a[:12]), av.get('normative_refs') or [], reader=Source(repo, cc_a))
            if n != len(cfg['normative_paths']):
                res.fail('ACTIVE', '生效版只核對到 %d 個規範引用（預期 %d）' % (n, len(cfg['normative_paths'])))
        afz_t = src.text(acfg['freeze_manifest'])
        afz = parse_yaml(afz_t) if afz_t else {}
        if afz.get('version_id') != acfg['version'] or afz.get('candidate_commit') != cc_a:
            res.fail('ACTIVE', '生效版凍結清單 %s 的 version_id／candidate_commit 與核准不同' % acfg['freeze_manifest'])
        ac = acfg['activation_commit']
        if git(repo, 'merge-base', '--is-ancestor', ac, rev or 'HEAD', check=False) is None:
            res.fail('ACTIVE', '啟用 commit %s 不是受檢版本的祖先' % ac[:12])
        else:
            touched = set((git(repo, 'diff', '--name-only', ac + '^', ac, check=False) or '').split())
            if not touched or touched - set(acfg['activation_commit_allowed_paths']):
                res.fail('ACTIVE', '啟用 commit %s 改了 %s（只能改 %s，第 20.1 節第 3 條）' % (ac[:12], sorted(touched), acfg['activation_commit_allowed_paths']))
        res.ok('[ACTIVE] 生效版本恰好 1 個 = Owner 核准的 %s（%s）；approval_record 完整、原話含版本與完整 SHA；%d 個規範引用在核准的 commit 上雜湊相符；啟用 commit %s 只改 %s'
               % (acfg['version'], cc_a, len(av.get('normative_refs') or []), ac[:12], '、'.join(acfg['activation_commit_allowed_paths'])), since=m)

    m = len(res.fails)
    n = check_hashes('SAI_ACTIVE', refs)
    if n:
        res.ok('[HASH] SAI_ACTIVE 候選版 %d 個規範引用的 blob 與 sha256 已核對' % n, since=m)
    for path in cfg['normative_paths'] + ['docs/SAI_ACTIVE.yaml', cfg['freeze_manifest']]:
        if src.raw(path) is None:
            res.fail('NORMREF', '%s 不存在' % path)
    s1 = section(T['sai'], r'^## 1\.', r'^## 2\.')
    for p in re.findall(r'`((?:docs/|tools/|PROJECT_STATE)[^`*\s]*?)`', s1):
        if p.endswith('/'):
            if git(repo, 'ls-tree', '-d', rev or 'HEAD', p.rstrip('/'), check=False) in (None, '') and not os.path.isdir(os.path.join(repo, p)):
                res.fail('NORMREF', 'SAI 第 1 節列的目錄 %s 不存在' % p)
        elif src.raw(p) is None:
            res.fail('NORMREF', 'SAI 第 1 節列的檔案 %s 不存在' % p)

    m = len(res.fails)
    for path, rv in cfg['preserved_files'].items():
        want, now = Source(repo, rv).raw(path), src.raw(path)
        if want is None or now is None or blob_sha1(want) != blob_sha1(now):
            res.fail('PRESERVED', '%s 與 %s 上的內容不同（不得修改）' % (path, rv[:12]))
    vb = cfg.get('preserved_version_blocks', {})
    for vid, rv in vb.items():
        then = Source(repo, rv).text(F['active'])
        tv = {v.get('id'): v for v in parse_yaml(then).get('versions', [])} if then else {}
        a = (tv.get(vid) or {}).get('normative_refs')
        b = (vers.get(vid) or {}).get('normative_refs')
        if a is None or a != b:
            res.fail('PRESERVED', 'SAI_ACTIVE.yaml 中 %s 的 normative_refs 與 %s 上不同（不得修改）' % (vid, rv[:12]))
    vbv = cfg.get('preserved_version_blocks_verbatim', {})
    for vid, rv in vbv.items():
        a = version_block(Source(repo, rv).text(F['active']), vid)
        b = version_block(T['active'], vid)
        if a is None or a != b:
            res.fail('PRESERVED', 'SAI_ACTIVE.yaml 中 %s 的整個版本區塊與 %s 上不同（不得修改）' % (vid, rv[:12]))
    res.ok('[PRESERVED] %d 個受保護檔案（計劃書、M0 驗收表、先前各版凍結清單、SHA 改寫對照表、docs/evidence）與受保護的 commit 逐位元組相同；SAI_ACTIVE.yaml 中 %s 的 normative_refs 未改；%s 的整個版本區塊逐字未改'
           % (len(cfg['preserved_files']), '、'.join(vb), '、'.join(vbv) or '（無）'), since=m)

    ft = src.text(cfg['freeze_manifest'])
    if ft is None:
        return res
    try:
        fz = parse_yaml(ft)
    except ValueError as e:
        res.fail('FREEZE', '凍結清單無法解析：%s' % e)
        return res
    if fz.get('version_id') != cfg['candidate_version']:
        res.fail('FREEZE', 'version_id %s ≠ %s' % (fz.get('version_id'), cfg['candidate_version']))
    fn = fz.get('normative_refs') or []
    fmap = {r.get('path'): r for r in fn}
    for r in refs:
        f = fmap.get(r.get('path'))
        if not f or f.get('blob') != r.get('blob') or f.get('sha256') != r.get('sha256'):
            res.fail('FREEZE', '%s 在凍結清單與 SAI_ACTIVE 不一致或缺少' % r.get('path'))
    if sorted(fmap) != sorted(cfg['normative_paths']):
        res.fail('FREEZE', '凍結清單的規範引用 %s ≠ 預期' % sorted(fmap))
    vp = fz.get('version_pointer') or {}
    chk = fz.get('checker_refs') or []
    if sorted(r.get('path') for r in chk) != sorted(cfg['checker_paths']):
        res.fail('FREEZE', '凍結清單的 checker_refs ≠ 預期 %s' % cfg['checker_paths'])
    m = len(res.fails)
    n = check_hashes('凍結清單', fn + [vp] + chk)
    res.ok('[HASH] 凍結清單 %d 個檔案（規範引用、版本指標、檢查器）的 blob 與 sha256 已核對' % n, since=m)
    od = fz.get('open_decisions') or {}
    if [d.get('id') for d in od.get('px') or []] != ['PX-%d' % i for i in range(1, ec['PX'] + 1)]:
        res.fail('FREEZE', '未決登記的 PX 與附錄 P 第 P10 節不一致')
    for d in od.get('px') or []:
        for key in ('topic', 'category', 'interim', 'gate', 'status'):
            if not (d.get(key) or '').strip():
                res.fail('FREEZE', '%s 缺 %s' % (d.get('id'), key))
    if [d.get('id') for d in od.get('conflicts') or []] != ['K%d' % i for i in range(1, ec['K'] + 1)]:
        res.fail('FREEZE', '未決登記的 K 與第 17 節不一致')
    if [d.get('id') for d in od.get('invariants') or []] != ['SI-%d' % i for i in range(1, ec['SI'] + 1)]:
        res.fail('FREEZE', '凍結清單的安全不變式與第 20.2 節不一致')
    cc = fz.get('candidate_commit')
    if cc is None:
        res.ok('[FREEZE] candidate_commit = null（內容 commit A；由紀錄 commit B 填入）')
    elif not re.fullmatch(r'[0-9a-f]{40}', str(cc)):
        res.fail('FREEZE', 'candidate_commit 不是完整 40 字元 SHA：%s' % cc)
    else:
        at = Source(repo, cc)
        m = len(res.fails)
        n = check_hashes('candidate_commit %s' % cc[:12], fn + [vp] + chk, reader=at)
        res.ok('[FREEZE] candidate_commit = %s；其上 %d 個檔案的雜湊與凍結清單相符' % (cc, n), since=m)

    # 9. record commit / activation diff ------------------------------------
    if record_diff:
        head = rev or 'HEAD'
        changed = set((git(repo, 'diff', '--name-only', record_diff, head) or '').split())
        bad = changed - set(cfg['record_commit_allowed_paths'])
        if bad:
            res.fail('RECORD', '%s..%s 改了不允許的檔：%s' % (record_diff[:12], head, sorted(bad)))
        else:
            res.ok('[RECORD] %s..%s 只改 %s' % (record_diff[:12], head, sorted(changed)))
        full = git(repo, 'rev-parse', record_diff).strip()
        if cc != full:
            res.fail('RECORD', 'candidate_commit %s ≠ %s' % (cc, full))
    if activation_diff:
        then = Source(repo, activation_diff).text(F['active'])
        tv = {v.get('id'): v for v in parse_yaml(then).get('versions', [])}
        a_refs = (tv.get(cfg['candidate_version']) or {}).get('normative_refs')
        if a_refs != refs:
            res.fail('ACTIVATION', '%s 的 normative_refs 與 %s 上不同' % (cfg['candidate_version'], activation_diff[:12]))
        else:
            res.ok('[ACTIVATION] SAI_ACTIVE.yaml 中 %s 的 normative_refs 與 %s 上逐項相同' % (cfg['candidate_version'], activation_diff[:12]))
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--repo', default=None, help='repository root (default: the repository containing this script)')
    ap.add_argument('--rev', help='check the files of this commit instead of the working tree')
    ap.add_argument('--record-diff', metavar='A', help='candidate commit A; check A..HEAD touches only record files')
    ap.add_argument('--activation-diff', metavar='A', help='candidate commit A; check SAI_ACTIVE normative_refs unchanged')
    a = ap.parse_args(argv)
    repo = a.repo or git(HERE, 'rev-parse', '--show-toplevel').strip()
    head = git(repo, 'rev-parse', a.rev or 'HEAD').strip()
    print('# SAI-MS consistency and regression check')
    print('# repo: %s  source: %s  HEAD: %s' % (repo, ('commit ' + a.rev) if a.rev else 'working tree', head))
    res = run(repo, a.rev, None, a.record_diff, a.activation_diff)
    for m in res.passes:
        print('PASS', m)
    for m in res.excused:
        print('AUTHORIZED', m)
    for m in res.fails:
        print('FAIL', m)
    print('RESULT: %s' % ('PASS' if not res.fails else 'FAIL (%d)' % len(res.fails)))
    return 0 if not res.fails else 1


if __name__ == '__main__':
    sys.exit(main())
