# -*- coding: utf-8 -*-
"""上市商业银行面板数据：解析、指标字典、导入校验、同业分析。"""
import csv
import datetime
import hashlib
import io
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET

from . import db
from .core import BizError, audit

NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'

# 指标字典：code, 中文名, 单位, 方向, 源列名, 缩放系数, 指标分类
METRICS = [
    ('loan_total', '贷款总额', '亿元', 'NEUTRAL', '贷款总额亿元', 1, '存贷情况'),
    ('deposit_total', '存款总额', '亿元', 'NEUTRAL', '存款总额亿元', 1, '存贷情况'),
    ('green_credit_balance', '绿色信贷余额', '亿元', 'POSITIVE', '绿色信贷余额亿元', 1, '存贷情况'),
    ('green_credit_ratio', '绿色信贷比例', '%', 'POSITIVE', '绿色信贷比例', 100, '存贷情况'),
    ('loan_loss_provision', '贷款减值准备', '亿元', 'NEUTRAL', '贷款减值准备亿元', 1, '存贷情况'),
    ('top1_customer_loan_ratio', '单一最大客户贷款比例', '%', 'NEGATIVE', '单一最大客户贷款比例', 1, '存贷情况'),
    ('loan_deposit_ratio', '存贷款比率', '%', 'NEUTRAL', '存贷款比率(%)（贷/存）', 1, '存贷情况'),
    ('npl_ratio', '不良贷款率', '%', 'NEGATIVE', '不良贷款率', 1, '存贷情况'),
    ('npl_balance', '不良贷款余额', '亿元', 'NEGATIVE', '不良贷款余额亿元', 1, '存贷情况'),
    ('provision_coverage', '不良贷款拨备覆盖率', '%', 'POSITIVE', '不良贷款拨备覆盖率(%)', 1, '存贷情况'),
    ('nim', '净息差', '%', 'POSITIVE', '净息差', 1, '存贷情况'),
    ('nis', '净利差', '%', 'POSITIVE', '净利差', 1, '存贷情况'),
    ('car', '资本充足率', '%', 'POSITIVE', '资本充足率(%)', 1, '存贷情况'),
    ('cost_income_ratio', '成本收入比', '%', 'NEGATIVE', '成本收入比', 1, '存贷情况'),
    ('rwa', '加权风险资产净额', '亿元', 'NEUTRAL', '加权风险资产净额亿元', 1, '存贷情况'),
    ('leverage_ratio', '杠杆率', '%', 'NEUTRAL', '杠杆率(%)', 1, '存贷情况'),
    ('liquidity_ratio', '流动性比例', '%', 'POSITIVE', '流动性比例(%)', 1, '存贷情况'),
    ('total_assets', '总资产', '亿元', 'POSITIVE', '总资产亿元', 1, '财务指标'),
    ('total_liabilities', '总负债', '亿元', 'NEUTRAL', '总负债亿元', 1, '财务指标'),
    ('net_assets', '净资产', '亿元', 'POSITIVE', '净资产亿元', 1, '财务指标'),
    ('asset_liability_ratio', '资产负债率', '%', 'NEGATIVE', '资产负债率(%)', 1, '财务指标'),
    ('equity_multiplier', '权益乘数', '倍', 'NEGATIVE', '权益乘数', 1, '财务指标'),
    ('revenue', '营业收入', '亿元', 'POSITIVE', '营业收入亿元', 1, '财务指标'),
    ('interest_income', '利息收入', '亿元', 'POSITIVE', '利息收入亿元', 1, '财务指标'),
    ('net_interest_income', '利息净收入', '亿元', 'POSITIVE', '利息净收入亿元', 1, '财务指标'),
    ('fee_income', '手续费及佣金收入', '亿元', 'POSITIVE', '手续费及佣金收入亿元', 1, '财务指标'),
    ('admin_expense', '业务及管理费', '亿元', 'NEUTRAL', '业务及管理费亿元', 1, '财务指标'),
    ('net_profit', '净利润', '亿元', 'POSITIVE', '净利润亿元', 1, '财务指标'),
    ('net_asset_liability_ratio', '净资产负债率', '%', 'NEGATIVE', '净资产负债率', 1, '财务指标'),
    ('revenue_yoy', '营业收入同比增长率', '%', 'POSITIVE', '营业收入同比增长率(%)', 1, '财务指标'),
    ('roa', '总资产收益率 ROA', '%', 'POSITIVE', '总资产收益率（ROA）(%)', 1, '财务指标'),
    ('roe', '净资产收益率 ROE', '%', 'POSITIVE', '净资产收益率（ROE）(%)', 1, '财务指标'),
    ('eps', '基本每股收益', '元', 'POSITIVE', '基本每股收益', 1, '财务指标'),
    ('revenue_per_share', '每股营业收入', '元', 'POSITIVE', '每股营业收入', 1, '财务指标'),
    ('top1_holder_ratio', '第一大股东持股比例', '%', 'NEUTRAL', '第一大股东持股比例%', 1, '公司治理'),
    ('independent_director_ratio', '独立董事比例', '%', 'POSITIVE', '独立董事比例', 100, '公司治理'),
    ('ceo_duality', '董事长与总经理二职合一', '1=是', 'NEUTRAL', '董事长与总经理是否二职合一（0否，1是）', 1, '公司治理'),
    ('employees', '员工人数', '人', 'NEUTRAL', '员工人数', 1, '公司治理'),
]

