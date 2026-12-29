# -*- coding: utf-8 -*-
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import db

c = db.connect()
print('--- 分类统计')
for r in c.execute('SELECT category, COUNT(*) n FROM listed_banks GROUP BY category'):
    print(dict(r))
print('--- 指标行数', c.execute('SELECT COUNT(*) FROM bank_yearly_metrics').fetchone()[0])
print('--- ROA 2025 Top3')
for r in c.execute("SELECT b.code, b.name, m.value FROM bank_yearly_metrics m JOIN listed_banks b ON b.code=m.bank_code "
                   "WHERE m.metric_code='roa' AND m.year=2025 AND m.value IS NOT NULL ORDER BY m.value DESC LIMIT 3"):
    print(dict(r))
print('--- 农商行样例')
for r in c.execute("SELECT code,name,category FROM listed_banks WHERE name LIKE '%农商%'"):
    print(dict(r))
print('--- 空值统计（不良率）',
      c.execute("SELECT COUNT(*) FROM bank_yearly_metrics WHERE metric_code='npl_ratio' AND value IS NULL").fetchone()[0])
