# -*- coding: utf-8 -*-
"""BPSP v2.4 六册操作手册构建器：读取 src/*.md -> 离线 HTML（含封面/目录/打印样式）+ index.html。
用法：python _build_manuals.py
PDF 由外部 Edge headless 可选生成，本脚本只保证 HTML 必做。"""
import os
import re
import html
import glob

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, 'src')
DATE = '2026-12-31'

META = {
    '01': dict(out='01-学生手册-普通柜员.html', role='学生 · 普通柜员', account='teller01 / Bank@123',
               title='学生操作手册（一）普通柜员', color='#1d4ed8',
               sub='柜面个人业务与 v2.4 七项 P0 新业务主实训岗位'),
    '02': dict(out='02-学生手册-综合柜员.html', role='学生 · 综合柜员', account='teller02 / Bank@123',
               title='学生操作手册（二）综合柜员', color='#0e7490',
               sub='全品类一窗通办、现金凭证与尾箱交接协同'),
    '03': dict(out='03-学生手册-会计.html', role='学生 · 会计', account='account01 / Bank@123',
               title='学生操作手册（三）会计', color='#7c3aed',
               sub='会计分录、科目计息、对账与账户生命周期账务'),
    '04': dict(out='04-学生手册-客户经理.html', role='学生 · 客户经理', account='loan01 / Bank@123',
               title='学生操作手册（四）客户经理', color='#b45309',
               sub='客户尽调、贷款全流程与 E35/E36 拓展任务主考'),
    '05': dict(out='05-教师手册.html', role='教师', account='teacher / Teach@123',
               title='教师操作手册', color='#be123c',
               sub='多机管控中心：批量建号/营业强控/统一考试强收/布置下发/汇聚成绩册，以及四通道 SOP 与学情评价'),
    '06': dict(out='06-系统管理员手册.html', role='系统管理员', account='admin / Admin@123',
               title='系统管理员操作手册', color='#15803d',
               sub='三模式部署、多机同步运维、用户权限、数据迁移备份、安全与打包'),
}