BANK_FIELDS = [
    ('证券代码', 'code'), ('证券简称', 'name'), ('公司属性', 'company_attr'), ('省份', 'province'),
    ('城市', 'city'), ('成立日期', 'found_date'), ('上市日期', 'list_date'), ('上市地点', 'exchange'),
    ('上市板块', 'board'),
]

STATE_OWNED = ['工商银行', '农业银行', '中国银行', '建设银行', '交通银行', '邮储银行']
JOINT_STOCK = ['平安银行', '浦发银行', '华夏银行', '光大银行', '民生银行', '兴业银行', '招商银行', '浙商银行', '中信银行']


def category_of(name):
    base = name.replace('股份有限公司', '').replace('有限公司', '')
    for n in STATE_OWNED:
        if n in name or name in n:
            return '国有大型商业银行'
    for n in JOINT_STOCK:
        if n in name:
            return '全国性股份制银行'
    if '农商' in name:
        return '农村商业银行'
    return '城市商业银行'


def excel_date(v):
    try:
        n = float(v)
    except (TypeError, ValueError):
        return v or None
    if n < 1000:
        return None
    return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(n))).isoformat()


def col_index(ref):
    m = re.match(r'([A-Z]+)', ref or '')
    if not m:
        return 0
    n = 0
    for ch in m.group(1):
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_sheets(path):
    """返回 [(sheet_name, rows)]。"""
    z = zipfile.ZipFile(path)
    shared = []
    if 'xl/sharedStrings.xml' in z.namelist():
        root = ET.fromstring(z.read('xl/sharedStrings.xml'))
        for si in root.findall(NS + 'si'):
            shared.append(''.join(t.text or '' for t in si.iter(NS + 't')))
    wb = ET.fromstring(z.read('xl/workbook.xml'))
    names = [s.get('name') for s in wb.iter(NS + 'sheet')]
    result = []
    for idx, name in enumerate(names, start=1):
        p = 'xl/worksheets/sheet%d.xml' % idx
        if p not in z.namelist():
            continue
        root = ET.fromstring(z.read(p))
        rows = []
        for row in root.iter(NS + 'row'):
            vals = {}
            for c in row.findall(NS + 'c'):
                ci = col_index(c.get('r'))
                t = c.get('t')
                v = c.find(NS + 'v')
                isel = c.find(NS + 'is')
                if t == 's' and v is not None:
                    val = shared[int(v.text)]
                elif t == 'inlineStr' and isel is not None:
                    val = ''.join(x.text or '' for x in isel.iter(NS + 't'))
                elif v is not None:
                    val = v.text
                else:
                    val = ''
                vals[ci] = val
            rows.append([vals.get(i, '') for i in range(max(vals) + 1)] if vals else [])
        result.append((name, rows))
    z.close()
    return result


