# -*- coding: utf-8 -*-
"""v1.3 报表中心：科目发生额表、试算平衡表、资产负债表、利润表，支持期间筛选与 CSV 导出。"""
import csv
import io

from . import engine
from .core import BizError, require, yuan

REPORTS = {'turnover': '科目发生额表', 'trial': '试算平衡表', 'balance': '资产负债表', 'income': '利润表'}


def turnover(conn, date_from='', date_to=''):
    """科目发生额表：期间借/贷发生额 + 期末余额。"""
    args, w = [], "WHERE e.status='POSTED' AND (s.category IS NULL OR s.category <> 'OFF_BALANCE')"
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
                        'GROUP BY l.subject_code ORDER BY l.subject_code' % w, args).fetchall()
    # 期初余额：期间开始前的累计
    ob = {}
    if date_from:
        for r in conn.execute('SELECT l.subject_code, '
                              'SUM(CASE WHEN l.direction="DEBIT" THEN l.amount_fen ELSE -l.amount_fen END) v '
                              'FROM journal_lines l JOIN journal_entries e ON e.id=l.entry_id '
                              'WHERE e.status="POSTED" AND e.business_date<? GROUP BY l.subject_code', (date_from,)):
            ob[r['subject_code']] = r['v']
    items, td, tc = [], 0, 0
    for r in rows:
        d, c = r['d'] or 0, r['c'] or 0
        td += d
        tc += c
        signed = ob.get(r['subject_code'], 0) + d - c
        items.append({'subject_code': r['subject_code'], 'name': r['name'] or '',
                      'category': r['category'] or '', 'opening': yuan(ob.get(r['subject_code'], 0)),
                      'debit': yuan(d), 'credit': yuan(c),
                      'balance': yuan(abs(signed)), 'side': '借' if signed >= 0 else '贷'})
    return {'date_from': date_from, 'date_to': date_to, 'items': items,
            'total_debit': yuan(td), 'total_credit': yuan(tc), 'balanced': td == tc}


def trial(conn, date_to=''):
    tb = engine.trial_balance(conn, date_to)
    return tb


def balance(conn, date_to=''):
    return engine.balance_sheet(conn, date_to)


def income(conn, date_from='', date_to=''):
    return engine.income_statement(conn, date_from, date_to)


def export_csv(conn, kind, date_from='', date_to=''):
    kind = (kind or '').lower()
    if kind not in REPORTS:
        raise BizError('报表类型只能为 turnover/trial/balance/income')
    buf = io.StringIO()
    wr = csv.writer(buf)
    if kind == 'turnover':
        d = turnover(conn, date_from, date_to)
        wr.writerow(['科目代码', '科目名称', '类别', '期初余额', '借方发生额', '贷方发生额', '期末余额', '方向'])
        for i in d['items']:
            wr.writerow([i['subject_code'], i['name'], i['category'], i['opening'], i['debit'], i['credit'],
                         i['balance'], i['side']])
        wr.writerow(['合计', '', '', '', d['total_debit'], d['total_credit'], '', ''])
    elif kind == 'trial':
        d = trial(conn, date_to)
        wr.writerow(['科目代码', '科目名称', '类别', '借方发生额', '贷方发生额', '余额', '方向'])
        for i in d['items']:
            wr.writerow([i['subject_code'], i['name'], i['category'], i['debit'], i['credit'],
                         i['balance'], i['side']])
        wr.writerow(['合计', '', '', d['total_debit'], d['total_credit'], '', ''])
    elif kind == 'balance':
        d = balance(conn, date_to)
        wr.writerow(['项目', '金额'])
        for k in ('assets', 'liabilities', 'equity', 'equity_total'):
            if k in d:
                wr.writerow([{'assets': '资产合计', 'liabilities': '负债合计', 'equity': '实收资本与留存',
                              'equity_total': '负债及所有者权益合计'}[k], d[k]])
    else:
        d = income(conn, date_from, date_to)
        wr.writerow(['项目', '金额'])
        for i in d.get('detail', []):
            wr.writerow([i.get('item') or i.get('name'), i.get('amount')])
        for k, label in (('income', '收入合计'), ('expense', '支出合计'), ('profit', '净利润')):
            if k in d:
                wr.writerow([label, d[k]])
    name = '%s_%s_%s.csv' % (REPORTS[kind], date_from or 'START', date_to or 'NOW')
    return name, buf.getvalue()


def overview(conn, date_from='', date_to=''):
    """报表中心首页汇总。"""
    tb = trial(conn, date_to)
    bs = balance(conn, date_to)
    inc = income(conn, date_from, date_to)
    return {'trial': {'balanced': tb['balanced'], 'total_debit': tb['total_debit'],
                      'total_credit': tb['total_credit'], 'count': len(tb['items'])},
            'balance': bs, 'income': inc,
            'reports': [{'key': k, 'name': v} for k, v in REPORTS.items()]}