CSS = """
:root{--brand:__BRAND__;}
*{box-sizing:border-box}
body{margin:0;font-family:"Microsoft YaHei","PingFang SC","Segoe UI",sans-serif;color:#1f2937;background:#f1f5f9;line-height:1.75;font-size:15px}
a{color:var(--brand);text-decoration:none}
.layout{display:flex;max-width:1280px;margin:0 auto}
nav.toc{width:250px;flex:0 0 250px;position:sticky;top:0;height:100vh;overflow-y:auto;background:#0f172a;color:#cbd5e1;padding:18px 14px;font-size:13px}
nav.toc .brand{color:#fff;font-weight:800;font-size:15px;line-height:1.4;margin-bottom:4px}
nav.toc .ver{color:#7dd3fc;font-size:12px;margin-bottom:14px}
nav.toc a{display:block;color:#cbd5e1;padding:5px 9px;border-radius:7px;margin:1px 0}
nav.toc a:hover{background:#1e293b;color:#fff}
main{flex:1;min-width:0;background:#fff;margin:0 22px 60px;padding:0 46px 60px;border-radius:0 0 16px 16px;box-shadow:0 4px 24px rgba(15,23,42,.08)}
.cover{background:linear-gradient(135deg,__BRAND__,#1e3a8a);color:#fff;margin:0 -46px 30px;padding:54px 46px 40px;border-radius:0 0 18px 18px}
.cover .kicker{font-size:13px;letter-spacing:2px;opacity:.85}
.cover h1{margin:10px 0 8px;font-size:32px;line-height:1.3}
.cover .sub{font-size:15px;opacity:.92;margin-bottom:22px}
.cover .meta{display:flex;flex-wrap:wrap;gap:10px}
.cover .meta span{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.25);padding:5px 13px;border-radius:999px;font-size:13px}
h2{font-size:22px;color:var(--brand);border-left:6px solid var(--brand);padding-left:12px;margin:38px 0 14px;scroll-margin-top:14px}
h3{font-size:17.5px;color:#0f172a;margin:26px 0 10px;padding-bottom:5px;border-bottom:1px dashed #e2e8f0}
h4{font-size:15.5px;color:#334155;margin:18px 0 8px}
p{margin:9px 0}
ul,ol{margin:9px 0;padding-left:26px}
li{margin:4px 0}
table{border-collapse:collapse;width:100%;margin:14px 0;font-size:13.6px;background:#fff}
th,td{border:1px solid #e2e8f0;padding:8px 10px;text-align:left;vertical-align:top}
th{background:#f8fafc;color:#334155;font-weight:700}
tbody tr:nth-child(even){background:#f8fafc}
code{background:#eef2ff;color:#3730a3;padding:1.5px 6px;border-radius:5px;font-family:Consolas,Menlo,monospace;font-size:12.8px}
pre{background:#0f172a;color:#e2e8f0;padding:14px 16px;border-radius:10px;overflow-x:auto;font-size:13px;line-height:1.6}
pre code{background:none;color:inherit;padding:0}
blockquote{margin:14px 0;padding:10px 16px;background:#fffbeb;border-left:5px solid #f59e0b;color:#78350f;border-radius:0 8px 8px 0;font-size:13.8px}
hr{border:none;border-top:1px solid #e2e8f0;margin:26px 0}
strong{color:#0f172a}
.totop{position:fixed;right:26px;bottom:26px;background:var(--brand);color:#fff;width:44px;height:44px;border-radius:50%;display:flex;align-items:center;justify-content:center;box-shadow:0 6px 18px rgba(0,0,0,.2);cursor:pointer;font-size:18px}
@media(max-width:960px){nav.toc{display:none}main{margin:0 10px 40px;padding:0 18px 40px}.cover{margin:0 -18px 24px;padding:38px 22px 30px}.cover h1{font-size:24px}}
@media print{nav.toc,.totop{display:none}body{background:#fff}main{box-shadow:none;margin:0;padding:0 10px}.cover{border-radius:0}table,blockquote,pre{page-break-inside:avoid}}
"""