def ensure_metric_defs(conn):
    for code, cn, unit, direction, src, scale, cat in METRICS:
        conn.execute('INSERT OR REPLACE INTO metric_definitions(code,cn_name,unit,direction,source_column,scale,'
                     'category,data_type,missing_rule,note) VALUES(?,?,?,?,?,?,?,?,?,?)',
                     (code, cn, unit, direction, src, scale, cat, 'DECIMAL',
                      '空值保存为 NULL(NA)，不填 0；0 视为真实数值',
                      '数据来源：中国证监会、上市公司银行年报（用户提供面板数据）'))


def import_panel(conn, path, user_id, version='v1.0'):
    """导入 .xlsx 面板数据；返回报告。任何合法行都会入库，错误行进清单。"""
    ensure_metric_defs(conn)
    sheets = read_sheets(path)
    if not sheets:
        raise BizError('无法解析 Excel 文件')
    target = None
    for name, rows in sheets:
        if rows and any('证券代码' in str(x) for x in rows[0]):
            target = (name, rows)
            break
    if not target:
        raise BizError('未找到包含“证券代码”表头的工作表')
    sheet, rows = target
    header = [str(x).strip() for x in rows[0]]
    colmap = {}
    for i, h in enumerate(header):
        colmap[h] = i
    missing_cols = [src for _, _, _, _, src, _, _ in METRICS if src not in colmap]
    code_col = colmap.get('证券代码')
    year_col = colmap.get('year', colmap.get('年份'))
    if code_col is None or year_col is None:
        raise BizError('缺少必需列：证券代码 / year')
    seen = set()
    errors = []
    banks = {}
    inserts = []
    rows_total = 0
    missing_cells = 0
    for ridx, row in enumerate(rows[1:], start=2):
        if not row or not str(row[code_col] if code_col < len(row) else '').strip():
            continue
        rows_total += 1
        raw_code = str(row[code_col]).strip()
        code = raw_code.split('.')[0].zfill(6) if raw_code.replace('.', '').isdigit() else raw_code.zfill(6)
        try:
            year = int(float(row[year_col]))
        except (IndexError, ValueError):
            errors.append({'row': ridx, 'error': '年份无法识别', 'value': row[year_col] if year_col < len(row) else ''})
            continue
        if year < 2007 or year > 2025:
            errors.append({'row': ridx, 'error': '年份超出范围 2007-2025', 'value': year})
            continue
        if (code, year) in seen:
            errors.append({'row': ridx, 'error': '重复记录（证券代码+年份）', 'value': '%s/%s' % (code, year)})
            continue
        seen.add((code, year))
        name = str(row[colmap['证券简称']]).strip() if '证券简称' in colmap else code
        banks[code] = {
            'name': name, 'category': category_of(name),
            'province': row[colmap['省份']] if '省份' in colmap and colmap['省份'] < len(row) else None,
            'city': row[colmap['城市']] if '城市' in colmap and colmap['城市'] < len(row) else None,
            'company_attr': row[colmap['公司属性']] if '公司属性' in colmap and colmap['公司属性'] < len(row) else None,
            'list_date': excel_date(row[colmap['上市日期']]) if '上市日期' in colmap and colmap['上市日期'] < len(row) else None,
            'exchange': row[colmap['上市地点']] if '上市地点' in colmap and colmap['上市地点'] < len(row) else None,
            'board': row[colmap['上市板块']] if '上市板块' in colmap and colmap['上市板块'] < len(row) else None,
        }
        for mcode, cn, unit, direction, src, scale, cat in METRICS:
            ci = colmap.get(src)
            if ci is None:
                continue
            val = row[ci] if ci < len(row) else ''
            if val is None or str(val).strip() == '':
                missing_cells += 1
                inserts.append((code, year, mcode, None, version))
                continue
            try:
                num = float(val)
            except (TypeError, ValueError):
                errors.append({'row': ridx, 'error': '指标非数值：%s' % cn, 'value': val})
                inserts.append((code, year, mcode, None, version))
                missing_cells += 1
                continue
            inserts.append((code, year, mcode, num * scale, version))
    if not inserts:
        raise BizError('没有可导入的有效数据行')
    cur = conn.cursor()
    conn.execute('BEGIN IMMEDIATE')
    try:
        for code, b in banks.items():
            cur.execute('INSERT INTO listed_banks(code,name,category,province,city,company_attr,list_date,exchange,board) '
                        'VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET name=excluded.name, '
                        'category=excluded.category, province=excluded.province, city=excluded.city',
                        (code, b['name'], b['category'], b['province'], b['city'], b['company_attr'],
                         b['list_date'], b['exchange'], b['board']))
        cur.executemany('INSERT OR REPLACE INTO bank_yearly_metrics(bank_code,year,metric_code,value,version) '
                        'VALUES(?,?,?,?,?)', inserts)
        h = hashlib.sha256(open(path, 'rb').read()).hexdigest()[:16]
        report = {'sheet': sheet, 'rows_total': rows_total, 'banks': len(banks),
                  'metrics': len(METRICS), 'errors': errors[:200], 'error_count': len(errors),
                  'missing_cells': missing_cells, 'missing_columns': missing_cols,
                  'years': sorted({y for _, y in seen})}
        cur.execute('INSERT INTO data_import_batches(file_name,file_hash,sheet,rows_total,rows_ok,rows_rejected,'
                    'missing_cells,version,imported_by,imported_at,report) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                    (os.path.basename(path), h, sheet, rows_total, rows_total - len(errors), len(errors),
                     missing_cells, version, user_id, db.now(), json.dumps(report, ensure_ascii=False)))
        batch_id = cur.lastrowid
        conn.execute('COMMIT')
    except Exception:
        conn.execute('ROLLBACK')
        raise
    report['batch_id'] = batch_id
    return report


