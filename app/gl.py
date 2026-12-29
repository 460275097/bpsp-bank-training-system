# -*- coding: utf-8 -*-
"""v1.4 总账中心：期初余额、总账科目账页、三栏试算平衡、资产负债及损益合并报表、报表快照。"""
import datetime
import json

from . import db, engine, reports
from .core import BizError, audit, param, require, yuan

# ---------------------------------------------------------------- 期初余额

def _signed_subjects(conn):
    rows = conn.execute('SELECT code, name, category, direction, parent_code, is_leaf '
                        'FROM accounting_subjects ORDER BY code').fetchall()
    return [dict(r) for r in rows if r['category'] != 'OFF_BALANCE']


def _ledger_sum(conn, date_to=''):
    args, w = [], "WHERE e.status='POSTED' AND l.subject_code NOT IN (SELECT code FROM accounting_subjects WHERE category='OFF_BALANCE')"
    if date_to:
        w += ' AND e.business_date<=?'
        args.append(date_to)
    rows = conn.execute('SELECT l.subject_code, '
                        'SUM(CASE WHEN l.direction="DEBIT" THEN l.amount_fen ELSE -l.amount_fen END) v '
                        'FROM journal_lines l JOIN journal_entries e ON e.id=l.entry_id %s '
                        'GROUP BY l.subject_code' % w, args).fetchall()
    return {r['subject_code']: r['v'] or 0 for r in rows}


def opening_date(conn):
    v = str(param(conn, 'gl_opening_date', '2024-01-01') or '2024-01-01')
    return v[:10]


def default_from(conn):
    """默认期间起点＝期初基准日的次日（基准日及之前的账务计入期初余额）。"""
    d = datetime.date.fromisoformat(opening_date(conn))
    return (d + datetime.timedelta(days=1)).isoformat()


def _opening_sum(conn):
    """期初余额：默认期间起点之前的账务累计（借方为正）。"""
    start = default_from(conn)
    rows = conn.execute('SELECT l.subject_code, SUM(CASE WHEN l.direction="DEBIT" THEN l.amount_fen '
                        'ELSE -l.amount_fen END) v FROM journal_lines l JOIN journal_entries e ON e.id=l.entry_id '
                        "WHERE e.status='POSTED' AND e.business_date<? GROUP BY l.subject_code", (start,)).fetchall()
    return {r['subject_code']: r['v'] or 0 for r in rows}


def _override(conn):
    return {r['subject_code']: r['amount_fen'] for r in
            conn.execute('SELECT subject_code, amount_fen FROM opening_balances')}


def is_locked(conn):
    return str(param(conn, 'gl_locked', '0')) in ('1', 'true', 'True')


def opening_balances(conn):
    """期初余额：显式设置的优先，未设置的按历史分录推导；带借贷合计与平衡校验。"""
    ov = _override(conn)
    derived = _opening_sum(conn)
    items, td, tc = [], 0, 0
    for s in _signed_subjects(conn):
        if not s['is_leaf']:
            continue
        signed = ov.get(s['code'], derived.get(s['code'], 0))
        amt = abs(signed)
        side = '借' if signed >= 0 else '贷'
        if signed >= 0:
            td += amt
        else:
            tc += amt
        items.append({'subject_code': s['code'], 'name': s['name'], 'category': s['category'],
                      'direction': s['direction'], 'amount': yuan(amt), 'side': side,
                      'signed': yuan(signed), 'source': '手工设置' if s['code'] in ov else '历史推导',
                      'editable': True})
    return {'items': items, 'total_debit': yuan(td), 'total_credit': yuan(tc),
            'balanced': td == tc, 'locked': is_locked(conn),
            'locked_hint': '期初余额已锁定，如需调整请先由管理员解锁'}