DOC = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>__TITLE__ · BPSP v2.5.0</title>
<style>__CSS__</style></head>
<body><div class="layout">
<nav class="toc"><div class="brand">BPSP 实训平台<br/>操作手册 v2.5.0</div>
<div class="ver">__ROLE__</div>
<a href="index.html">📚 返回手册总目录</a>
__TOC__
</nav>
<main>
<section class="cover">
<div class="kicker">BANK PRACTICE SIMULATION PLATFORM · v2.5.0 · __DATE__</div>
<h1>__TITLE__</h1>
<div class="sub">__SUB__</div>
<div class="meta"><span>适用身份：__ROLE__</span><span>演示账号：__ACCOUNT__</span><span>版本：v2.5.0</span><span>日期：__DATE__</span></div>
</section>
__BODY__
</main></div>
<div class="totop" onclick="window.scrollTo({top:0,behavior:'smooth'})" title="返回顶部">↑</div>
</body></html>"""

INDEX = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>BPSP v2.5.0 六册操作手册 · 总目录</title>
<style>
body{margin:0;font-family:"Microsoft YaHei","PingFang SC",sans-serif;background:linear-gradient(135deg,#eef2ff,#f8fafc);color:#0f172a}
.wrap{max-width:1080px;margin:0 auto;padding:54px 24px 70px}
h1{font-size:32px;margin:0 0 6px}.lead{color:#475569;margin-bottom:8px}
.ver{display:inline-block;background:#1d4ed8;color:#fff;padding:4px 14px;border-radius:999px;font-size:13px;margin-bottom:26px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:18px}
.card{display:block;background:#fff;border-radius:14px;padding:20px 22px;box-shadow:0 6px 22px rgba(15,23,42,.08);transition:.15s;color:inherit}
.card:hover{transform:translateY(-3px);box-shadow:0 12px 30px rgba(29,78,216,.16)}
.card .role{font-size:12.5px;font-weight:700;letter-spacing:1px;color:#64748b}
.card .t{font-size:19px;font-weight:800;margin:7px 0 6px}
.card .s{font-size:13.5px;color:#475569;line-height:1.6;min-height:42px}
.card .acc{margin-top:12px;font-size:12.5px;color:#1d4ed8;background:#eff6ff;border-radius:8px;padding:6px 10px}
.note{margin-top:30px;background:#fffbeb;border:1px solid #fcd34d;color:#78350f;border-radius:12px;padding:14px 18px;font-size:13.5px;line-height:1.8}
</style></head><body><div class="wrap">
<h1>BPSP 商业银行综合业务仿真实训平台</h1>
<div class="lead">学生（普通柜员 / 综合柜员 / 会计 / 客户经理）· 教师 · 系统管理员 六册独立操作手册</div>
<span class="ver">v2.5.0 · 2026-12-30 · 离线 HTML</span>
<div class="grid">__CARDS__</div>
<div class="note">使用说明：点击卡片打开对应手册，左侧目录可快速跳转，支持浏览器打印 / 另存为 PDF（若随包提供 PDF，可打开 <code>pdf/</code> 目录）。
本手册对应 v2.5.0：新增“多机同步与教学强管控”——教师批量建号（初始密码 12345678）、激活码接入、营业开门 / 关门 / 日终强控、统一开考与到点强收、任务 / 学习 / 测验 / 情景 / 通知下发、汇聚成绩册 / 批阅 / CSV、设备 ACK 与吊销，支持学生机断网做题、联网自动汇总（详见各册末章与 <code>docs/DEPLOY-v2.5.md</code>）。<br/>
v2.4 内容保留：七项 P0 柜面业务教学三件套（任务 E31–E36、12 情景、第 17–26 章、48 题、第 6 个开课包）与考试增强（题库导入 / 整卷上传 / 线下录分 / 主观题批阅）。
系统内全部客户、账号、金额均为虚构教学数据。</div>
</div></body></html>"""

CARD = """<a class="card" href="__OUT__" style="border-top:6px solid __COLOR__">
<div class="role">__ROLE__</div><div class="t">__TITLE__</div><div class="s">__SUB__</div>
<div class="acc">账号：__ACCOUNT__</div></a>"""


def inline(t):
    t = html.escape(t)
    t = re.sub(r'`([^`]+)`', lambda m: '<code>' + m.group(1) + '</code>', t)
    t = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', t)
    return t