# ---------------------------------------------------------------- 内置数据集
SEED_NAME = 'panel_seed.csv'


def seed_csv_path():
    """内置面板数据（随程序分发），源码态与 EXE 冻结态都能找到。"""
    import sys
    cands = [os.path.join(os.path.dirname(os.path.abspath(__file__)), SEED_NAME)]
    if getattr(sys, '_MEIPASS', None):
        cands.append(os.path.join(sys._MEIPASS, 'app', SEED_NAME))
        cands.append(os.path.join(sys._MEIPASS, 'data', SEED_NAME))
    cands.append(os.path.join(db.ROOT, 'data', SEED_NAME))
    cands.append(os.path.join(db.DATA_DIR, SEED_NAME))
    for p in cands:
        if os.path.exists(p):
            return p
    return None


def seed_panel(conn, version='seed-v1'):
    """首次启动时把内置的 42 家上市银行 2007-2025 面板数据灌入数据库。"""
    if conn.execute('SELECT COUNT(*) c FROM listed_banks').fetchone()['c']:
        return None
    path = seed_csv_path()
    if not path:
        return None
    ensure_metric_defs(conn)
    banks, inserts, years = {}, [], set()
    missing = 0
    with open(path, 'r', encoding='utf-8-sig', newline='') as f:
        for row in csv.DictReader(f):
            code = (row.get('code') or '').strip()
            if not code:
                continue
            try:
                year = int(row['year'])
            except (KeyError, ValueError):
                continue
            years.add(year)
            if code not in banks:
                banks[code] = (code, row.get('name') or code, row.get('category') or category_of(row.get('name') or ''),
                               row.get('province') or None, row.get('city') or None,
                               row.get('company_attr') or None, row.get('list_date') or None,
                               row.get('exchange') or None, row.get('board') or None)
            raw = (row.get('value') or '').strip()
            if raw in ('', 'NA', 'null', 'None'):
                missing += 1
                inserts.append((code, year, row['metric_code'], None, version))
                continue
            try:
                inserts.append((code, year, row['metric_code'], float(raw), version))
            except ValueError:
                missing += 1
                inserts.append((code, year, row['metric_code'], None, version))
    if not inserts:
        return None
    cur = conn.cursor()
    conn.execute('BEGIN IMMEDIATE')
    try:
        cur.executemany('INSERT OR IGNORE INTO listed_banks(code,name,category,province,city,company_attr,list_date,'
                        'exchange,board) VALUES(?,?,?,?,?,?,?,?,?)', list(banks.values()))
        cur.executemany('INSERT OR REPLACE INTO bank_yearly_metrics(bank_code,year,metric_code,value,version) '
                        'VALUES(?,?,?,?,?)', inserts)
        h = hashlib.sha256(open(path, 'rb').read()).hexdigest()[:16]
        report = {'sheet': '内置数据集', 'rows_total': len({(c, y) for c, y, _, _, _ in inserts}),
                  'banks': len(banks), 'metrics': len(METRICS), 'errors': [], 'error_count': 0,
                  'missing_cells': missing, 'missing_columns': [],
                  'years': [min(years), max(years)], 'note': '随程序内置的 A 股上市银行 2007-2025 年度面板数据'}
        cur.execute('INSERT INTO data_import_batches(file_name,file_hash,sheet,rows_total,rows_ok,rows_rejected,'
                    'missing_cells,version,imported_by,imported_at,report) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                    (SEED_NAME, h, '内置数据集', report['rows_total'], report['rows_total'], 0, missing,
                     version, 8, db.now(), json.dumps(report, ensure_ascii=False)))
        conn.execute('COMMIT')
    except Exception:
        conn.execute('ROLLBACK')
        raise
    return report


