# -*- coding: utf-8 -*-
"""v1.2 教学管理：实训/测评模式、班级成绩分析、学生实验报告导出。"""
from . import db
from .core import BizError, audit, oplog, require

MODE_LABEL = {'PRACTICE': '实训模式', 'TEST': '测评模式'}


def get_mode(conn):
    r = conn.execute('SELECT * FROM teaching_settings WHERE id=1').fetchone()
    mode = r['mode'] if r else 'PRACTICE'
    return {'mode': mode, 'label': MODE_LABEL.get(mode, mode), 'note': r['note'] if r else '',
            'updated_at': r['updated_at'] if r else None}


def set_mode(conn, user, data):
    require(conn, user, 'teach.mode')
    mode = (data.get('mode') or '').upper()
    if mode not in MODE_LABEL:
        raise BizError('模式只能为 PRACTICE（实训）或 TEST（测评）')
    note = (data.get('note') or '').strip()
    conn.execute('UPDATE teaching_settings SET mode=?, note=?, updated_by=?, updated_at=? WHERE id=1',
                 (mode, note, user['id'], db.now()))
    audit(conn, user, 'TEACHING_MODE', mode, note)
    oplog(conn, user, 'TEACHING_MODE', 'setting', 1, 'OK', mode)
    return get_mode(conn)


def help_allowed(conn):
    """测评模式下关闭操作提示（HELP 接口）。"""
    return get_mode(conn)['mode'] != 'TEST'


def analysis(conn, user, task_id=None):
    require(conn, user, 'score.*')
    where, args = '', []
    if task_id:
        where = 'WHERE a.task_id=?'
        args.append(int(task_id))
    rows = conn.execute(
        'SELECT a.*, t.code, t.name AS task_name, u.real_name, u.username, u.role '
        'FROM task_assignments a JOIN tasks t ON t.id=a.task_id JOIN users u ON u.id=a.student_id '
        + where + ' ORDER BY t.code, a.id', args).fetchall()
    by_task = {}
    for t in conn.execute('SELECT code, name FROM tasks WHERE published=1 ORDER BY code'):
        by_task[t['code']] = {'code': t['code'], 'name': t['name'], 'assigned': 0, 'submitted': 0,
                              'scored': 0, 'sum_score': 0.0, 'max': None, 'min': None,
                              'passed': 0, 'scores': []}
    for r in rows:
        k = r['code']
        d = by_task.setdefault(k, {'code': k, 'name': r['task_name'], 'assigned': 0, 'submitted': 0,
                                   'scored': 0, 'sum_score': 0.0, 'max': None, 'min': None,
                                   'passed': 0, 'scores': []})
        d['assigned'] += 1
        if r['status'] in ('SUBMITTED', 'SCORED'):
            d['submitted'] += 1
        if r['score'] is not None:
            d['scored'] += 1
            s = float(r['score'])
            d['sum_score'] += s
            d['scores'].append(s)
            d['max'] = s if d['max'] is None else max(d['max'], s)
            d['min'] = s if d['min'] is None else min(d['min'], s)
            if s >= 60:
                d['passed'] += 1
    tasks = []
    for d in by_task.values():
        n = d['scored']
        tasks.append({'code': d['code'], 'name': d['name'], 'assigned': d['assigned'],
                      'submitted': d['submitted'], 'scored': n,
                      'avg': round(d['sum_score'] / n, 1) if n else None,
                      'max': d['max'], 'min': d['min'],
                      'pass_rate': round(d['passed'] * 100.0 / n, 1) if n else None,
                      'completion_rate': round(d['submitted'] * 100.0 / d['assigned'], 1) if d['assigned'] else 0})
    # 学生维度
    students = {}
    for r in rows:
        s = students.setdefault(r['student_id'], {'student_id': r['student_id'], 'name': r['real_name'],
                                                  'username': r['username'], 'role': r['role'],
                                                  'assigned': 0, 'scored': 0, 'sum': 0.0, 'errors': 0})
        s['assigned'] += 1
        if r['score'] is not None:
            s['scored'] += 1
            s['sum'] += float(r['score'])
    for sid, s in students.items():
        s['avg'] = round(s['sum'] / s['scored'], 1) if s['scored'] else None
        s['errors'] = conn.execute('SELECT COUNT(*) c FROM task_step_logs l JOIN task_assignments a '
                                   'ON a.id=l.assignment_id WHERE a.student_id=? AND l.ok=0',
                                   (sid,)).fetchone()['c']
    errs = conn.execute(
        'SELECT t.code, t.name, COUNT(*) c FROM task_step_logs l '
        'JOIN task_assignments a ON a.id=l.assignment_id JOIN tasks t ON t.id=a.task_id '
        'WHERE l.ok=0 GROUP BY t.code ORDER BY c DESC LIMIT 5').fetchall()
    return {'tasks': tasks,
            'students': sorted(students.values(), key=lambda x: (x['avg'] is None, -(x['avg'] or 0))),
            'error_top': [{'code': r['code'], 'name': r['name'], 'count': r['c']} for r in errs],
            'overall': {'assignments': len(rows),
                        'scored': sum(1 for r in rows if r['score'] is not None),
                        'avg': round(sum(float(r['score']) for r in rows if r['score'] is not None) /
                                     max(1, sum(1 for r in rows if r['score'] is not None)), 1)}}


