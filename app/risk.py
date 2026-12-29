# -*- coding: utf-8 -*-
"""v1.4 风险预警中心：阈值规则、扫描生成预警、预警处置留痕、手续费收入台账、贷款逾期分层。"""
import datetime

from . import db
from .core import BizError, audit, money, next_no, param, require, yuan

LEVELS = {'HIGH': '高', 'MIDDLE': '中', 'LOW': '低'}
ALERT_STATUS = {'NEW': '待受理', 'ACK': '已受理', 'CLOSED': '已关闭'}
CLASS_LABEL = {'NORMAL': '正常', 'ATTENTION': '关注', 'SUBSTANDARD': '次级', 'DOUBTFUL': '可疑', 'LOSS': '损失'}

DEFAULT_RULES = [
    ('CASH_SINGLE', '单笔大额现金', 'CASH_SINGLE', 50000.00, 0, '单笔现金存取达到阈值即预警', 'HIGH'),
    ('CASH_DAILY', '同一客户单日现金累计', 'CASH_DAILY', 200000.00, 24, '同一客户单日现金收付累计超阈值', 'MIDDLE'),
    ('TXN_BURST', '同一账户短时高频交易', 'TXN_BURST', 20, 1, '1 小时内交易笔数超阈值（疑似拆分/跑分）', 'MIDDLE'),
]


def _rules(conn):
    rows = conn.execute('SELECT * FROM risk_rules ORDER BY id').fetchall()
    return [dict(r) for r in rows]


def list_rules(conn):
    items = []
    for r in _rules(conn):
        d = dict(r)
        d['threshold'] = yuan(r['threshold_fen'])
        d['level_label'] = LEVELS.get(d.get('level') or '', d.get('level') or '')
        items.append(d)
    return {'items': items}


def save_rule(conn, user, data):
    require(conn, user, 'risk.manage')
    code = (data.get('code') or '').strip().upper()
    name = (data.get('name') or '').strip()
    rtype = (data.get('rule_type') or '').strip().upper()
    if not code or not name or rtype not in ('CASH_SINGLE', 'CASH_DAILY', 'TXN_BURST'):
        raise BizError('请填写规则编码、名称，并选择规则类型')
    raw = data.get('threshold')
    if raw in (None, ''):
        raise BizError('请填写阈值')
    if rtype == 'TXN_BURST':
        fen = int(float(raw))
    else:
        fen = money(raw, '阈值')
    window = int(float(data.get('window_hours') or (24 if rtype == 'CASH_DAILY' else (1 if rtype == 'TXN_BURST' else 0))))
    level = (data.get('level') or 'MIDDLE').upper()
    conn.execute('INSERT INTO risk_rules(code,name,rule_type,threshold_fen,window_hours,subject_scope,enabled,note,level) '
                 'VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET name=excluded.name,'
                 'rule_type=excluded.rule_type,threshold_fen=excluded.threshold_fen,'
                 'window_hours=excluded.window_hours,enabled=excluded.enabled,note=excluded.note,level=excluded.level',
                 (code, name, rtype, fen, window, data.get('subject_scope') or 'CASH',
                  1 if data.get('enabled', 1) in (1, True, '1', 'true') else 0,
                  data.get('note') or '', level))
    audit(conn, user, 'RISK_RULE_SAVE', 'risk:rule:%s' % code, name)
    return list_rules(conn)


def toggle_rule(conn, user, code):
    require(conn, user, 'risk.manage')
    r = conn.execute('SELECT * FROM risk_rules WHERE code=?', (code,)).fetchone()
    if not r:
        raise BizError('规则不存在', 'NO_RULE', 404)
    st = 0 if r['enabled'] else 1
    conn.execute('UPDATE risk_rules SET enabled=? WHERE code=?', (st, code))
    return {'code': code, 'enabled': bool(st)}


# ---------------------------------------------------------------- 扫描