# ---------------------------------------------------------------- 分析
def banks(conn):
    return [dict(r) for r in conn.execute('SELECT * FROM listed_banks ORDER BY category, code').fetchall()]


def metric_defs(conn):
    ensure_metric_defs(conn)
    return [dict(r) for r in conn.execute('SELECT * FROM metric_definitions ORDER BY category, rowid').fetchall()]


def years(conn):
    return [r[0] for r in conn.execute('SELECT DISTINCT year FROM bank_yearly_metrics ORDER BY year').fetchall()]


def rank(conn, metric='roa', year=2025, category='', order='desc', limit=42):
    m = conn.execute('SELECT * FROM metric_definitions WHERE code=?', (metric,)).fetchone()
    if not m:
        raise BizError('指标不存在')
    where = ['m.metric_code=?', 'm.year=?', 'm.value IS NOT NULL']
    args = [metric, int(year)]
    if category:
        where.append('b.category=?')
        args.append(category)
    rows = conn.execute('SELECT b.code, b.name, b.category, b.province, m.value FROM bank_yearly_metrics m '
                        'JOIN listed_banks b ON b.code=m.bank_code WHERE ' + ' AND '.join(where) +
                        ' ORDER BY m.value %s LIMIT ?' % ('DESC' if order == 'desc' else 'ASC'),
                        args + [limit]).fetchall()
    total = conn.execute('SELECT COUNT(DISTINCT b.code) FROM listed_banks b %s'
                         % ('WHERE category=?' if category else ''), [category] if category else []).fetchone()[0]
    miss = conn.execute('SELECT COUNT(*) FROM bank_yearly_metrics WHERE metric_code=? AND year=? AND value IS NULL',
                        (metric, int(year))).fetchone()[0]
    items = []
    for i, r in enumerate(rows, start=1):
        items.append({'rank': i, 'code': r['code'], 'name': r['name'], 'category': r['category'],
                      'province': r['province'], 'value': round(r['value'], 4),
                      'unit': m['unit'], 'metric': m['cn_name']})
    return {'metric': dict(m), 'year': int(year), 'items': items, 'sample': len(rows),
            'missing': miss, 'banks_total': total,
            'direction': m['direction'], 'order': order}


def trend(conn, bank_code, metric='roa'):
    m = conn.execute('SELECT * FROM metric_definitions WHERE code=?', (metric,)).fetchone()
    b = conn.execute('SELECT * FROM listed_banks WHERE code=?', (bank_code,)).fetchone()
    if not b:
        raise BizError('银行不存在')
    rows = conn.execute('SELECT year, value FROM bank_yearly_metrics WHERE bank_code=? AND metric_code=? '
                        'ORDER BY year', (bank_code, metric)).fetchall()
    return {'bank': dict(b), 'metric': dict(m) if m else {'code': metric},
            'series': [{'year': r['year'], 'value': None if r['value'] is None else round(r['value'], 4)}
                       for r in rows]}