def student_report(conn, student_id):
    u = conn.execute('SELECT * FROM users WHERE id=?', (student_id,)).fetchone()
    if not u:
        raise BizError('学生不存在', 'NO_STUDENT', 404)
    rows = conn.execute('SELECT a.*, t.code, t.name AS task_name, t.total_points FROM task_assignments a '
                        'JOIN tasks t ON t.id=a.task_id WHERE a.student_id=? ORDER BY t.code', (student_id,)).fetchall()
    errs = conn.execute('SELECT l.step_code, l.detail, l.created_at, t.code FROM task_step_logs l '
                        'JOIN task_assignments a ON a.id=l.assignment_id JOIN tasks t ON t.id=a.task_id '
                        'WHERE a.student_id=? AND l.ok=0 ORDER BY l.id DESC LIMIT 20', (student_id,)).fetchall()
    ops = conn.execute('SELECT COUNT(*) c FROM operation_logs WHERE user_id=?', (student_id,)).fetchone()['c']
    lines = ['# 商业银行综合业务实训报告', '',
             '- 学生：%s（%s）' % (u['real_name'], u['username']),
             '- 岗位：%s' % u['role'],
             '- 生成时间：%s' % db.now(),
             '- 累计业务操作：%d 次' % ops, '', '## 一、任务完成情况', '',
             '| 任务编号 | 任务名称 | 状态 | 自动分 | 调整 | 总分 | 评语 |',
             '|---|---|---|---|---|---|---|']
    scored = []
    for r in rows:
        lines.append('| %s | %s | %s | %s | %s | %s | %s |' % (
            r['code'], r['task_name'], r['status'], r['auto_score'], r['manual_adjust'],
            r['score'] if r['score'] is not None else '—', (r['teacher_comment'] or '').replace('|', '/')))
        if r['score'] is not None:
            scored.append(float(r['score']))
    avg = round(sum(scored) / len(scored), 1) if scored else 0
    lines += ['', '平均分：**%s**　完成任务：%d / %d' % (avg, len(scored), len(rows)), '',
              '## 二、操作差错记录', '']
    if errs:
        for e in errs:
            lines.append('- [%s] %s：%s（%s）' % (e['code'], e['step_code'], (e['detail'] or '')[:60], e['created_at']))
    else:
        lines.append('- 无差错记录，操作规范。')
    lines += ['', '## 三、教师评语', '']
    comments = [r['teacher_comment'] for r in rows if r['teacher_comment']]
    lines += ['- %s' % c for c in comments] if comments else ['- 待教师填写。']
    lines += ['', '---', '本报告由商业银行综合业务仿真实训平台自动生成，数据来源于平台真实操作记录。']
    return {'filename': '实训报告-%s-%s.md' % (u['real_name'], u['username']), 'content': '\n'.join(lines)}