def render_md(md):
    lines = md.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    out = []
    toc = []
    i = 0
    sec = 0
    n = len(lines)
    while i < n:
        s = lines[i].strip()
        if s.startswith('```'):
            i += 1
            buf = []
            while i < n and not lines[i].strip().startswith('```'):
                buf.append(html.escape(lines[i])); i += 1
            i += 1
            out.append('<pre><code>' + '\n'.join(buf) + '</code></pre>')
            continue
        if s.startswith('|') and i + 1 < n and re.match(r'^\s*\|?[\s:\-\|]+\|?\s*$', lines[i + 1]) and '-' in lines[i + 1]:
            header = [c.strip() for c in s.strip('|').split('|')]
            i += 2
            rows = []
            while i < n and lines[i].strip().startswith('|'):
                rows.append([c.strip() for c in lines[i].strip().strip('|').split('|')])
                i += 1
            t = ['<table><thead><tr>'] + ['<th>' + inline(c) + '</th>' for c in header] + ['</tr></thead><tbody>']
            for r in rows:
                t.append('<tr>' + ''.join('<td>' + inline(c) + '</td>' for c in r) + '</tr>')
            t.append('</tbody></table>')
            out.append(''.join(t))
            continue
        m = re.match(r'^(#{2,4})\s+(.*)$', s)
        if m:
            level = len(m.group(1)); text = m.group(2).strip()
            if level == 2:
                sec += 1
                sid = 'sec%d' % sec
                toc.append((sid, text))
                out.append('<h2 id="' + sid + '">' + inline(text) + '</h2>')
            elif level == 3:
                out.append('<h3>' + inline(text) + '</h3>')
            else:
                out.append('<h4>' + inline(text) + '</h4>')
            i += 1
            continue
        if s == '---':
            out.append('<hr/>'); i += 1; continue
        if s.startswith('>'):
            buf = []
            while i < n and lines[i].strip().startswith('>'):
                buf.append(lines[i].strip().lstrip('>').strip()); i += 1
            out.append('<blockquote>' + inline(' '.join(buf)) + '</blockquote>')
            continue
        if re.match(r'^[-*]\s+', s) or re.match(r'^\d+\.\s+', s):
            ordered = bool(re.match(r'^\d+\.\s+', s))
            tag = 'ol' if ordered else 'ul'
            items = []
            while i < n:
                cur = lines[i].strip()
                mm = re.match(r'^[-*]\s+(.*)$', cur) or re.match(r'^\d+\.\s+(.*)$', cur)
                if not mm:
                    if cur == '':
                        j = i + 1
                        while j < n and lines[j].strip() == '':
                            j += 1
                        if j < n and (re.match(r'^[-*]\s+', lines[j].strip()) or re.match(r'^\d+\.\s+', lines[j].strip())):
                            i = j; continue
                    break
                items.append('<li>' + inline(mm.group(1)) + '</li>')
                i += 1
            out.append('<' + tag + '>' + ''.join(items) + '</' + tag + '>')
            continue
        if s == '':
            i += 1; continue
        buf = [s]
        i += 1
        while i < n:
            t = lines[i].strip()
            if t == '' or t.startswith('|') or t.startswith('#') or t.startswith('```') or t.startswith('>') \
               or t == '---' or re.match(r'^[-*]\s+', t) or re.match(r'^\d+\.\s+', t):
                break
            buf.append(t); i += 1
        out.append('<p>' + inline(' '.join(buf)) + '</p>')
    return '\n'.join(out), toc


def build_one(path):
    key = os.path.basename(path)[:2]
    meta = META[key]
    with open(path, 'r', encoding='utf-8') as f:
        md = f.read()
    body, toc = render_md(md)
    toc_html = ''.join('<a href="#' + sid + '">' + html.escape(txt) + '</a>' for sid, txt in toc)
    css = CSS.replace('__BRAND__', meta['color'])
    doc = (DOC.replace('__CSS__', css)
              .replace('__TITLE__', html.escape(meta['title']))
              .replace('__ROLE__', html.escape(meta['role']))
              .replace('__ACCOUNT__', html.escape(meta['account']))
              .replace('__SUB__', html.escape(meta['sub']))
              .replace('__DATE__', DATE)
              .replace('__TOC__', toc_html)
              .replace('__BODY__', body))
    out_path = os.path.join(HERE, meta['out'])
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(doc)
    return out_path, len(toc), len(doc)


def build_index():
    cards = []
    for key in sorted(META):
        m = META[key]
        c = (CARD.replace('__OUT__', m['out']).replace('__COLOR__', m['color'])
                 .replace('__ROLE__', html.escape(m['role']))
                 .replace('__TITLE__', html.escape(m['title']))
                 .replace('__SUB__', html.escape(m['sub']))
                 .replace('__ACCOUNT__', html.escape(m['account'])))
        cards.append(c)
    idx = INDEX.replace('__CARDS__', ''.join(cards))
    p = os.path.join(HERE, 'index.html')
    with open(p, 'w', encoding='utf-8') as f:
        f.write(idx)
    return p


def main():
    files = sorted(glob.glob(os.path.join(SRC, '*.md')))
    assert files, '未找到 src/*.md'
    for fp in files:
        out, nsec, size = build_one(fp)
        print('OK  %-34s 章节%2d  %6.1f KB' % (os.path.basename(out), nsec, size / 1024))
    idx = build_index()
    print('OK  %-34s  %6.1f KB' % ('index.html', os.path.getsize(idx) / 1024))
    print('MANUALS_BUILD_DONE')


if __name__ == '__main__':
    main()