def compare(conn, metric='roa', year=2025):
    rows = conn.execute('SELECT b.category, AVG(m.value) v, COUNT(m.value) c, MIN(m.value) mn, MAX(m.value) mx '
                        'FROM bank_yearly_metrics m JOIN listed_banks b ON b.code=m.bank_code '
                        'WHERE m.metric_code=? AND m.year=? AND m.value IS NOT NULL GROUP BY b.category',
                        (metric, int(year))).fetchall()
    return {'year': int(year), 'items': [{'category': r['category'], 'avg': round(r['v'], 3),
                                          'count': r['c'], 'min': round(r['mn'], 3), 'max': round(r['mx'], 3)}
                                         for r in rows]}


def scatter(conn, year=2025, x='roa', y='npl_ratio'):
    rows = conn.execute(
        'SELECT b.code, b.name, b.category, mx.value xv, my.value yv FROM listed_banks b '
        'JOIN bank_yearly_metrics mx ON mx.bank_code=b.code AND mx.year=? AND mx.metric_code=? AND mx.value IS NOT NULL '
        'JOIN bank_yearly_metrics my ON my.bank_code=b.code AND my.year=? AND my.metric_code=? AND my.value IS NOT NULL',
        (int(year), x, int(year), y)).fetchall()
    dx = conn.execute('SELECT cn_name FROM metric_definitions WHERE code=?', (x,)).fetchone()
    dy = conn.execute('SELECT cn_name FROM metric_definitions WHERE code=?', (y,)).fetchone()
    return {'x': dict(dx) if dx else {'cn_name': x}, 'y': dict(dy) if dy else {'cn_name': y}, 'year': int(year),
            'points': [{'code': r['code'], 'name': r['name'], 'category': r['category'],
                        'x': round(r['xv'], 3), 'y': round(r['yv'], 3)} for r in rows]}


def stats(conn, metric='roa', year=2025):
    rows = conn.execute('SELECT value FROM bank_yearly_metrics WHERE metric_code=? AND year=? AND value IS NOT NULL',
                        (metric, int(year))).fetchall()
    vals = sorted(r['value'] for r in rows)
    if not vals:
        return {'count': 0}
    n = len(vals)
    mean = sum(vals) / n
    var = sum((v - mean) ** 2 for v in vals) / max(1, n - 1)
    def q(p):
        idx = min(n - 1, max(0, int(round((n - 1) * p))))
        return vals[idx]
    m = conn.execute('SELECT cn_name, unit FROM metric_definitions WHERE code=?', (metric,)).fetchone()
    return {'metric': dict(m) if m else {'cn_name': metric}, 'year': int(year), 'count': n,
            'mean': round(mean, 3), 'std': round(var ** 0.5, 3), 'min': round(vals[0], 3),
            'p25': round(q(0.25), 3), 'median': round(q(0.5), 3), 'p75': round(q(0.75), 3),
            'max': round(vals[-1], 3)}


def export_csv(conn, metric='roa', year=2025):
    r = rank(conn, metric, year, '', 'desc', 100)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(['排名', '证券代码', '证券简称', '银行类别', '省份', r['metric']['cn_name'] + '(' + r['metric']['unit'] + ')', '年份'])
    for i in r['items']:
        w.writerow([i['rank'], i['code'], i['name'], i['category'], i['province'], i['value'], r['year']])
    w.writerow([])
    w.writerow(['数据来源：中国证监会、上市公司银行年报（用户提供面板数据）；缺失值以空表示，未按 0 处理'])
    return '\ufeff' + buf.getvalue()


def import_batches(conn):
    rows = conn.execute('SELECT b.*, u.real_name FROM data_import_batches b LEFT JOIN users u ON u.id=b.imported_by '
                        'ORDER BY b.id DESC').fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d['report'] = json.loads(r['report']) if r['report'] else None
        out.append(d)
    return out


def coverage(conn):
    rows = conn.execute('SELECT b.category, COUNT(DISTINCT b.code) banks, COUNT(m.id) rows_, '
                        'SUM(CASE WHEN m.value IS NULL THEN 1 ELSE 0 END) missing, MIN(m.year) miny, MAX(m.year) maxy '
                        'FROM listed_banks b LEFT JOIN bank_yearly_metrics m ON m.bank_code=b.code '
                        'GROUP BY b.category').fetchall()
    return [dict(r) for r in rows]