def save_opening(conn, user, data):
    require(conn, user, 'gl.manage')
    if is_locked(conn):
        raise BizError('期初余额已锁定，不能修改；请先解锁', 'GL_LOCKED', 409)
    items = data.get('items') or []
    if not isinstance(items, list) or not items:
        raise BizError('请提交期初余额明细')
    td = tc = 0
    rows = []
    seen = set()
    for it in items:
        code = (it.get('subject_code') or '').strip()
        s = conn.execute('SELECT code, is_leaf FROM accounting_subjects WHERE code=?', (code,)).fetchone()
        if not s:
            raise BizError('科目不存在：%s' % code)
        if not s['is_leaf']:
            raise BizError('科目 %s 非明细科目，不能直接设置期初余额' % code)
        if code in seen:
            raise BizError('科目 %s 重复提交' % code)
        seen.add(code)
        amt = int(round(float(it.get('amount') or 0) * 100))
        if amt < 0:
            raise BizError('期初余额不能为负数，请用方向表达借贷')
        side = (it.get('side') or '借').upper()
        signed = amt if side in ('借', 'DEBIT', 'D') else -amt
        if signed >= 0:
            td += amt
        else:
            tc += amt
        rows.append((code, signed))
    # 先整体校验借贷平衡，通过后再落库，避免“校验失败却已写入部分科目”
    if td != tc:
        raise BizError('期初余额借贷不平：借方 %.2f 元，贷方 %.2f 元' % (yuan(td), yuan(tc)), 'NOT_BALANCED')
    for code, signed in rows:
        conn.execute('INSERT INTO opening_balances(subject_code,amount_fen,updated_by,updated_at) '
                     'VALUES(?,?,?,?) ON CONFLICT(subject_code) DO UPDATE SET amount_fen=excluded.amount_fen,'
                     'updated_by=excluded.updated_by,updated_at=excluded.updated_at',
                     (code, signed, user['id'], db.now()))
    audit(conn, user, 'GL_OPENING_SAVE', 'gl:opening', '设置 %d 个科目，借贷各 %.2f 元' % (len(rows), yuan(td)))
    return opening_balances(conn)


def lock_opening(conn, user, locked):
    require(conn, user, 'gl.manage')
    conn.execute("UPDATE params SET value=?, updated_at=? WHERE key='gl_locked'",
                 ('1' if locked else '0', db.now()))
    audit(conn, user, 'GL_OPENING_LOCK' if locked else 'GL_OPENING_UNLOCK', 'gl:opening', '')
    return {'locked': bool(locked)}


# ---------------------------------------------------------------- 总账账页

def ledger(conn, subject_code, date_from='', date_to=''):
    date_from = date_from or default_from(conn)
    s = conn.execute('SELECT * FROM accounting_subjects WHERE code=?', (subject_code,)).fetchone()
    if not s:
        raise BizError('科目不存在：%s' % subject_code, 'NO_SUBJECT', 404)
    if s['category'] == 'OFF_BALANCE':
        raise BizError('9011 等表外科目不进入总账明细账页，请到“凭证管理—重空表外与盘点”查看表外登记簿', 'OFF_BALANCE_LEDGER')
    ov = _override(conn)
    if subject_code in ov:
        opening = ov[subject_code]
    else:
        args, w = [subject_code], "WHERE l.subject_code=? AND e.status='POSTED'"
        w += ' AND e.business_date<?'
        args.append(date_from)
        row = conn.execute('SELECT SUM(CASE WHEN l.direction="DEBIT" THEN l.amount_fen ELSE -l.amount_fen END) v '
                           'FROM journal_lines l JOIN journal_entries e ON e.id=l.entry_id %s' % w, args).fetchone()
        opening = row['v'] or 0
    args, w = [subject_code], "WHERE l.subject_code=? AND e.status='POSTED'"
    if date_from:
        w += ' AND e.business_date>=?'
        args.append(date_from)
    if date_to:
        w += ' AND e.business_date<=?'
        args.append(date_to)
    rows = conn.execute('SELECT e.business_date, e.voucher_no, l.summary, l.direction, l.amount_fen '
                        'FROM journal_lines l JOIN journal_entries e ON e.id=l.entry_id %s '
                        'ORDER BY e.business_date, e.id, l.id' % w, args).fetchall()
    items, run, td, tc = [], opening, 0, 0
    for r in rows:
        amt = r['amount_fen']
        if r['direction'] == 'DEBIT':
            run += amt
            td += amt
        else:
            run -= amt
            tc += amt
        items.append({'date': r['business_date'], 'voucher_no': r['voucher_no'],
                      'summary': r['summary'] or '', 'debit': yuan(amt) if r['direction'] == 'DEBIT' else '',
                      'credit': yuan(amt) if r['direction'] == 'CREDIT' else '',
                      'balance': yuan(abs(run)), 'side': '借' if run >= 0 else '贷'})
    return {'subject_code': subject_code, 'name': s['name'], 'direction': s['direction'],
            'date_from': date_from, 'date_to': date_to,
            'opening': yuan(abs(opening)), 'opening_side': '借' if opening >= 0 else '贷',
            'total_debit': yuan(td), 'total_credit': yuan(tc),
            'closing': yuan(abs(opening + td - tc)),
            'closing_side': '借' if opening + td - tc >= 0 else '贷',
            'items': items}


