/* BPSP v1.9 P2 前端：学习中心（阅读记录/回写）+ 教师开课包·成绩册·薄弱点·阅读进度。
 * 依赖 app.js 全局：api toast $ S PAGES
 */
(function () {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (x) => String(x == null ? '' : x)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  const isTeacher = () => window.S && S.me && ['TEACHER', 'ADMIN'].includes(S.me.role);
  const fmt = (v, suffix) => (v === null || v === undefined || v === '')
    ? '<span class="v19-muted">—</span>' : esc(v) + (suffix || '');

  function injectCss() {
    if (document.getElementById('v19Css')) return;
    const st = document.createElement('style');
    st.id = 'v19Css';
    st.textContent = `
.v19-wrap{display:flex;flex-direction:column;gap:14px}
.v19-card{background:var(--card-bg,#fff);border:1px solid #e6eaf2;border-radius:12px;padding:14px 16px}
.v19-card h3{margin:0 0 10px;font-size:15px}
.v19-muted{color:#9aa3b4}
.v19-sub{font-size:12px;color:#6b7688;line-height:1.7}
.v19-progress{display:flex;align-items:center;gap:12px;background:#fff;border:1px solid #e6eaf2;border-radius:12px;padding:10px 16px}
.v19-progress .track{flex:1;height:10px;background:#eef2f9;border-radius:999px;overflow:hidden}
.v19-progress .fill{height:100%;background:linear-gradient(90deg,#3b73d9,#5b9bf5);border-radius:999px;transition:width .3s}
.v19-progress .num{font-weight:700;color:#1f4e9c;font-variant-numeric:tabular-nums;white-space:nowrap}
.lc-grid{display:grid;grid-template-columns:300px 1fr;gap:14px;align-items:start}
@media(max-width:1000px){.lc-grid{grid-template-columns:1fr}}
.lc-side{max-height:72vh;overflow:auto;padding:8px}
.lc-group{font-size:12px;color:#8a93a5;font-weight:700;margin:10px 6px 4px}
.lc-item{display:flex;align-items:center;gap:8px;padding:8px 10px;border-radius:9px;cursor:pointer;font-size:13px;color:#33405c}
.lc-item:hover{background:#f2f6ff}
.lc-item.active{background:#e7f0ff;color:#1f4e9c;font-weight:600}
.lc-item .tick{width:18px;text-align:center;color:#1c8a4b;font-weight:700}
.lc-item .tt{flex:1;line-height:1.4}
.lc-main{min-height:60vh}
.lc-body{font-size:14px;line-height:1.85;color:#2c3650}
.lc-body h2{font-size:19px;margin:4px 0 12px;color:#1f4e9c}
.lc-body h3{font-size:15px;margin:16px 0 8px}
.lc-body table{border-collapse:collapse;width:100%;margin:10px 0;font-size:13px}
.lc-body th,.lc-body td{border:1px solid #e3e8f2;padding:7px 9px;text-align:left;vertical-align:top}
.lc-body th{background:#f6f8fc}
.lc-body .hb-warn{background:#fff7e8;border-left:3px solid #e0a23c;padding:9px 12px;border-radius:0 8px 8px 0;margin:10px 0;font-size:13px}
.lc-body .hb-note{background:#eef4ff;border-left:3px solid #3b73d9;padding:9px 12px;border-radius:0 8px 8px 0;margin:10px 0;font-size:13px}
.lc-body ol.hb-flow li,.lc-body ul li{margin:5px 0}
.lc-foot{margin-top:18px;padding-top:14px;border-top:1px solid #eef1f6;display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.v19-tabs{display:flex;gap:8px;flex-wrap:wrap}
.v19-tab{padding:8px 16px;border:1px solid #d7deec;border-radius:999px;background:#fff;cursor:pointer;font-size:13px;color:#46536c}
.v19-tab.active{background:#1f4e9c;border-color:#1f4e9c;color:#fff;font-weight:600}
.v19-bar-row{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
.v19-bar-row select,.v19-bar-row input{padding:7px 9px;border:1px solid #cfd6e4;border-radius:8px;background:#fff}
.pk-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:12px}
.pk-card{border:1px solid #e6eaf2;border-radius:12px;padding:14px;display:flex;flex-direction:column;gap:8px;background:#fff}
.pk-card h4{margin:0;font-size:15px;color:#1f4e9c;display:flex;justify-content:space-between;gap:8px;align-items:center}
.pk-hours{font-size:12px;background:#eaf1fe;color:#2b63c4;border-radius:999px;padding:2px 10px;white-space:nowrap}
.pk-desc{font-size:12.5px;color:#55607a;line-height:1.7}
.pk-meta{font-size:12px;color:#6b7688}
.pk-chips{display:flex;flex-wrap:wrap;gap:5px}
.pk-chip{font-size:11px;background:#f1f4fa;border:1px solid #e6eaf2;border-radius:6px;padding:1px 7px;color:#46536c}
.pk-chip.sc{background:#f3ecfe;border-color:#e3d6fb;color:#6d3bc4}
.pk-card .btn{margin-top:auto}
.gb-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px;margin-bottom:12px}
.gb-kpi{background:#f7f9fd;border:1px solid #e9eef8;border-radius:10px;padding:10px 12px}
.gb-kpi .v{font-size:20px;font-weight:700;color:#1f4e9c}
.gb-kpi .l{font-size:12px;color:#6b7688;margin-top:2px}
.v19-table{width:100%;border-collapse:collapse;font-size:12.5px}
.v19-table th,.v19-table td{padding:7px 9px;border-bottom:1px solid #eef1f6;text-align:center;white-space:nowrap}
.v19-table th{background:#f6f8fc;color:#46536c;position:sticky;top:0}
.v19-table td.l,.v19-table th.l{text-align:left}
.v19-tablewrap{max-height:60vh;overflow:auto;border:1px solid #eef1f6;border-radius:10px}
.gd{font-weight:700;padding:2px 9px;border-radius:999px;font-size:12px}
.gd-优秀{background:#e3f6ea;color:#1c8a4b}.gd-良好{background:#e7f0ff;color:#2b63c4}
.gd-中等{background:#eef2f9;color:#5a657a}.gd-及格{background:#fff4e0;color:#c07d12}.gd-不及格{background:#fdeaea;color:#cf3b3b}
.wk-track{height:8px;background:#eef2f9;border-radius:999px;overflow:hidden;min-width:90px}
.wk-fill{height:100%;background:linear-gradient(90deg,#e08a3c,#e0563c)}
.wk-fill.good{background:linear-gradient(90deg,#36a86b,#57c98a)}
.wk-cell{display:flex;align-items:center;gap:8px;justify-content:flex-end}
.v19-weights{display:flex;gap:14px;flex-wrap:wrap;align-items:flex-end}
.v19-weights label{font-size:12px;color:#6b7688;display:flex;flex-direction:column;gap:4px}
.v19-weights input{width:84px}
`;
    document.head.appendChild(st);
  }

  async function loadClasses() {
    try {
      const d = await api('/v19/classes');
      return d.items || [];
    } catch (e) { return []; }
  }
  function classOptions(classes, selected) {
    return '<option value="">全部教学学生（不限班级）</option>' +
      classes.map((c) => `<option value="${c.id}" ${String(c.id) === String(selected || '') ? 'selected' : ''}>${esc(c.name || c.code)}（${c.n}人）</option>`).join('');
  }

  /* ============================================================ 学习中心 */
  const LC = { items: [], current: null, classId: '' };

  async function lcLoadChapters(view) {
    const side = $('#lcSide', view), count = $('#lcCount', view), fill = $('#lcFill', view);
    try {
      const d = await api('/v19/learn/chapters');
      LC.items = d.items || [];
      if (count) count.textContent = `已读 ${d.read_count} / ${d.total} 章`;
      if (fill) fill.style.width = (d.total ? Math.round(d.read_count * 100 / d.total) : 0) + '%';
      const groups = {};
      LC.items.forEach((it) => { (groups[it.group || '其他'] = groups[it.group || '其他'] || []).push(it); });
      side.innerHTML = Object.keys(groups).map((g) => `
        <div class="lc-group">${esc(g)}</div>
        ${groups[g].map((it) => `
          <div class="lc-item" data-id="${esc(it.id)}">
            <span class="tick">${it.read ? '✓' : '○'}</span>
            <span class="tt">${esc(it.title)}</span>
          </div>`).join('')}`).join('');
      $$('.lc-item', side).forEach((el) => { el.onclick = () => lcOpen(view, el.dataset.id); });
      if (!LC.current && LC.items.length) lcOpen(view, LC.items[0].id);
      else if (LC.current) lcOpen(view, LC.current, true);
    } catch (e) {
      side.innerHTML = `<div class="v19-muted">目录加载失败：${esc(e.message)}</div>`;
    }
  }

  async function lcOpen(view, id, keep) {
    LC.current = id;
    const teacherView = !!(typeof S !== 'undefined' && S.me && (S.me.role === 'TEACHER' || S.me.role === 'ADMIN'));
    $$('.lc-item', view).forEach((el) => el.classList.toggle('active', el.dataset.id === id));
    const main = $('#lcMain', view);
    if (!keep) main.innerHTML = '<div class="v19-card v19-muted">章节加载中…</div>';
    try {
      const h = await api('/v19/learn/chapter/' + encodeURIComponent(id));
      main.innerHTML = `
        <div class="v19-card">
          <div class="lc-body">${h.html || '<p class="v19-muted">本章暂无正文。</p>'}</div>
          <div class="lc-foot">
            ${teacherView
              ? '<span class="tag info">教师预览模式</span><span class="v19-sub">这是学生学习内容预览；全班阅读进度请见「开课包与成绩册 → 阅读进度」。</span>'
              : `<button class="btn primary" id="lcReadBtn">${h.read ? '✓ 已标记学习（再次确认）' : '标记本章已学'}</button>
            <span class="v19-sub">${h.read ? '已于 ' + esc(h.read_at || '') + ' 记录；阅读状态会自动回写对应实训任务步骤。' : '读完后点击按钮，系统记录学习进度；服务/账户两章将自动完成 E29 对应步骤。'}</span>`}
          </div>
        </div>`;
      const readBtn = $('#lcReadBtn', main);
      if (readBtn) readBtn.onclick = async () => {
        const btn = readBtn;
        btn.disabled = true;
        try {
          const r = await api('/v19/learn/read', { method: 'POST', body: { chapter_id: id } });
          toast('已记录学习进度（' + r.read_count + '/' + r.total + '）' + (r.linked_assignment ? '，实训任务步骤已自动完成' : ''));
          await lcLoadChapters(view);
        } catch (e) { toast(e.message, 'err'); btn.disabled = false; }
      };
    } catch (e) {
      main.innerHTML = `<div class="v19-card v19-muted">章节加载失败：${esc(e.message)}</div>`;
    }
  }

  if (typeof PAGES !== 'undefined') {
    PAGES.learn = async (view) => {
      injectCss();
      LC.current = null;
      view.innerHTML = `
      <div class="v19-wrap">
        <div class="page-head"><h1>📚 学习中心</h1>
          <div class="sub">七篇 16 章教学手册 · 阅读自动留痕 · 服务礼仪与单位账户专题自动回写 E29 任务（全员普惠，无付费门槛）</div></div>
        <div class="v19-progress"><span class="num" id="lcCount">加载中…</span>
          <div class="track"><div class="fill" id="lcFill" style="width:0%"></div></div></div>
        <div class="lc-grid">
          <aside class="v19-card lc-side" id="lcSide">目录加载中…</aside>
          <section class="lc-main" id="lcMain"><div class="v19-card v19-muted">请选择左侧章节开始学习。</div></section>
        </div>
      </div>`;
      lcLoadChapters(view);
    };

    /* ============================================================ 教师：开课包与成绩册 */
    const GB = { tab: 'packs', classes: [], classId: '', loaded: {} };

    PAGES.gradebook = async (view) => {
      injectCss();
      if (!isTeacher()) {
        view.innerHTML = '<div class="v19-wrap"><div class="v19-card"><h3>📊 开课包与成绩册</h3>' +
          '<p class="v19-muted">该页面向教师/管理员开放。学生请使用「学习中心」与「实训任务」。</p></div></div>';
        return;
      }
      GB.classes = await loadClasses();
      view.innerHTML = `
      <div class="v19-wrap">
        <div class="page-head"><h1>📊 一键开课包 · 成绩册 · 薄弱点</h1>
          <div class="sub">五个全员普惠开课包；成绩构成权重可配、成绩册可导出 CSV；自动汇总高频错题、低完成率步骤与情景通过率。</div></div>
        <div class="v19-tabs" id="gbTabs">
          <button class="v19-tab" data-tab="packs">🎒 一键开课包</button>
          <button class="v19-tab" data-tab="book">📈 成绩册</button>
          <button class="v19-tab" data-tab="weak">🔍 班级薄弱点</button>
          <button class="v19-tab" data-tab="read">📖 阅读进度</button>
        </div>
        <div id="gbBody"><div class="v19-card v19-muted">加载中…</div></div>
      </div>`;
      $$('#gbTabs .v19-tab', view).forEach((b) => {
        b.onclick = () => { GB.tab = b.dataset.tab; GB.loaded = {}; renderTab(view); };
      });
      renderTab(view);
    };

    function renderTab(view) {
      $$('#gbTabs .v19-tab', view).forEach((b) => b.classList.toggle('active', b.dataset.tab === GB.tab));
      const body = $('#gbBody', view);
      if (GB.tab === 'packs') renderPacks(view, body);
      else if (GB.tab === 'book') renderBook(view, body);
      else if (GB.tab === 'weak') renderWeak(view, body);
      else renderRead(view, body);
    }

    /* ---------- 开课包 ---------- */
    async function renderPacks(view, body) {
      body.innerHTML = '<div class="v19-card v19-muted">开课包加载中…</div>';
      let d;
      try { d = await api('/v19/packs'); } catch (e) { body.innerHTML = `<div class="v19-card">${esc(e.message)}</div>`; return; }
      const packs = d.items || [];
      body.innerHTML = `
        <div class="v19-card" style="margin-bottom:12px">
          <div class="v19-bar-row" style="margin:0;flex-wrap:wrap;gap:8px;align-items:center">
            <b>开课范围：</b>
            <select id="pkClass">${classOptions(GB.classes, GB.classId)}</select>
            <label class="small" id="pkAssignWrap" style="display:inline-flex;align-items:center;gap:4px"><input type="checkbox" id="pkAssign" checked style="width:auto"> 同时把任务直接布置给该班学生（生成待办，推荐）</label>
            <span class="v19-sub">任务会先在「实训任务」中心上架；选择具体班级并勾选后，会为该班学生批量生成待办作业，<b>幂等且不覆盖任何已有进度</b>；选“全部教学学生”时仅上架，由学生自行开始。</span>
          </div>
        </div>
        <div class="pk-grid">
          ${packs.map((p) => `
          <div class="pk-card">
            <h4>${esc(p.name)} <span class="pk-hours">${p.hours} 课时</span></h4>
            <div class="pk-meta">👥 ${esc(p.audience || '')}</div>
            <div class="pk-desc">${esc(p.desc || '')}</div>
            <div class="pk-meta"><b>实训任务（${(p.tasks || []).length}）：</b>
              <div class="pk-chips" style="margin-top:4px">${(p.tasks || []).map((t) => `<span class="pk-chip">${esc(t)}</span>`).join('')}</div></div>
            <div class="pk-meta"><b>分支情景（${(p.scenarios || []).length}）：</b>
              <div class="pk-chips" style="margin-top:4px">${(p.scenarios || []).map((s) => `<span class="pk-chip sc">${esc(s)}</span>`).join('') || '<span class="v19-muted">无</span>'}</div></div>
            <div class="pk-meta"><b>配套章节：</b>${(p.chapters || []).map(esc).join('；')}</div>
            <div class="pk-meta"><b>能力目标：</b>${(p.outcomes || []).map(esc).join('；')}</div>
            <div class="v19-sub">${p.apply_stat ? `已开课 ${p.apply_stat.times} 次，最近 ${esc(p.apply_stat.last_at || '')}` : '尚未开过课'}</div>
            <button class="btn primary" data-pack="${esc(p.id)}">🚀 一键开课</button>
          </div>`).join('')}
        </div>`;
      const syncAssignWrap = () => {
        const sel = $('#pkClass', body), cb = $('#pkAssign', body), w = $('#pkAssignWrap', body);
        if (!sel || !cb) return;
        const hasCls = !!sel.value;
        cb.disabled = !hasCls;
        if (w) w.style.opacity = hasCls ? '1' : '.55';
        if (hasCls) cb.checked = true;
      };
      $('#pkClass', body).onchange = (e) => { GB.classId = e.target.value; syncAssignWrap(); };
      syncAssignWrap();
      $$('button[data-pack]', body).forEach((btn) => {
        btn.onclick = async () => {
          btn.disabled = true;
          try {
            const cb = $('#pkAssign', body);
            const r = await api('/v19/packs/apply', { method: 'POST', body: {
              pack_id: btn.dataset.pack, class_id: GB.classId || null, assign: cb ? cb.checked : true } });
            toast(r.message + (r.missing && r.missing.length ? '（缺失码：' + r.missing.join(',') + '）' : ''));
            renderPacks(view, body);
          } catch (e) { toast(e.message, 'err'); btn.disabled = false; }
        };
      });
    }

    /* ---------- 成绩册 ---------- */
    async function renderBook(view, body) {
      body.innerHTML = '<div class="v19-card v19-muted">成绩册加载中…</div>';
      let w;
      try { w = (await api('/v19/gradebook/weights')).weights; } catch (e) { body.innerHTML = `<div class="v19-card">${esc(e.message)}</div>`; return; }
      const wPct = (k) => Math.round((w[k] || 0) * 100);
      body.innerHTML = `
        <div class="v19-card" style="margin-bottom:12px">
          <div class="v19-weights">
            <label>操作任务权重 %<input id="wTask" type="number" min="0" max="100" value="${wPct('task')}"></label>
            <label>在线测验权重 %<input id="wQuiz" type="number" min="0" max="100" value="${wPct('quiz')}"></label>
            <label>情景与报告权重 %<input id="wSc" type="number" min="0" max="100" value="${wPct('scenario')}"></label>
            <label>考勤课堂权重 %<input id="wAtt" type="number" min="0" max="100" value="${wPct('attendance')}"></label>
            <button class="btn primary" id="wSave">保存权重</button>
            <span class="v19-sub">总评按学生<b>实际有数据</b>的组成部分做权重归一；无任何数据时总评留空，避免误记 0 分。</span>
          </div>
        </div>
        <div class="v19-card">
          <div class="v19-bar-row">
            <b>班级：</b><select id="gbClass">${classOptions(GB.classes, GB.classId)}</select>
            <a class="btn" id="gbExport" href="/api/v19/gradebook/export.csv" download>⬇ 导出成绩册 CSV</a>
            <span class="v19-sub" id="gbHint"></span>
          </div>
          <div id="gbData"><div class="v19-muted">加载中…</div></div>
        </div>`;
      const syncExport = () => {
        const a = $('#gbExport', body);
        a.href = '/api/v19/gradebook/export.csv' + (GB.classId ? '?class_id=' + encodeURIComponent(GB.classId) : '');
      };
      $('#gbClass', body).onchange = (e) => { GB.classId = e.target.value; syncExport(); loadBookData(body); };
      $('#wSave', body).onclick = async () => {
        const payload = {
          task: Number($('#wTask', body).value) / 100, quiz: Number($('#wQuiz', body).value) / 100,
          scenario: Number($('#wSc', body).value) / 100, attendance: Number($('#wAtt', body).value) / 100,
        };
        try { await api('/v19/gradebook/weights', { method: 'POST', body: payload }); toast('成绩权重已保存'); loadBookData(body); }
        catch (e) { toast(e.message, 'err'); }
      };
      syncExport();
      loadBookData(body);
    }

    async function loadBookData(body) {
      const host = $('#gbData', body);
      host.innerHTML = '<div class="v19-muted">加载中…</div>';
      try {
        const qs = GB.classId ? '?class_id=' + encodeURIComponent(GB.classId) : '';
        const d = await api('/v19/gradebook' + qs);
        const sm = d.summary || {};
        const ca = sm.component_avg || {};
        $('#gbHint', body).textContent = `共 ${sm.student_count || 0} 人，已产生总评 ${sm.graded_count || 0} 人`;
        const kpi = (v, l) => `<div class="gb-kpi"><div class="v">${v}</div><div class="l">${l}</div></div>`;
        host.innerHTML = `
          <div class="gb-kpis">
            ${kpi(sm.student_count || 0, '覆盖学生')}
            ${kpi(fmt(sm.avg_total), '平均总评')}
            ${kpi(fmt(sm.pass_rate, '%'), '及格率（≥60）')}
            ${kpi(fmt(ca.task), '任务均分')}
            ${kpi(fmt(ca.quiz), '测验均分')}
            ${kpi(fmt(ca.scenario), '情景报告均分')}
            ${kpi(fmt(ca.attendance), '考勤均分')}
          </div>
          <div class="v19-tablewrap"><table class="v19-table">
            <thead><tr><th class="l">学号</th><th class="l">姓名</th><th class="l">班级</th>
              <th>操作任务</th><th>在线测验</th><th>情景与报告</th><th>考勤</th><th>总评</th><th>等级</th></tr></thead>
            <tbody>${(d.students || []).map((s) => {
              const c = s.components || {};
              return `<tr>
                <td class="l">${esc(s.username)}</td><td class="l">${esc(s.real_name || '')}</td><td class="l">${esc(s.class_names || '')}</td>
                <td>${fmt(c.task)}</td><td>${fmt(c.quiz)}</td><td>${fmt(c.scenario)}</td><td>${fmt(c.attendance)}</td>
                <td><b>${fmt(s.total)}</b></td>
                <td>${s.grade && s.grade !== '—' ? `<span class="gd gd-${s.grade}">${s.grade}</span>` : '<span class="v19-muted">—</span>'}</td>
              </tr>`;
            }).join('') || '<tr><td colspan="9" class="v19-muted">暂无学生数据（学生开始任务/测验/情景后自动汇总）</td></tr>'}</tbody>
          </table></div>`;
      } catch (e) { host.innerHTML = `<div class="v19-muted">成绩册加载失败：${esc(e.message)}</div>`; }
    }

    /* ---------- 薄弱点 ---------- */
    async function renderWeak(view, body) {
      body.innerHTML = '<div class="v19-card v19-muted">薄弱点分析加载中…</div>';
      let d;
      try { d = await api('/v19/weakness'); } catch (e) { body.innerHTML = `<div class="v19-card">${esc(e.message)}</div>`; return; }
      const quiz = d.quiz_wrong || [], steps = d.steps_low || [], scs = d.scenarios || [];
      const rateBar = (rate, good) => `<div class="wk-cell"><div class="wk-track"><div class="wk-fill ${good ? 'good' : ''}" style="width:${Math.max(2, rate || 0)}%"></div></div><span>${rate == null ? '—' : rate + '%'}</span></div>`;
      body.innerHTML = `
        <div class="v19-card" style="margin-bottom:12px"><h3>📝 高频错题（按错误率，全部班级累计）</h3>
          <div class="v19-tablewrap"><table class="v19-table">
            <thead><tr><th class="l">题目</th><th>题型</th><th class="l">标签</th><th>作答</th><th>错误</th><th>错误率</th></tr></thead>
            <tbody>${quiz.map((q) => `<tr>
              <td class="l" style="white-space:normal;min-width:280px">${esc(q.stem)}</td>
              <td>${esc(q.type)}</td><td class="l">${esc(q.tags || '')}</td>
              <td>${q.attempts}</td><td>${q.wrong}</td><td>${rateBar(q.wrong_rate, q.wrong_rate < 30)}</td>
            </tr>`).join('') || '<tr><td colspan="6" class="v19-muted">暂无已提交的测验错题数据</td></tr>'}</tbody>
          </table></div></div>
        <div class="v19-card" style="margin-bottom:12px"><h3>✅ 任务步骤完成率（最低优先，需学生已开始对应任务）</h3>
          <div class="v19-tablewrap"><table class="v19-table">
            <thead><tr><th class="l">任务</th><th class="l">步骤</th><th>完成/应做</th><th>完成率</th></tr></thead>
            <tbody>${steps.map((s) => `<tr>
              <td class="l">${esc(s.task_code)} ${esc(s.task_name || '')}</td>
              <td class="l" style="white-space:normal">${esc(s.title || s.step_code)}</td>
              <td>${s.done}/${s.assigned}</td><td>${rateBar(s.rate, s.rate >= 80)}</td>
            </tr>`).join('') || '<tr><td colspan="4" class="v19-muted">暂无任务步骤数据</td></tr>'}</tbody>
          </table></div></div>
        <div class="v19-card"><h3>🎭 分支情景通过情况</h3>
          <div class="v19-tablewrap"><table class="v19-table">
            <thead><tr><th class="l">情景</th><th>开始次数</th><th>完成</th><th>通过</th><th>平均分</th><th>通过率</th></tr></thead>
            <tbody>${scs.map((s) => `<tr>
              <td class="l">${esc(s.scenario_code)}</td><td>${s.runs}</td><td>${s.done}</td><td>${s.passed}</td>
              <td>${fmt(s.avg_score)}</td><td>${rateBar(s.pass_rate, s.pass_rate >= 60)}</td>
            </tr>`).join('') || '<tr><td colspan="6" class="v19-muted">暂无情景实训数据</td></tr>'}</tbody>
          </table></div></div>`;
    }

    /* ---------- 阅读进度 ---------- */
    async function renderRead(view, body) {
      body.innerHTML = '<div class="v19-card v19-muted">阅读进度加载中…</div>';
      try {
        const qs = GB.classId ? '?class_id=' + encodeURIComponent(GB.classId) : '';
        const d = await api('/v19/learn/progress' + qs);
        const rows = d.students || [];
        body.innerHTML = `
          <div class="v19-card">
            <div class="v19-bar-row"><b>班级：</b><select id="rdClass">${classOptions(GB.classes, GB.classId)}</select>
              <span class="v19-sub">学习中心共 ${d.total || 14} 章；服务章与账户章阅读后自动完成 E29 两个步骤。</span></div>
            <div class="v19-tablewrap"><table class="v19-table">
              <thead><tr><th class="l">学号</th><th class="l">姓名</th><th class="l">班级</th><th>已读章数</th><th>服务礼仪章</th><th>单位账户章</th><th>最近阅读</th></tr></thead>
              <tbody>${rows.map((r) => `<tr>
                <td class="l">${esc(r.username)}</td><td class="l">${esc(r.real_name || '')}</td><td class="l">${esc(r.class_names || '')}</td>
                <td><b>${r.read_count}</b> / ${d.total || 14}</td>
                <td>${r.svc ? '✅' : '○'}</td><td>${r.acct ? '✅' : '○'}</td><td>${fmt(r.last_read)}</td>
              </tr>`).join('') || '<tr><td colspan="7" class="v19-muted">暂无学生阅读记录</td></tr>'}</tbody>
            </table></div>
          </div>`;
        $('#rdClass', body).onchange = (e) => { GB.classId = e.target.value; renderRead(view, body); };
      } catch (e) { body.innerHTML = `<div class="v19-card">${esc(e.message)}</div>`; }
    }
  }
})();