def scan(conn, user, data):
    """按规则扫描近 N 天交易，生成预警（同一规则同一交易去重）。"""
    require(conn, user, 'risk.view')
    days = int(float(data.get('days') or 7))
    today = datetime.date.today()
    since = (today - datetime.timedelta(days=max(days - 1, 0))).isoformat()
    rules = [r for r in _rules(conn) if r['enabled']]
    created = 0
    for r in rules:
        if r['rule_type'] == 'CASH_SINGLE':
            rows = conn.execute(
                "SELECT t.*, a.account_no, c.name AS customer_name FROM transactions t "
                "LEFT JOIN accounts a ON a.id=t.account_id LEFT JOIN customers c ON c.id=t.customer_id "
                "WHERE t.business_date>=? AND t.type IN ('DEPOSIT','WITHDRAW') "
                "AND t.amount_fen>=? AND t.status='POSTED'", (since, r['threshold_fen'])).fetchall()
            for t in rows:
                created += _add_alert(conn, r, t, t['amount_fen'],
                                      '单笔现金存取 %.2f 元 ≥ 阈值 %.2f 元' % (yuan(t['amount_fen']), yuan(r['threshold_fen'])))
        elif r['rule_type'] == 'CASH_DAILY':
            rows = conn.execute(
                "SELECT customer_id, business_date, SUM(amount_fen) s, COUNT(*) n FROM transactions "
                "WHERE business_date>=? AND type IN ('DEPOSIT','WITHDRAW') AND status='POSTED' "
                "AND customer_id IS NOT NULL GROUP BY customer_id, business_date HAVING SUM(amount_fen)>=?",
                (since, r['threshold_fen'])).fetchall()
            for g in rows:
                c = conn.execute('SELECT name FROM customers WHERE id=?', (g['customer_id'],)).fetchone()
                exists = conn.execute("SELECT id FROM risk_alerts WHERE rule_code=? AND customer_id=? AND detail LIKE ?",
                                      (r['code'], g['customer_id'], '%%%s%%' % g['business_date'])).fetchone()
                if exists:
                    continue
                _insert_alert(conn, r, g['customer_id'], None, None, g['s'],
                              '%s 单日现金累计 %.2f 元（%d 笔），客户：%s'
                              % (g['business_date'], yuan(g['s']), g['n'], c[0] if c else ''))
                created += 1
        elif r['rule_type'] == 'TXN_BURST':
            hours = max(int(r['window_hours'] or 1), 1)
            rows = conn.execute(
                'SELECT account_id, COUNT(*) n, SUM(amount_fen) s FROM transactions '
                'WHERE created_at>=? AND account_id IS NOT NULL AND status="POSTED" '
                'GROUP BY account_id HAVING COUNT(*)>=?',
                ((datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime('%Y-%m-%d %H:%M:%S'),
                 int(r['threshold_fen']))).fetchall()
            for g in rows:
                exists = conn.execute("SELECT id FROM risk_alerts WHERE rule_code=? AND account_id=? "
                                      "AND created_at>=?", (r['code'], g['account_id'],
                                                            (datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime('%Y-%m-%d %H:%M:%S'))).fetchone()
                if exists:
                    continue
                _insert_alert(conn, r, None, g['account_id'], None, g['s'],
                              '%d 小时内交易 %d 笔，金额合计 %.2f 元' % (hours, g['n'], yuan(g['s'])))
                created += 1
    audit(conn, user, 'RISK_SCAN', 'risk:scan', '扫描近 %d 天，新增预警 %d 条' % (days, created))
    return {'days': days, 'created': created, 'rules': len(rules)}


def _insert_alert(conn, rule, customer_id, account_id, txn_id, amount_fen, detail):
    no = next_no(conn, 'risk_alerts', 'alert_no', 'RA', 8)
    conn.execute('INSERT INTO risk_alerts(alert_no,rule_code,rule_name,level,customer_id,account_id,txn_id,'
                 'amount_fen,detail,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                 (no, rule['code'], rule['name'], rule.get('level') or 'MIDDLE', customer_id, account_id,
                  txn_id, amount_fen, detail, 'NEW', db.now()))
    return 1


def _add_alert(conn, rule, txn, amount_fen, detail):
    if txn['id'] and conn.execute('SELECT id FROM risk_alerts WHERE rule_code=? AND txn_id=?',
                                  (rule['code'], txn['id'])).fetchone():
        return 0
    return _insert_alert(conn, rule, txn['customer_id'], txn['account_id'], txn['id'], amount_fen,
                         detail + ('｜账户 %s' % txn['account_no']))


def alerts(conn, status='', level='', page=1, size=50):
    where, args = [], []
    if status:
        where.append('a.status=?')
        args.append(status)
    if level:
        where.append('a.level=?')
        args.append(level)
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    total = conn.execute('SELECT COUNT(*) FROM risk_alerts a ' + w, args).fetchone()[0]
    rows = conn.execute('SELECT a.*, c.name AS customer_name, ac.account_no, u.real_name AS handler_name '
                        'FROM risk_alerts a LEFT JOIN customers c ON c.id=a.customer_id '
                        'LEFT JOIN accounts ac ON ac.id=a.account_id LEFT JOIN users u ON u.id=a.handler_id '
                        + w + ' ORDER BY a.id DESC LIMIT ? OFFSET ?', args + [size, (page - 1) * size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['amount'] = yuan(r['amount_fen'])
        d['level_label'] = LEVELS.get(r['level'], r['level'])
        d['status_label'] = ALERT_STATUS.get(r['status'], r['status'])
        items.append(d)
    stat = {}
    for r in conn.execute('SELECT status, COUNT(*) c FROM risk_alerts GROUP BY status'):
        stat[r['status']] = r['c']
    return {'items': items, 'total': total, 'status_stat': stat}


def handle(conn, user, aid, data):
    require(conn, user, 'risk.handle')
    a = conn.execute('SELECT * FROM risk_alerts WHERE id=?', (aid,)).fetchone()
    if not a:
        raise BizError('预警不存在', 'NO_ALERT', 404)
    action = (data.get('action') or '').upper()
    note = (data.get('note') or '').strip()
    if action not in ('ACK', 'CLOSED'):
        raise BizError('处置动作只能为 ACK（受理）或 CLOSED（关闭）')
    if not note:
        raise BizError('请填写处置意见（受理/关闭都必须留痕）')
    if a['status'] == 'CLOSED':
        raise BizError('该预警已关闭，不能重复处置')
    conn.execute('UPDATE risk_alerts SET status=?, handler_id=?, handle_note=?, handled_at=? WHERE id=?',
                 (action, user['id'], note, db.now(), aid))
    audit(conn, user, 'RISK_HANDLE', 'risk:alert:%s' % a['alert_no'], '%s %s' % (ALERT_STATUS[action], note))
    return {'id': aid, 'status': action, 'status_label': ALERT_STATUS[action], 'note': note}


def fee_ledger(conn, date_from='', date_to=''):
    """手续费收入台账：从 6021 等收入科目分录取数，按业务种类汇总 + 明细。"""
    args, w = [], "WHERE e.status='POSTED' AND (l.subject_code LIKE '6021%' OR l.subject_code LIKE '602%')"
    if date_from:
        w += ' AND e.business_date>=?'
        args.append(date_from)
    if date_to:
        w += ' AND e.business_date<=?'
        args.append(date_to)
    rows = conn.execute('SELECT e.business_date, e.voucher_no, l.subject_code, l.amount_fen, l.summary, '
                        's.name AS subject_name FROM journal_lines l JOIN journal_entries e ON e.id=l.entry_id '
                        'LEFT JOIN accounting_subjects s ON s.code=l.subject_code %s ORDER BY e.id' % w, args).fetchall()
    items, by_kind = [], {}
    total = 0
    for r in rows:
        amt = r['amount_fen'] if True else 0
        total += amt
        summary = r['summary'] or ''
        kind = '其他手续费'
        for key, label in (('支票', '支票'), ('本票', '本票'), ('汇票', '汇票'), ('汇兑', '汇兑'),
                           ('委托收款', '委托收款'), ('代扣', '代扣'), ('贴现', '贴现'), ('转账', '转账')):
            if key in summary:
                kind = label
                break
        by_kind.setdefault(kind, {'kind': kind, 'amount_fen': 0, 'count': 0})
        by_kind[kind]['amount_fen'] += amt
        by_kind[kind]['count'] += 1
        items.append({'date': r['business_date'], 'voucher_no': r['voucher_no'],
                      'subject': '%s %s' % (r['subject_code'], r['subject_name'] or ''),
                      'kind': kind, 'summary': summary, 'amount': yuan(amt)})
    kinds = sorted(by_kind.values(), key=lambda x: -x['amount_fen'])
    for k in kinds:
        k['amount'] = yuan(k.pop('amount_fen'))
    return {'items': items, 'kinds': kinds, 'total': yuan(total), 'count': len(items)}


# ---------------------------------------------------------------- 贷款逾期分层

BUCKETS = [
    ('CURRENT', '未逾期', 0, 0),
    ('B1', '1–90 天', 1, 90),
    ('B2', '91–180 天', 91, 180),
    ('B3', '181–360 天', 181, 360),
    ('B4', '360 天以上', 361, 99999),
]


def loan_aging(conn, date_to=''):
    base = date_to or datetime.date.today().isoformat()
    rows = conn.execute("SELECT l.*, c.name AS customer_name FROM loans l LEFT JOIN customers c ON c.id=l.customer_id "
                        "WHERE l.status IN ('ACTIVE','OVERDUE') ORDER BY l.id").fetchall()
    buckets = {k: {'key': k, 'label': label, 'count': 0, 'balance_fen': 0} for k, label, _, _ in BUCKETS}
    items, total_fen = [], 0
    for r in rows:
        bal = r['balance_fen'] or 0
        total_fen += bal
        # 逾期天数：以“应还日/到期日”与基准日比较，优先用已存 overdue_days
        days = r['overdue_days'] or 0
        due = r['next_due_date'] or r['maturity_date']
        if due and bal > 0:
            try:
                delta = (datetime.date.fromisoformat(base) - datetime.date.fromisoformat(due[:10])).days
                days = max(delta, days)
            except Exception:
                pass
        b = None
        for k, label, lo, hi in BUCKETS:
            if lo <= days <= hi:
                b = k
                break
        b = b or 'B4'
        buckets[b]['count'] += 1
        buckets[b]['balance_fen'] += bal
        items.append({'loan_no': r['loan_no'], 'customer_name': r['customer_name'] or '',
                      'balance': yuan(bal), 'days': days, 'bucket': b,
                      'bucket_label': dict((k, l) for k, l, _, _ in BUCKETS)[b],
                      'classification': r['classification'] or 'NORMAL',
                      'classification_label': CLASS_LABEL.get(r['classification'] or 'NORMAL', r['classification'] or '正常'),
                      'maturity_date': r['maturity_date'] or '', 'due_date': due or ''})
    out = []
    for k, label, _, _ in BUCKETS:
        b = buckets[k]
        b['balance'] = yuan(b['balance_fen'])
        b['ratio'] = round(b['balance_fen'] * 100.0 / total_fen, 2) if total_fen else 0
        out.append(b)
    return {'date': base, 'items': items, 'buckets': out, 'total': yuan(total_fen), 'count': len(rows)}