# ---------------------------------------------------------------- 三栏试算平衡

def trial_three(conn, date_from='', date_to=''):
    date_from = date_from or default_from(conn)
    ov = _override(conn)
    opening_map = {}
    for s in _signed_subjects(conn):
        if not s['is_leaf']:
            continue
        if s['code'] in ov:
            opening_map[s['code']] = ov[s['code']]
        else:
            args, w = [s['code'], date_from], "WHERE l.subject_code=? AND e.status='POSTED' AND e.business_date<?"
            row = conn.execute('SELECT SUM(CASE WHEN l.direction="DEBIT" THEN l.amount_fen ELSE -l.amount_fen END) v '
                               'FROM journal_lines l JOIN journal_entries e ON e.id=l.entry_id %s' % w, args).fetchone()
            opening_map[s['code']] = row['v'] or 0
    args, w = [], "WHERE e.status='POSTED' AND l.subject_code NOT IN (SELECT code FROM accounting_subjects WHERE category='OFF_BALANCE')"
    if date_from:
        w += ' AND e.business_date>=?'
        args.append(date_from)
    if date_to:
        w += ' AND e.business_date<=?'
        args.append(date_to)
    rows = conn.execute('SELECT l.subject_code, s.name, s.category, '
                        'SUM(CASE WHEN l.direction="DEBIT" THEN l.amount_fen ELSE 0 END) d, '
                        'SUM(CASE WHEN l.direction="CREDIT" THEN l.amount_fen ELSE 0 END) c '
                        'FROM journal_lines l JOIN journal_entries e ON e.id=l.entry_id '
                        'LEFT JOIN accounting_subjects s ON s.code=l.subject_code %s '
                        'GROUP BY l.subject_code' % w, args).fetchall()
    seen, items = set(), []
    for r in rows:
        code = r['subject_code']
        seen.add(code)
        op = opening_map.get(code, 0)
        d, c = r['d'] or 0, r['c'] or 0
        cl = op + d - c
        items.append({'subject_code': code, 'name': r['name'] or '', 'category': r['category'] or '',
                      'opening': yuan(abs(op)), 'opening_side': '借' if op >= 0 else '贷',
                      'debit': yuan(d), 'credit': yuan(c),
                      'closing': yuan(abs(cl)), 'closing_side': '借' if cl >= 0 else '贷'})
    for code, op in opening_map.items():
        if code in seen or not op:
            continue
        items.append({'subject_code': code, 'name': '', 'category': '',
                      'opening': yuan(abs(op)), 'opening_side': '借' if op >= 0 else '贷',
                      'debit': 0.0, 'credit': 0.0,
                      'closing': yuan(abs(op)), 'closing_side': '借' if op >= 0 else '贷'})
    items.sort(key=lambda x: x['subject_code'])
    def tot(pred):
        return sum(int(round((i['opening'] if pred == 'o' else i['debit'] if pred == 'd' else i['credit'] if pred == 'c' else i['closing']) * 100)) for i in items)
    od = sum(int(round(i['opening'] * 100)) for i in items if i['opening_side'] == '借')
    oc = sum(int(round(i['opening'] * 100)) for i in items if i['opening_side'] == '贷')
    cd = sum(int(round(i['closing'] * 100)) for i in items if i['closing_side'] == '借')
    cc = sum(int(round(i['closing'] * 100)) for i in items if i['closing_side'] == '贷')
    return {'date_from': date_from, 'date_to': date_to, 'items': items,
            'opening_debit': yuan(od), 'opening_credit': yuan(oc),
            'debit_total': yuan(tot('d')), 'credit_total': yuan(tot('c')),
            'closing_debit': yuan(cd), 'closing_credit': yuan(cc),
            'balanced': od == oc and cd == cc and tot('d') == tot('c')}


# ---------------------------------------------------------------- 资产负债及损益（合并）

