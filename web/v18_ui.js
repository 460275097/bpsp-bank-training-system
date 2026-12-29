/* BPSP v1.8 P1 前端：行业全景分析（120 家分层样本）+ 导航注入。
 * 依赖 app.js 全局：api go toast $ $$ S PAGES NAV ROUTE_TITLES buildNav
 */
(function () {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (x) => String(x == null ? '' : x)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  const isTeacher = () => window.S && S.me && ['TEACHER', 'ADMIN'].includes(S.me.role);

  /* ------------------------------------------------------------ 样式 */
  function injectCss() {
    if (document.getElementById('panoCss')) return;
    const st = document.createElement('style');
    st.id = 'panoCss';
    st.textContent = `
.pano-wrap{display:flex;flex-direction:column;gap:14px}
.pano-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.pano-kpi{background:var(--card-bg,#fff);border:1px solid #e6eaf2;border-radius:12px;padding:12px 14px}
.pano-kpi .v{font-size:22px;font-weight:700;color:#1f4e9c}
.pano-kpi .l{font-size:12px;color:#6b7688;margin-top:2px}
.pano-card{background:var(--card-bg,#fff);border:1px solid #e6eaf2;border-radius:12px;padding:14px 16px}
.pano-card h3{margin:0 0 10px;font-size:15px}
.pano-filters{display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end}
.pano-filters label{font-size:12px;color:#6b7688;display:flex;flex-direction:column;gap:4px}
.pano-filters select{min-width:150px;padding:7px 9px;border:1px solid #cfd6e4;border-radius:8px;background:#fff}
.pano-grid2{display:grid;grid-template-columns:1.1fr .9fr;gap:14px}
@media(max-width:1100px){.pano-grid2{grid-template-columns:1fr}}
.pano-bar-row{display:grid;grid-template-columns:118px 1fr 64px;align-items:center;gap:8px;margin:7px 0;font-size:12px}
.pano-bar-row .nm{color:#33405c;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pano-bar-track{position:relative;height:18px;background:#f1f4fa;border-radius:6px;overflow:hidden}
.pano-bar-zero{position:absolute;left:50%;top:0;bottom:0;width:1px;background:#c6cedd}
.pano-bar{position:absolute;top:2px;bottom:2px;border-radius:5px;background:linear-gradient(90deg,#3b73d9,#5b9bf5)}
.pano-bar.neg{background:linear-gradient(90deg,#e08a3c,#f0b066)}
.pano-bar-val{text-align:right;font-variant-numeric:tabular-nums;color:#1f4e9c;font-weight:600}
.pano-table{width:100%;border-collapse:collapse;font-size:12px}
.pano-table th,.pano-table td{padding:7px 8px;border-bottom:1px solid #eef1f6;white-space:nowrap;text-align:right}
.pano-table th:first-child,.pano-table td:first-child,.pano-table th:nth-child(2),.pano-table td:nth-child(2),
.pano-table th:nth-child(3),.pano-table td:nth-child(3){text-align:left}
.pano-table thead th{position:sticky;top:0;background:#f6f8fc;color:#46536c;z-index:1}
.pano-table tr:hover td{background:#f7faff}
.pano-table .hl{color:#1f4e9c;font-weight:700}
.pano-tablewrap{max-height:460px;overflow:auto;border:1px solid #eef1f6;border-radius:10px}
.pano-dict{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:8px}
.pano-dict .di{border:1px solid #eef1f6;border-radius:9px;padding:8px 10px;font-size:12px}
.pano-dict .di b{color:#1f4e9c}
.pano-dict .di .u{color:#e08a3c;margin-left:6px}
.pano-dict .di .r{color:#8a93a5;margin-top:3px}
.pano-note{font-size:12px;color:#6b7688;line-height:1.7;background:#f6f8fc;border-left:3px solid #3b73d9;padding:8px 12px;border-radius:0 8px 8px 0}
.pano-report textarea{width:100%;min-height:96px;border:1px solid #cfd6e4;border-radius:9px;padding:10px;font:inherit;resize:vertical}
.pano-steps{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px}
.pano-step{font-size:12px;padding:5px 10px;border-radius:999px;background:#eef2f9;color:#5a657a}
.pano-step.done{background:#e3f6ea;color:#1c8a4b;font-weight:600}
.pano-svg{width:100%;height:auto}
.pano-more{margin-top:10px;text-align:center}
.pano-badge{font-size:11px;background:#eaf1fe;color:#2b63c4;border-radius:6px;padding:1px 6px;margin-left:6px}
`;
    document.head.appendChild(st);
  }

  /* ------------------------------------------------------------ 导航 */
  function injectNav() {
    if (typeof NAV === 'undefined') return;
    const add = (scope, group, item) => {
      const conf = NAV[scope] || [];
      const g = conf.find((x) => x.group === group);
      if (g && !g.items.some((i) => i[0] === item[0])) g.items.push(item);
    };
    add('student', '教学与分析', ['panorama', '行业全景分析', '🏦']);
    add('teacher', '教学管理', ['panorama', '行业全景分析', '🏦']);
    if (typeof ROUTE_TITLES !== 'undefined') ROUTE_TITLES.panorama = '行业全景分析（120家银行控制变量）';
  }

  /* ------------------------------------------------------------ 状态 */
  const P = { meta: null, data: null, rows: [], total: 0, offset: 0, report: null,
    f: { bnature: '', year: '', metric: 'npl_pct', order: 'desc' }, busy: false };
  let reqSeq = 0; // 筛选请求序号：只接受最后一次筛选的响应，防止并发乱序覆盖

  /* ------------------------------------------------------------ 页面 */
  if (typeof PAGES !== 'undefined') {
    PAGES.panorama = async (view) => {
      injectCss();
      injectNav();
      view.innerHTML = `
      <div class="pano-wrap">
        <div class="page-head" style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap">
          <div><h1>🏦 行业全景分析</h1>
          <div class="sub">120 家分层代表银行 · 2009—2024 · 资本 / 资产质量 / 流动性 / 盈利 / 集中度控制变量（教学模拟样本，非全量 502 家）</div></div>
          <a class="btn" id="panoExport" href="/api/v18/panorama/export.csv" download>⬇ 导出当前样本 CSV</a>
        </div>
        <div class="pano-note" id="panoNote">样本说明加载中…</div>

        <div class="pano-card pano-report" id="panoReportCard">
          <h3>📝 E26 分析任务：查阅数据并提交分析报告</h3>
          <div class="pano-steps" id="panoSteps"></div>
          <div id="panoReportBody"><div class="loading">报告状态加载中…</div></div>
        </div>

        <div class="pano-kpis" id="panoKpis"></div>

        <div class="pano-card">
          <div class="pano-filters">
            <label>银行类型<select id="fType"><option value="">全部类型</option></select></label>
            <label>年份<select id="fYear"><option value="">全部年份</option></select></label>
            <label>分析指标<select id="fMetric"></select></label>
            <label>明细表排序<select id="fOrder"><option value="desc">从高到低</option><option value="asc">从低到高</option></select></label>
            <button class="btn primary" id="fApply">应用筛选</button>
            <button class="btn" id="fReset">重置</button>
            <span style="flex:1"></span>
            <button class="btn" id="panoViewBtn">✅ 标记“已查阅”步骤</button>
          </div>
        </div>

        <div class="pano-grid2">
          <div class="pano-card"><h3 id="barTitle">各类型平均水平</h3><div id="panoBars"><div class="loading">加载中…</div></div></div>
          <div class="pano-card"><h3 id="trendTitle">年度趋势</h3><div id="panoTrend"><div class="loading">加载中…</div></div></div>
        </div>

        <div class="pano-card">
          <h3>📚 指标词典与监管参考</h3>
          <div class="pano-dict" id="panoDict"></div>
        </div>

        <div class="pano-card">
          <h3>📋 样本明细（按当前指标排序，最多显示 500 行）</h3>
          <div class="pano-tablewrap"><table class="pano-table" id="panoTable"></table></div>
          <div class="pano-more"><button class="btn" id="panoMore">加载更多</button></div>
        </div>
      </div>`;

      await loadMeta(view);
      bindEvents(view);
      const initSeq = ++reqSeq;
      await Promise.all([loadData(view, initSeq), loadRows(view, true, initSeq), loadReport(view)]);
      maybeAutoFromTask(view);
    };
  }

  async function loadMeta(view) {
    P.meta = await api('/v18/panorama/meta');
    $('#panoNote', view).textContent = P.meta.note;
    const ov = P.meta.overview;
    $('#panoKpis', view).innerHTML = [
      [ov.banks, '样本银行（家）'], [ov.rows, '面板数据行'],
      [ov.year_min + '–' + ov.year_max, '年份范围'], [ov.listed_banks, '含上市银行（家）']
    ].map(([v, l]) => `<div class="pano-kpi"><div class="v">${v}</div><div class="l">${l}</div></div>`).join('');
    $('#fType', view).insertAdjacentHTML('beforeend',
      P.meta.layers.map((l) => `<option value="${esc(l.code)}">${esc(l.name)}（${l.banks}家）</option>`).join(''));
    $('#fYear', view).insertAdjacentHTML('beforeend',
      P.meta.years.map((y) => `<option value="${y}">${y}</option>`).join(''));
    $('#fMetric', view).innerHTML = P.meta.metrics.map((m) =>
      `<option value="${m[0]}">${esc(m[1])}${m[2] ? '（' + esc(m[2]) + '）' : ''}</option>`).join('');
    $('#fMetric', view).value = P.f.metric;
    $('#panoDict', view).innerHTML = P.meta.metrics.map((m) =>
      `<div class="di"><b>${esc(m[1])}</b><span class="u">${esc(m[2] || '')}</span>
        <div>${esc(m[3])}</div><div class="r">参考：${esc(m[4])}</div></div>`).join('');
  }

  function qs() {
    const p = new URLSearchParams();
    if (P.f.bnature) p.set('bnature', P.f.bnature);
    if (P.f.year) p.set('year', P.f.year);
    p.set('metric', P.f.metric);
    p.set('order', P.f.order);
    return p.toString();
  }

  async function loadData(view, seq) {
    const d = await api('/v18/panorama/data?' + qs());
    if (seq != null && seq !== reqSeq) return; // 已有更新的筛选，丢弃过期响应
    P.data = d;
    renderBars(view);
    renderTrend(view);
  }

  async function loadRows(view, reset, seq) {
    if (reset) { P.rows = []; P.offset = 0; }
    const p = new URLSearchParams(qs());
    p.set('limit', 200); p.set('offset', P.offset);
    const r = await api('/v18/panorama/rows?' + p.toString());
    if (seq != null && seq !== reqSeq) return;
    P.total = r.total;
    P.rows = P.rows.concat(r.rows);
    P.offset += r.rows.length;
    renderTable(view);
  }

  // 统一从 DOM 读取全部筛选条件后发起唯一一次“应用”，避免各控件自动加载造成参数不一致/竞态
  async function applyFilters(view) {
    P.f.bnature = $('#fType', view).value;
    P.f.year = $('#fYear', view).value;
    P.f.metric = $('#fMetric', view).value;
    P.f.order = $('#fOrder', view).value;
    const seq = ++reqSeq;
    try {
      await loadData(view, seq);
      await loadRows(view, true, seq);
    } catch (e) {
      if (seq === reqSeq) toast('筛选加载失败：' + (e.message || e), 'err');
    }
  }

  async function loadReport(view) {
    P.report = await api('/v18/panorama/report');
    renderReport(view);
  }

  /* ------------------------------------------------------------ 图表 */
  function metricLabel() {
    const m = (P.meta.metrics || []).find((x) => x[0] === P.f.metric);
    return m ? m[1] : P.f.metric;
  }
  function fmt(v) {
    if (v === null || v === undefined) return '—';
    return Math.abs(v) >= 1000 ? Number(v).toLocaleString('zh-CN', { maximumFractionDigits: 1 })
      : (Math.round(v * 100) / 100).toString();
  }

  function renderBars(view) {
    const d = P.data; if (!d) return;
    $('#barTitle', view).textContent = '各类型平均 · ' + metricLabel() + (P.f.year ? '（' + P.f.year + '年）' : '（2009–2024均值）');
    const rows = d.groups.map((g) => ({ name: g.name, v: g.avg[P.f.metric], banks: g.banks }))
      .filter((x) => x.v !== null && x.v !== undefined);
    const host = $('#panoBars', view);
    if (!rows.length) { host.innerHTML = '<div class="meta">当前筛选下该指标暂无数据</div>'; return; }
    const maxAbs = Math.max(...rows.map((x) => Math.abs(x.v)), 1e-9);
    host.innerHTML = rows.map((x) => {
      const w = Math.abs(x.v) / (2 * maxAbs) * 100; // 半区为 50%
      const neg = x.v < 0;
      const style = neg
        ? `right:50%;width:${w}%`
        : `left:50%;width:${w}%`;
      return `<div class="pano-bar-row">
        <span class="nm" title="${esc(x.name)}（${x.banks}家）">${esc(x.name)}<span class="pano-badge">${x.banks}家</span></span>
        <div class="pano-bar-track"><div class="pano-bar-zero"></div><div class="pano-bar ${neg ? 'neg' : ''}" style="${style}"></div></div>
        <span class="pano-bar-val">${fmt(x.v)}</span></div>`;
    }).join('');
  }

  function renderTrend(view) {
    const d = P.data; if (!d) return;
    const scopeName = P.f.bnature ? (d.groups[0] ? d.groups[0].name : '所选类型') : '全部样本均值';
    $('#trendTitle', view).textContent = '年度趋势 · ' + metricLabel() + '（' + scopeName + '·跨年' + (P.f.year ? '，不受单年筛选限制' : '') + '）';
    const pts = d.trend.map((t) => ({ x: Number(t.year), y: t.avg[P.f.metric] }))
      .filter((p) => p.y !== null && p.y !== undefined).sort((a, b) => a.x - b.x);
    const host = $('#panoTrend', view);
    if (pts.length < 2) { host.innerHTML = '<div class="meta">年度数据不足</div>'; return; }
    const W = 560, H = 240, PL = 46, PR = 16, PT = 18, PB = 34;
    const ys = pts.map((p) => p.y);
    let ymin = Math.min(...ys), ymax = Math.max(...ys);
    if (ymin === ymax) { ymin -= 1; ymax += 1; }
    const pad = (ymax - ymin) * 0.12; ymin -= pad; ymax += pad;
    const X = (i) => PL + (pts.length === 1 ? 0 : i * (W - PL - PR) / (pts.length - 1));
    const Y = (v) => PT + (ymax - v) * (H - PT - PB) / (ymax - ymin);
    const line = pts.map((p, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)},${Y(p.y).toFixed(1)}`).join(' ');
    const zeroY = (ymin < 0 && ymax > 0) ? Y(0) : null;
    const ticks = 4;
    let grid = '';
    for (let i = 0; i <= ticks; i++) {
      const v = ymin + (ymax - ymin) * i / ticks, y = Y(v);
      grid += `<line x1="${PL}" y1="${y}" x2="${W - PR}" y2="${y}" stroke="#eef1f6"/>
               <text x="${PL - 6}" y="${y + 3}" text-anchor="end" font-size="10" fill="#8a93a5">${fmt(v)}</text>`;
    }
    const xlabels = pts.map((p, i) => (i % Math.ceil(pts.length / 8) === 0 || i === pts.length - 1)
      ? `<text x="${X(i)}" y="${H - 12}" text-anchor="middle" font-size="10" fill="#8a93a5">${p.x}</text>` : '').join('');
    const dots = pts.map((p, i) =>
      `<circle cx="${X(i)}" cy="${Y(p.y)}" r="3" fill="#3b73d9"><title>${p.x}：${fmt(p.y)}</title></circle>`).join('');
    host.innerHTML = `<svg class="pano-svg" viewBox="0 0 ${W} ${H}" role="img">
      ${grid}
      ${zeroY !== null ? `<line x1="${PL}" y1="${zeroY}" x2="${W - PR}" y2="${zeroY}" stroke="#c6cedd" stroke-dasharray="4 3"/>` : ''}
      <path d="${line}" fill="none" stroke="#3b73d9" stroke-width="2.2"/>${dots}${xlabels}
    </svg>`;
  }

  /* ------------------------------------------------------------ 明细表 */
  const COLS = [
    ['year', '年份'], ['name', '银行'], ['bnature_cn', '类型'], ['stkcd', '上市代码'],
    ['total_assets_yi', '总资产(亿)'], ['npl_pct', '不良率%'], ['car_pct', 'CAR%'],
    ['provision_cov_pct', '拨备%'], ['liquidity_pct', '流动性%'], ['roa_pct', 'ROA%'],
    ['loan_growth_pct', '贷款增%'], ['cost_income_pct', '成本收入%']
  ];
  function renderTable(view) {
    const t = $('#panoTable', view);
    const hl = P.f.metric;
    const head = '<thead><tr>' + COLS.map(([k, l]) =>
      `<th class="${k === hl ? 'hl' : ''}">${l}${k === hl ? ' ▼' : ''}</th>`).join('') + '</tr></thead>';
    const body = '<tbody>' + P.rows.map((r) => '<tr>' + COLS.map(([k]) => {
      let v = r[k];
      if (k === 'year') v = (v === null || v === undefined || v === '') ? '—' : String(v); // 年份不做千分位
      else if (k === 'stkcd') v = v || (r.is_listed ? '上市' : '—');
      else if (k === 'name' && r.is_listed) v = (v || '') + ' ★';
      else if (typeof v === 'number') v = fmt(v);
      else if (v === null || v === undefined || v === '') v = '—';
      return `<td class="${k === hl ? 'hl' : ''}">${esc(v)}</td>`;
    }).join('') + '</tr>').join('') + '</tbody>';
    t.innerHTML = head + body;
    const more = $('#panoMore', view);
    more.style.display = P.rows.length < P.total ? '' : 'none';
    more.textContent = `加载更多（已显示 ${P.rows.length}/${P.total}）`;
  }

  /* ------------------------------------------------------------ 报告 */
  function stepDone(code) {
    try {
      const a = window.S && S.openTaskId;
      // 优先用任务中心已加载的步骤日志不可得时，以报告状态+本地标记兜底
      return P._doneSteps && P._doneSteps[code];
    } catch (e) { return false; }
  }
  function renderReport(view) {
    const box = $('#panoReportBody', view);
    const r = P.report;
    const steps = $('#panoSteps', view);
    const viewDone = stepDone('PANORAMA_VIEW') || !!(r && r.view_done); // 后端步骤日志保证刷新后仍回显
    const repDone = !!(r && r.report && r.report.status === 'SUBMITTED');
    steps.innerHTML = `
      <span class="pano-step ${viewDone ? 'done' : ''}">${viewDone ? '✅' : '⬜'} 步骤1 查阅全景与词典（40分）</span>
      <span class="pano-step ${repDone ? 'done' : ''}">${repDone ? '✅' : '⬜'} 步骤2 提交分析报告（60分）</span>`;
    if (!r || !r.assignment) {
      box.innerHTML = `<div class="alert warn">尚未找到 E26 任务记录。请先到「实训任务」中开始 <b>E26 行业全景：120 家银行控制变量数据分析</b>，再回到本页提交；数据浏览与图表不受影响。</div>`;
      return;
    }
    const rep = r.report || {};
    const locked = r.assignment.status === 'SCORED';
    let scoreTxt = '';
    if (locked && r.assignment.teacher_score != null) {
      scoreTxt = `<div class="alert ok">教师评分：<b>${r.assignment.teacher_score}</b> 分　${esc(r.assignment.teacher_comment || '')}</div>`;
    } else if (r.assignment.score != null) {
      scoreTxt = `<div class="alert" style="background:#eef4ff;border-left:3px solid #3b73d9;color:#2b4a7a">步骤自动得分：<b>${r.assignment.score}</b> 分（任务已提交，待教师复核终评）${r.assignment.teacher_comment ? '　' + esc(r.assignment.teacher_comment) : ''}</div>`;
    }
    box.innerHTML = `
      ${scoreTxt}
      ${locked ? '<div class="alert ok">报告已被教师评分锁定，以下为只读内容。</div>' : ''}
      <textarea id="panoContent" maxlength="2000" placeholder="请结合分组对比或年度趋势，写出至少 30 字的发现，例如：哪类银行不良率/资本充足率呈现什么特征、可能原因、对经营的启示……"
        ${locked ? 'disabled' : ''}>${esc(rep.content || '')}</textarea>
      <div style="display:flex;gap:10px;margin-top:8px;align-items:center;flex-wrap:wrap">
        ${locked ? '' : `
        <button class="btn" id="panoDraft">💾 保存草稿</button>
        <button class="btn primary" id="panoSubmit">📤 提交报告（≥30字）</button>`}
        <span class="meta" id="panoMsg">${rep.status === 'SUBMITTED' ? '已于 ' + esc(rep.submitted_at || '') + ' 提交，可补充后重新提交（教师评分前）' : '草稿不会计入步骤完成'}</span>
      </div>`;
    if (!locked) {
      $('#panoDraft', box).onclick = async () => {
        const content = $('#panoContent', box).value;
        await api('/v18/panorama/report', { method: 'POST', body: { content, submit: false } });
        toast('草稿已保存'); loadReport(view);
      };
      $('#panoSubmit', box).onclick = async () => {
        const content = $('#panoContent', box).value.trim();
        if (content.length < 30) { toast('分析报告不少于 30 个字'); return; }
        try {
          const res = await api('/v18/panorama/report', { method: 'POST', body: { content, submit: true } });
          toast(res.linked_assignment ? '报告已提交，E26 步骤已完成' : '报告已提交（任务步骤将在开始 E26 后关联）');
          loadReport(view);
        } catch (e) { toast(e.message || '提交失败'); }
      };
    }
  }

  async function markView(view, silent) {
    try {
      const res = await api('/v18/panorama/view', { method: 'POST', body: {} });
      P._doneSteps = P._doneSteps || {}; P._doneSteps.PANORAMA_VIEW = true;
      if (!silent) toast(res.linked_assignment ? '已标记“查阅全景”步骤' : '已记录查阅（开始 E26 任务后计入成绩）');
      renderReport(view);
    } catch (e) { if (!silent) toast(e.message || '操作失败'); }
  }

  /* ------------------------------------------------------------ 事件 */
  function bindEvents(view) {
    $('#fApply', view).onclick = () => applyFilters(view);
    // 任一筛选控件变化都统一走 applyFilters（内部从 DOM 读全量条件），避免只更新单个字段
    ['fType', 'fYear', 'fMetric', 'fOrder'].forEach((id) => {
      const el = $('#' + id, view);
      if (el) el.onchange = () => applyFilters(view);
    });
    $('#fReset', view).onclick = async () => {
      P.f = { bnature: '', year: '', metric: 'npl_pct', order: 'desc' };
      $('#fType', view).value = ''; $('#fYear', view).value = '';
      $('#fMetric', view).value = 'npl_pct'; $('#fOrder', view).value = 'desc';
      const seq = ++reqSeq;
      await loadData(view, seq); await loadRows(view, true, seq);
    };
    $('#panoMore', view).onclick = () => loadRows(view, false, reqSeq);
    $('#panoViewBtn', view).onclick = () => markView(view, false);
    $('#panoExport', view).onclick = (e) => {
      e.currentTarget.href = '/api/v18/panorama/export.csv?' + qs();
    };
  }

  function maybeAutoFromTask(view) {
    const pf = (window.S && S.taskPrefill) || {};
    if (!pf.stepCode) return;
    const key = pf.taskId + '|' + pf.stepCode;
    if (S._panoAutoKey === key) return;
    S._panoAutoKey = key;
    if (pf.stepCode === 'PANORAMA_VIEW') markView(view, true);
    if (pf.stepCode === 'PANORAMA_REPORT') {
      setTimeout(() => { const ta = $('#panoContent', view); if (ta) { ta.focus(); ta.scrollIntoView({ behavior: 'smooth', block: 'center' }); } }, 300);
    }
  }

  injectCss();
  injectNav();
  setTimeout(injectNav, 500);
})();