def statement(conn, date_from='', date_to=''):
    date_from = date_from or default_from(conn)
    bs = engine.balance_sheet(conn, date_to)
    inc = engine.income_statement(conn, date_from, date_to)
    t3 = trial_three(conn, date_from, date_to)
    # 期初口径：期初余额（显式优先）
    ov = _override(conn)
    derived = _opening_sum(conn)
    opening_assets = opening_liab = opening_equity = 0
    for s in _signed_subjects(conn):
        if not s['is_leaf']:
            continue
        op = ov.get(s['code'], derived.get(s['code'], 0))
        if s['category'] in ('ASSET',):
            opening_assets += op
        elif s['category'] in ('LIABILITY',):
            opening_liab += -op
        elif s['category'] in ('EQUITY',):
            opening_equity += -op
    sections = []
    for cat, label in (('ASSET', '资产'), ('LIABILITY', '负债'), ('EQUITY', '所有者权益'), ('INCOME', '收入'), ('EXPENSE', '支出')):
        rows = [i for i in t3['items'] if i['category'] == cat]
        if not rows:
            continue
        sections.append({'category': cat, 'label': label, 'items': rows,
                         'closing_total': yuan(sum(int(round(i['closing'] * 100)) * (1 if i['closing_side'] == '借' else -1) for i in rows))})
    return {'date_from': date_from, 'date_to': date_to,
            'assets': bs['assets'], 'liabilities': bs['liabilities'], 'equity': bs['equity'],
            'retained_profit': bs['retained_profit'], 'liab_equity': bs['liab_equity'],
            'balanced': bs['balanced'], 'income': inc['income'], 'expense': inc['expense'],
            'profit': inc['profit'], 'income_detail': inc['detail'],
            'opening': {'assets': yuan(opening_assets), 'liabilities': yuan(opening_liab),
                        'equity': yuan(opening_equity)},
            'sections': sections,
            'note': '教学口径报表：资产=负债+所有者权益（含当期损益）；期初取“期初余额”设置值，未设置的科目期初为 0。'}


# ---------------------------------------------------------------- 报表快照

SNAP_KINDS = {'turnover': '科目发生额表', 'trial': '试算平衡表', 'balance': '资产负债表',
              'income': '利润表', 'statement': '资产负债及损益报表'}


def _snap_no(conn):
    d = datetime.date.today().strftime('%Y%m%d')
    prefix = 'RPT-%s-' % d
    row = conn.execute('SELECT snap_no FROM report_snapshots WHERE snap_no LIKE ? ORDER BY snap_no DESC LIMIT 1',
                       (prefix + '%',)).fetchone()
    n = int(row[0].split('-')[-1]) + 1 if row else 1
    return prefix + '%04d' % n


def make_snapshot(conn, user, data):
    require(conn, user, 'report.view')
    kind = (data.get('kind') or 'statement').lower()
    if kind not in SNAP_KINDS:
        raise BizError('报表类型只能为 %s' % '/'.join(SNAP_KINDS))
    df, dt = data.get('date_from') or '', data.get('date_to') or ''
    if kind == 'turnover':
        payload = reports.turnover(conn, df, dt)
    elif kind == 'trial':
        payload = trial_three(conn, df, dt)
    elif kind == 'balance':
        payload = engine.balance_sheet(conn, dt)
    elif kind == 'income':
        payload = engine.income_statement(conn, df, dt)
    else:
        payload = statement(conn, df, dt)
    no = _snap_no(conn)
    cur = conn.execute('INSERT INTO report_snapshots(snap_no,kind,label,period_from,period_to,payload,created_by,created_at) '
                       'VALUES(?,?,?,?,?,?,?,?)',
                       (no, kind, SNAP_KINDS[kind], df, dt,
                        json.dumps(payload, ensure_ascii=False, default=str), user['id'], db.now()))
    audit(conn, user, 'REPORT_SNAPSHOT', 'snapshot:%s' % no, '%s %s~%s' % (SNAP_KINDS[kind], df, dt))
    return {'id': cur.lastrowid, 'snap_no': no, 'label': SNAP_KINDS[kind], 'payload': payload}


def list_snapshots(conn, kind=''):
    args, w = [], ''
    if kind:
        w = 'WHERE kind=?'
        args.append(kind)
    rows = conn.execute('SELECT s.*, u.real_name AS user_name FROM report_snapshots s '
                        'LEFT JOIN users u ON u.id=s.created_by %s ORDER BY s.id DESC LIMIT 200' % w, args).fetchall()
    items = []
    for r in rows:
        d = {k: r[k] for k in r.keys() if k != 'payload'}
        d['payload'] = None
        items.append(d)
    return {'items': items}


def snapshot_detail(conn, sid):
    r = conn.execute('SELECT s.*, u.real_name AS user_name FROM report_snapshots s '
                     'LEFT JOIN users u ON u.id=s.created_by WHERE s.id=?', (sid,)).fetchone()
    if not r:
        raise BizError('报表快照不存在', 'NO_SNAPSHOT', 404)
    d = dict(r)
    try:
        d['payload'] = json.loads(r['payload'])
    except Exception:
        d['payload'] = None
    return d
