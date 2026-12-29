/* ============================================================
 * BPSP v1.7 P0 扩展前端
 * 学习手册 / 分支情景实训 / 贷前尽调·审查工作台 / 题库批量导入与测验关联
 * 依赖 app.js 全局：api go toast $ $$ S PAGES NAV ROUTE_TITLES buildNav
 * ============================================================ */
(function () {
  'use strict';

  /* ------------------------------------------------------------ 样式 */
  const CSS = `
.hb-layout{display:grid;grid-template-columns:260px 1fr;gap:14px;margin-top:14px;align-items:start}
.hb-toc{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:10px;position:sticky;top:10px;max-height:calc(100vh - 120px);overflow:auto}
.hb-g{font-size:12px;color:#6b7280;font-weight:700;padding:10px 8px 4px}
.hb-i{display:block;padding:7px 10px;border-radius:8px;cursor:pointer;font-size:13.5px;color:#1f2937;line-height:1.35}
.hb-i:hover{background:#eef4ff}.hb-i.active{background:#2563eb;color:#fff}
.hb-body{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:22px 26px;min-height:420px;line-height:1.8}
.hb-body h2{margin:0 0 12px;font-size:21px}.hb-body h3{margin:18px 0 8px;font-size:16px;color:#1e3a8a}
.hb-body .hb-note{background:#eff6ff;border-left:4px solid #3b82f6;padding:8px 12px;border-radius:6px;font-size:13px;color:#1e40af;margin-bottom:10px}
.hb-body .hb-warn{background:#fef2f2;border-left:4px solid #ef4444;padding:10px 14px;border-radius:6px;color:#991b1b;margin:12px 0;font-weight:600}
.hb-body .hb-say{background:#f0fdf4;border-left:4px solid #22c55e;padding:8px 12px;border-radius:6px;margin:8px 0;font-size:14px}
.hb-body .hb-table{border-collapse:collapse;width:100%;margin:10px 0;font-size:13.5px}
.hb-body .hb-table th,.hb-body .hb-table td{border:1px solid #e5e7eb;padding:7px 10px;text-align:left;vertical-align:top}
.hb-body .hb-table th{background:#f8fafc}.hb-body .hb-flow{padding-left:22px}.hb-body .hb-flow li{margin:6px 0}
.sc-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:14px;margin-top:14px}
.sc-card{background:#fff;border:1px solid #e5e7eb;border-radius:14px;padding:18px;display:flex;flex-direction:column;gap:8px}
.sc-card h3{margin:0;font-size:17px}.sc-card .meta{font-size:12px;color:#6b7280}
.sc-card .brief{font-size:13.5px;color:#374151;line-height:1.7;flex:1}
.sc-goals{display:flex;flex-wrap:wrap;gap:6px}.sc-goals span{background:#eef4ff;color:#1d4ed8;border-radius:999px;padding:2px 10px;font-size:12px}
.sc-best{font-size:12.5px;color:#047857}.sc-player{max-width:860px;margin:14px auto;background:#fff;border:1px solid #e5e7eb;border-radius:14px;overflow:hidden}
.sc-top{display:flex;align-items:center;gap:10px;padding:12px 18px;background:linear-gradient(90deg,#1e3a8a,#2563eb);color:#fff}
.sc-top .sp{flex:1}.sc-score{font-weight:700;background:rgba(255,255,255,.18);padding:3px 12px;border-radius:999px;font-size:13px}
.sc-stage{padding:20px 22px}.sc-speaker{font-weight:700;color:#1e3a8a;margin-bottom:8px}
.sc-text{font-size:15px;line-height:1.9;color:#111827;background:#f8fafc;border-radius:10px;padding:14px 16px}
.sc-choices{display:flex;flex-direction:column;gap:10px;margin-top:16px}
.sc-choice{text-align:left;padding:12px 15px;border:1.5px solid #dbe3ef;border-radius:10px;background:#fff;cursor:pointer;font-size:14px;line-height:1.6;transition:.15s}
.sc-choice:hover{border-color:#2563eb;background:#f5f9ff}
.sc-choice.correct{background:#e8f8ef;border-color:#16a34a;color:#14532d;font-weight:700}
.sc-choice.wrong{background:#fdecec;border-color:#dc2626;color:#7f1d1d;font-weight:700}
.sc-choice:disabled{opacity:1;cursor:default}
.sc-choice.correct:disabled{background:#e8f8ef;border-color:#16a34a;color:#14532d;-webkit-text-fill-color:#14532d}
.sc-choice.wrong:disabled{background:#fdecec;border-color:#dc2626;color:#7f1d1d;-webkit-text-fill-color:#7f1d1d}
.sc-choice.dim:disabled{background:#f8fafc;border-color:#e2e8f0;color:#94a3b8;-webkit-text-fill-color:#94a3b8;font-weight:400}
.sc-fb{margin-top:14px;border-radius:10px;padding:12px 15px;font-size:13.5px;line-height:1.7;display:none}
.sc-fb.ok{display:block;background:#f0fdf4;border:1px solid #86efac;color:#166534}
.sc-fb.no{display:block;background:#fffbeb;border:1px solid #fcd34d;color:#92400e}
.sc-result{text-align:center;padding:26px 22px}.sc-result .big{font-size:40px;font-weight:800;margin:8px 0}
.sc-result .pass{color:#16a34a}.sc-result .fail{color:#dc2626}
.pk-tabs{display:flex;gap:8px;margin:14px 0;flex-wrap:wrap}
.pk-steps{display:flex;gap:6px;flex-wrap:wrap;margin:10px 0 16px}
.pk-step{font-size:12.5px;padding:5px 11px;border-radius:999px;background:#f1f5f9;color:#475569;border:1px solid #e2e8f0}
.pk-step.done{background:#dcfce7;color:#15803d;border-color:#86efac}
.pk-group{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:16px 18px;margin-bottom:14px}
.pk-group h4{margin:0 0 12px;font-size:15px;color:#1e3a8a;display:flex;align-items:center;gap:8px}
.pk-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.pk-grid .full{grid-column:1/-1}
.pk-grid label{display:block;font-size:12.5px;color:#4b5563;margin-bottom:4px}
.pk-grid input,.pk-grid textarea,.pk-grid select{width:100%;padding:8px 10px;border:1px solid #d1d5db;border-radius:8px;font-size:13.5px;font-family:inherit;box-sizing:border-box}
.pk-grid textarea{min-height:64px;resize:vertical}
.pk-actions{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:10px 0}
.pk-teacher-item{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:12px 14px;margin-bottom:10px;cursor:pointer}
.pk-teacher-item:hover{border-color:#2563eb}.pk-teacher-item.on{border-color:#2563eb;box-shadow:0 0 0 2px rgba(37,99,235,.15)}
.qi-drop{border:2px dashed #93c5fd;border-radius:12px;padding:22px;text-align:center;background:#f8faff;cursor:pointer}
.qi-preview{max-height:260px;overflow:auto;border:1px solid #e5e7eb;border-radius:8px;margin-top:10px}
.qi-preview table{border-collapse:collapse;width:100%;font-size:12.5px}.qi-preview th,.qi-preview td{border:1px solid #eef2f7;padding:6px 8px;text-align:left;vertical-align:top}
.qi-preview th{background:#f1f5f9;position:sticky;top:0}
.qi-err{color:#b91c1c;font-size:12.5px}.qi-ok{color:#15803d;font-size:13px}
@media(max-width:900px){.hb-layout{grid-template-columns:1fr}.hb-toc{position:static;max-height:none}.pk-grid{grid-template-columns:1fr}}
`;
  const styleEl = document.createElement('style');
  styleEl.textContent = CSS;
  document.head.appendChild(styleEl);

  /* ------------------------------------------------------------ 工具 */
  const esc17 = (s) => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  const $17 = (sel, root) => (root || document).querySelector(sel);
  const $17all = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const roleOf = () => (window.S && S.me && S.me.role) || '';
  const isTeacher = () => ['TEACHER', 'ADMIN'].includes(roleOf());
  async function ensureMe() { if (!window.S) window.S = {}; if (!S.me) { try { S.me = await api('/me'); } catch (e) { /* ignore */ } } return S.me; }

  /* ------------------------------------------------------------ 导航注入 */
  function injectNav() {
    if (window.NAV) {
      const stu = NAV.student.find((g) => g.group === '教学与分析');
      if (stu && !stu.items.some((i) => i[0] === 'scenarios')) {
        stu.items.push(['scenarios', '情景实训', '🎭'], ['handbook', '学习手册', '📖'], ['practical', '尽调审查工作台', '📝']);
      }
      const tea = NAV.teacher.find((g) => g.group === '教学管理');
      if (tea && !tea.items.some((i) => i[0] === 'qimport')) {
        tea.items.push(['qimport', '题库批量导入', '📥'], ['scenarios', '情景实训', '🎭'],
          ['practical', '尽调审查批阅', '📝'], ['handbook', '学习手册', '📖']);
      }
      if (window.ROUTE_TITLES) Object.assign(ROUTE_TITLES, {
        scenarios: '情景实训', handbook: '学习手册', practical: '信贷尽调与审查工作台', qimport: '题库批量导入与测验关联'
      });
    }
  }
  injectNav();
  setTimeout(() => { try { if (window.S && S.me && typeof buildNav === 'function') buildNav(); } catch (e) { /* ignore */ } }, 500);

  const SC_STEP_MAP = {
    SC_CASH_DONE: 'CASH', SC_KYC_DONE: 'KYC',
    SC_POSTLOAN_DONE: 'POSTLOAN', SC_NPL_DONE: 'NPL',
    SC_CARD_DONE: 'CARD', SC_MKT_DONE: 'MKT'
  };
  const PK_PREFIX = { DD_: 'DD', LR_: 'LR' };

  /* ============================================================ 学习手册 */
  PAGES.handbook = async (view) => {
    await ensureMe();
    view.innerHTML = `
      <div class="page-head"><div><h1>📖 精选学习手册</h1>
      <div class="sub">由培训资料精简提取，按“流程—阈值—话术—易错点—对应实训”组织；均为教学模拟口径，以现行法规与本行制度为准。</div></div></div>
      <div class="hb-layout">
        <aside class="hb-toc" id="hbToc"><div class="loading">目录加载中…</div></aside>
        <section class="hb-body" id="hbBody"><div class="loading">请选择左侧章节</div></section>
      </div>`;
    const toc = await api('/v17/handbook');
    const groups = {};
    toc.items.forEach((it) => { (groups[it.group] = groups[it.group] || []).push(it); });
    $17('#hbToc').innerHTML = Object.keys(groups).map((g) =>
      `<div class="hb-g">${esc17(g)}</div>` +
      groups[g].map((c) => `<a class="hb-i" data-id="${c.id}">${esc17(c.title)}</a>`).join('')).join('');
    const open = async (id) => {
      $17all('.hb-i', view).forEach((a) => a.classList.toggle('active', a.dataset.id === id));
      const body = $17('#hbBody');
      body.innerHTML = '<div class="loading">章节加载中…</div>';
      try {
        const ch = await api('/v17/handbook/' + id);
        body.innerHTML = ch.html;
        body.scrollTop = 0;
      } catch (e) {
        body.innerHTML = '<div class="alert bad">章节加载失败：' + esc17(e.message) + '</div>';
      }
    };
    $17all('.hb-i', view).forEach((a) => { a.onclick = () => open(a.dataset.id); });
    const want = S._hbId || toc.items[0].id;
    S._hbId = null;
    open(want);
  };

  /* ============================================================ 情景实训 */
  const SC = { code: null, run: null, node: null, score: 0, busy: false };

  PAGES.scenarios = async (view) => {
    await ensureMe();
    // 切换登录账号后重置播放器残留状态
    if (SC._uid && S.me && SC._uid !== S.me.id) { SC.code = null; SC.run = null; SC.node = null; SC._lastResult = null; S._scAutoKey = null; }
    SC._uid = S.me ? S.me.id : SC._uid;
    // 从任务步骤“去完成”跳入：自动打开对应情景（按 task+step 去重，允许不同任务再次自动进入）
    const pf = S.taskPrefill || {};
    const autoCode = SC_STEP_MAP[pf.stepCode];
    const autoKey = pf.taskId + '|' + pf.stepCode;
    if (autoCode && S._scAutoKey !== autoKey) {
      S._scAutoKey = autoKey;
      return renderPlayer(view, autoCode);
    }
    if (SC.code) return renderPlayer(view, SC.code);
    return renderList(view);
  };

  async function renderList(view) {
    SC.code = null;
    const data = await api('/v17/scenarios');
    view.innerHTML = `
      <div class="page-head"><div><h1>🎭 分支情景实训</h1>
      <div class="sub">沉浸式分支剧情：你的每个选择都会得到即时讲解，错误可返回重选；达到及格分即自动完成对应实训任务步骤并计入成绩。</div></div></div>
      <div class="sc-grid" id="scGrid"><div class="loading">加载中…</div></div>
      ${isTeacher() ? '<div class="pk-group" style="margin-top:16px"><h4>全班情景作答记录（最近 500 条）</h4><div id="scRuns"><div class="loading">加载中…</div></div></div>' : ''}`;
    const grid = $17('#scGrid', view);
    grid.innerHTML = data.items.map((s) => {
      const best = s.my_best;
      const bestTxt = best ? `<div class="sc-best">我的最佳：${best.score} 分 · ${best.passed ? '已及格 ✅' : '未及格'} · ${esc17(best.finished_at || '')}</div>` : '<div class="meta">尚未挑战</div>';
      const stat = isTeacher() && s.stat ? `<div class="meta">全班：${s.stat.done || 0}/${s.stat.runs || 0} 人次完成${s.stat.avg_score ? '，平均 ' + Math.round(s.stat.avg_score) + ' 分' : ''}</div>` : '';
      return `<div class="sc-card">
        <h3>${esc17(s.title)}</h3>
        <div class="meta">${esc17(s.category || '')} · 建议岗位 ${esc17(s.role || '')} · 及格 ${s.pass_score} 分</div>
        <div class="sc-goals">${(s.goals || []).map((g) => `<span>${esc17(g)}</span>`).join('')}</div>
        <div class="brief">${esc17(s.brief)}</div>
        ${bestTxt}${stat}
        <button class="btn primary" data-code="${s.code}">${best ? '再次挑战' : '开始情景'}</button>
      </div>`;
    }).join('');
    $17all('button[data-code]', grid).forEach((b) => { b.onclick = () => renderPlayer(view, b.dataset.code); });
    if (isTeacher()) {
      try {
        const runs = await api('/v17/teacher/scenario-runs');
        const host = $17('#scRuns', view);
        if (!runs.items.length) { host.innerHTML = '<div class="meta">暂无学生作答记录</div>'; return; }
        host.innerHTML = `<div class="qi-preview"><table><thead><tr><th>学生</th><th>情景</th><th>得分</th><th>结果</th><th>状态</th><th>时间</th></tr></thead><tbody>` +
          runs.items.map((r) => `<tr><td>${esc17(r.real_name || r.username)}</td><td>${esc17(r.scenario_code)}</td>
            <td>${r.score}</td><td>${r.passed ? '及格' : '未及格'}</td><td>${r.status === 'DONE' ? '完成' : (r.status === 'ABANDONED' ? '已放弃' : '进行中')}</td>
            <td>${esc17(r.finished_at || r.started_at || '')}</td></tr>`).join('') + '</tbody></table></div>';
      } catch (e) { $17('#scRuns', view).innerHTML = '<div class="qi-err">' + esc17(e.message) + '</div>'; }
    }
  }

  async function renderPlayer(view, code, restart) {
    SC.code = code;
    view.innerHTML = `<div class="sc-player"><div class="loading" style="padding:40px">情景载入中…</div></div>`;
    const st = await api('/v17/scenario/start', { method: 'POST', body: { code, restart: !!restart } });
    SC.run = st.run_id; SC.node = st.node; SC.score = st.score; SC.busy = false;
    drawPlayer(view, st.scenario, null);
  }

  function drawPlayer(view, scenario, feedback) {
    // 每次重绘（点“继续”进入下一节点 / 查看结果）都释放作答锁；
    // 否则首次作答成功后 SC.busy 一直为 true，后续节点选项会被 onclick 直接拦截。
    SC.busy = false;
    const node = SC.node;
    const ending = node && node.ending;
    view.innerHTML = `
      <div class="sc-player">
        <div class="sc-top"><span>🎭 ${esc17(scenario.title)}</span><span class="sp"></span>
          <span class="sc-score">当前得分 ${SC.score}</span>
          <button class="btn sm" id="scRestart" title="放弃当前进度，从第一个情节重新开始">↻ 重新开始</button>
          <button class="btn sm" id="scBack">返回列表</button></div>
        <div class="sc-stage" id="scStage"></div>
      </div>`;
    const stage = $17('#scStage', view);
    $17('#scRestart', view).onclick = () => renderPlayer(view, scenario.code, true);
    if (ending) {
      const passed = SC._lastResult ? SC._lastResult.passed : SC.score >= scenario.pass_score;
      const res = SC._lastResult || {};
      stage.innerHTML = `<div class="sc-result">
        <div class="sc-speaker">${esc17(node.speaker || '情景总结')}</div>
        <div class="sc-text" style="text-align:left">${esc17(node.text || '')}</div>
        <div class="big ${passed ? 'pass' : 'fail'}">${SC.score} 分 · ${passed ? '🎉 及格' : '未及格'}</div>
        <div class="sc-text" style="text-align:left">📌 ${esc17(node.summary || res.summary || '')}</div>
        <div class="pk-actions" style="justify-content:center;margin-top:18px">
          <button class="btn primary" id="scRetry">重新挑战</button>
          <button class="btn" id="scList">返回情景列表</button>
          <button class="btn" id="scTasks">去实训任务查看成绩</button>
        </div>
        ${res.linked_assignment ? '<div class="qi-ok" style="margin-top:8px">✅ 成绩已回写到对应实训任务步骤。</div>' : '<div class="meta" style="margin-top:8px">提示：从「实训任务」对应步骤进入并开始任务后，及格成绩会自动回写。</div>'}
      </div>`;
      $17('#scRetry').onclick = () => renderPlayer(view, scenario.code, true);
      $17('#scList').onclick = () => renderList(view);
      $17('#scTasks').onclick = () => go('tasks');
      $17('#scBack').onclick = () => renderList(view);
      return;
    }
    stage.innerHTML = `
      <div class="sc-speaker">${esc17(node.speaker || '')}</div>
      <div class="sc-text">${esc17(node.text || '')}</div>
      <div class="sc-choices" id="scChoices">
        ${(node.choices || []).map((c) => `<button class="sc-choice" data-k="${esc17(c.key)}">${esc17(c.text)}</button>`).join('')}
      </div>
      <div class="sc-fb" id="scFb"></div>`;
    $17all('.sc-choice', stage).forEach((b) => {
      b.onclick = async () => {
        if (SC.busy) return;
        SC.busy = true;
        $17all('.sc-choice', stage).forEach((x) => { x.disabled = true; });
        try {
          const r = await api('/v17/scenario/answer', {
            method: 'POST', body: { run_id: SC.run, node_id: node.id, choice: b.dataset.k }
          });
          SC.score = r.score; SC.node = r.node;
          // 选项红绿状态：所选项着色；答错时同时标出正确项，其余弱化
          $17all('.sc-choice', stage).forEach((x) => {
            const k = x.dataset.k;
            if (k === b.dataset.k) x.classList.add(r.correct ? 'correct' : 'wrong');
            else if (!r.correct && r.correct_key && k === r.correct_key) x.classList.add('correct');
            else x.classList.add('dim');
          });
          const fb = $17('#scFb', stage);
          fb.className = 'sc-fb ' + (r.correct ? 'ok' : 'no');
          fb.innerHTML = (r.correct ? '✅ ' : '💡 ') + esc17(r.feedback || '');
          const cont = document.createElement('button');
          cont.className = 'btn primary'; cont.style.marginTop = '12px';
          cont.textContent = r.finished ? '查看结果' : '继续';
          cont.onclick = () => { SC._lastResult = r.result; drawPlayer(view, scenario, null); };
          fb.appendChild(document.createElement('br'));
          fb.appendChild(cont);
        } catch (e) {
          toast(e.message, 'err');
          SC.busy = false;
          $17all('.sc-choice', stage).forEach((x) => { x.disabled = false; });
        }
      };
    });
    $17('#scBack').onclick = () => renderList(view);
  }

  /* ============================================================ 尽调 / 审查工作台 */
  const PK_FORMS = {
    DD: {
      name: '小微企业贷前尽职调查（E19）',
      groups: [
        { stage: 1, title: '① 受理与准入初判', fields: [
          { k: 'dd_customer', label: '客户/企业名称', req: 1 },
          { k: 'dd_apply', label: '申请金额、期限与用途', type: 'textarea', req: 1 },
          { k: 'dd_docs', label: '申请资料完整性', type: 'select', opts: ['齐全', '基本齐全，需补正', '不齐全'] },
          { k: 'dd_admit', label: '准入初判', type: 'select', opts: ['符合准入，同意受理', '补正后受理', '不符合准入，不予受理'] }] },
        { stage: 2, title: '② 企业基本信息采集', fields: [
          { k: 'dd_addr', label: '经营场所与经营范围' },
          { k: 'dd_years', label: '经营年限 / 股权结构 / 实际控制人' },
          { k: 'dd_license', label: '证照、征信与涉诉情况', type: 'textarea' }] },
        { stage: 3, title: '③ 财务与现金流核查', fields: [
          { k: 'dd_asset', label: '资产总额 / 负债总额（万元）' },
          { k: 'dd_sales', label: '年销售收入 / 银行流水（万元）' },
          { k: 'dd_cash', label: '现金流与到期债务覆盖判断', type: 'textarea', req: 1 }] },
        { stage: 4, title: '④ 经营与侧面调查', fields: [
          { k: 'dd_onsite', label: '现场调查（库存/开工/客流/存栏）', type: 'textarea' },
          { k: 'dd_side', label: '侧面对象与证言（商户/市场/村会计/上下游）', type: 'textarea' },
          { k: 'dd_cross', label: '交叉验证结论', type: 'textarea' }] },
        { stage: 5, title: '⑤ 担保调查', fields: [
          { k: 'dd_guarantor', label: '保证人及代偿能力（独立访谈）' },
          { k: 'dd_collateral', label: '抵质押物权属、价值与登记安排', type: 'textarea' }] },
        { stage: 6, title: '⑥ 风险判断', fields: [
          { k: 'dd_risk4', label: '非财务/财务/现金流/担保四类风险归纳', type: 'textarea', req: 1 },
          { k: 'dd_suggest', label: '额度、期限、利率与放款条件建议', type: 'textarea', req: 1 }] },
        { stage: 7, title: '⑦ 尽调报告（结论在底部统一填写）', fields: [
          { k: 'dd_points', label: '报告要点与调查声明（真实性/完整性负责）', type: 'textarea' }] }]
    },
    LR: {
      name: '贷款审查审批（E20）',
      groups: [
        { stage: 1, title: '① 完整性合规性初审', fields: [
          { k: 'lr_docs', label: '资料齐全性与表内勾稽核对', type: 'textarea', req: 1 },
          { k: 'lr_policy', label: '准入政策与合规性意见', type: 'select', opts: ['符合，进入风险审查', '退回补充材料', '不符合，终止审查'] }] },
        { stage: 2, title: '② 四类风险审查', fields: [
          { k: 'lr_nonfin', label: '非财务因素风险', type: 'textarea' },
          { k: 'lr_fin', label: '财务因素风险', type: 'textarea' },
          { k: 'lr_cash', label: '现金流量风险', type: 'textarea' },
          { k: 'lr_guar', label: '担保措施风险', type: 'textarea' }] },
        { stage: 3, title: '③ 撰写审查报告', fields: [
          { k: 'lr_eval', label: '综合风险评价', type: 'textarea', req: 1 },
          { k: 'lr_terms', label: '额度/利率/期限/放款条件建议', type: 'textarea', req: 1 }] },
        { stage: 4, title: '④ 审批结论与授权（结论在底部填写）', fields: [
          { k: 'lr_decision', label: '审批结论', type: 'select', opts: ['同意', '有条件同意', '否决'] },
          { k: 'lr_level', label: '审批层级 / 授权记录' }] }]
    }
  };
  const PK = { kind: 'DD', teacherId: null };

  PAGES.practical = async (view) => {
    await ensureMe();
    const pf = S.taskPrefill || {};
    const autoKind = Object.keys(PK_PREFIX).find((p) => (pf.stepCode || '').startsWith(p));
    if (autoKind && S._pkAutoKey !== pf.taskId + '|' + pf.stepCode) {
      S._pkAutoKey = pf.taskId + '|' + pf.stepCode;
      PK.kind = PK_PREFIX[autoKind];
    }
    if (isTeacher()) return renderTeacherPractical(view);
    return renderStudentPractical(view);
  };

  async function renderStudentPractical(view) {
    const kind = PK.kind;
    view.innerHTML = `
      <div class="page-head"><div><h1>📝 信贷尽调与审查工作台</h1>
      <div class="sub">按真实信贷流程分阶段填写、逐阶段保存并自动勾选任务步骤；全部完成后提交报告，由教师评分。</div></div></div>
      <div class="pk-tabs">
        <button class="btn ${kind === 'DD' ? 'primary' : ''}" data-k="DD">E19 贷前尽职调查（七步）</button>
        <button class="btn ${kind === 'LR' ? 'primary' : ''}" data-k="LR">E20 贷款审查审批（四步）</button>
      </div>
      <div id="pkBody"><div class="loading">加载中…</div></div>`;
    $17all('.pk-tabs button', view).forEach((b) => { b.onclick = () => { PK.kind = b.dataset.k; renderStudentPractical(view); }; });
    const data = await api('/v17/practical?kind=' + kind);
    const body = $17('#pkBody', view);
    if (!data.assignment) {
      body.innerHTML = `<div class="pk-group"><h4>尚未开始对应实训任务</h4>
        <p>请先到「实训任务」中开始 <b>${data.task_code}</b> 任务并点击步骤的“去完成”，系统会自动把你带到这里并关联成绩。</p>
        <button class="btn primary" id="pkGoTasks">前往实训任务</button></div>`;
      $17('#pkGoTasks').onclick = () => go('tasks');
      return;
    }
    const rep = data.report;
    const payload = (rep && rep.payload) || {};
    const locked = rep && rep.status === 'SCORED';
    const doneStages = rep ? rep.stage : 0;
    const form = PK_FORMS[kind];
    body.innerHTML = `
      <div class="pk-steps">${data.stages.map((s) =>
        `<span class="pk-step ${s.stage <= doneStages ? 'done' : ''}">${s.stage}. ${esc17(s.title)}${s.stage <= doneStages ? ' ✓' : ''}</span>`).join('')}</div>
      ${rep && rep.status === 'SUBMITTED' ? '<div class="alert info">报告已提交，等待教师评分；评分前仍可补充后重新提交。</div>' : ''}
      ${locked ? `<div class="alert good" style="background:#f0fdf4;border:1px solid #86efac;color:#166534;border-radius:8px;padding:10px 14px">教师已评分：<b>${rep.teacher_score}</b> 分　${esc17(rep.teacher_comment || '')}</div>` : ''}
      <div id="pkGroups">${form.groups.map((g) => `
        <div class="pk-group" data-stage="${g.stage}">
          <h4>${esc17(g.title)}</h4>
          <div class="pk-grid">${g.fields.map((f) => fieldHtml(f, payload[f.k], locked)).join('')}</div>
          ${locked ? '' : `<div class="pk-actions"><button class="btn sm primary" data-save-stage="${g.stage}">保存本阶段并标记完成</button>
            <span class="meta">保存后自动勾选任务对应步骤</span></div>`}
        </div>`).join('')}</div>
      <div class="pk-group">
        <h4>总体结论 / 审查意见（提交必填，不少于 10 字）</h4>
        <textarea id="pkConclusion" style="width:100%;min-height:90px;padding:10px;border:1px solid #d1d5db;border-radius:8px" ${locked ? 'disabled' : ''}>${esc17(rep ? rep.conclusion || '' : '')}</textarea>
        <div class="pk-actions">
          ${locked ? '' : `<button class="btn" id="pkSaveAll">保存全部草稿</button>
          <button class="btn primary" id="pkSubmit">提交报告并完成任务</button>`}
          <span id="pkMsg" class="qi-ok"></span>
        </div>
      </div>`;
    const collect = () => {
      const out = {};
      $17all('#pkGroups [data-k]', body).forEach((el) => { out[el.dataset.k] = el.value; });
      return out;
    };
    $17all('[data-save-stage]', body).forEach((b) => {
      b.onclick = async () => {
        const stage = Number(b.dataset.saveStage);
        try {
          const concEl = $17('#pkConclusion', body);
          await api('/v17/practical/save', { method: 'POST', body: {
            kind, stage, payload: collect(), conclusion: concEl ? concEl.value : '' } });
          toast('第 ' + stage + ' 阶段已保存并标记完成');
          renderStudentPractical(view);
        } catch (e) { toast(e.message, 'err'); }
      };
    });
    const saveAll = $17('#pkSaveAll', body);
    if (saveAll) saveAll.onclick = async () => {
      try {
        const concEl = $17('#pkConclusion', body);
        await api('/v17/practical/save', { method: 'POST', body: {
          kind, stage: doneStages, payload: collect(), conclusion: concEl ? concEl.value : '' } });
        toast('草稿已保存');
      } catch (e) { toast(e.message, 'err'); }
    };
    const submit = $17('#pkSubmit', body);
    if (submit) submit.onclick = async () => {
      const conclusion = $17('#pkConclusion', body).value.trim();
      if (conclusion.length < 10) return toast('请填写不少于 10 字的总体结论', 'err');
      try {
        const r = await api('/v17/practical/submit', { method: 'POST', body: { kind, payload: collect(), conclusion } });
        toast('报告已提交，任务步骤已完成');
        renderStudentPractical(view);
      } catch (e) { toast(e.message, 'err'); }
    };
  }

  function fieldHtml(f, val, locked) {
    val = val == null ? '' : val;
    const dis = locked ? 'disabled' : '';
    if (f.type === 'textarea')
      return `<div class="full"><label>${esc17(f.label)}${f.req ? ' *' : ''}</label><textarea data-k="${f.k}" ${dis}>${esc17(val)}</textarea></div>`;
    if (f.type === 'select')
      return `<div><label>${esc17(f.label)}</label><select data-k="${f.k}" ${dis}>
        <option value="">请选择…</option>${(f.opts || []).map((o) => `<option ${o === val ? 'selected' : ''}>${esc17(o)}</option>`).join('')}</select></div>`;
    return `<div><label>${esc17(f.label)}${f.req ? ' *' : ''}</label><input data-k="${f.k}" value="${esc17(val)}" ${dis}></div>`;
  }

  async function renderTeacherPractical(view) {
    view.innerHTML = `
      <div class="page-head"><div><h1>📝 尽调 / 审查报告批阅</h1>
      <div class="sub">查看学生 E19 尽调报告与 E20 审查报告，按报告质量评分，分数自动同步为实训任务总分并锁定。</div></div></div>
      <div class="pk-tabs">
        <button class="btn ${PK.kind === 'DD' ? 'primary' : ''}" data-k="DD">E19 贷前尽调报告</button>
        <button class="btn ${PK.kind === 'LR' ? 'primary' : ''}" data-k="LR">E20 审查审批报告</button>
      </div>
      <div id="pkTBody"><div class="loading">加载中…</div></div>`;
    $17all('.pk-tabs button', view).forEach((b) => { b.onclick = () => { PK.kind = b.dataset.k; PK.teacherId = null; renderTeacherPractical(view); }; });
    const data = await api('/v17/practical/list?kind=' + PK.kind);
    const body = $17('#pkTBody', view);
    if (!data.items.length) { body.innerHTML = '<div class="pk-group">暂无学生提交的报告。</div>'; return; }
    const cur = data.items.find((x) => x.id === PK.teacherId) || data.items[0];
    PK.teacherId = cur.id;
    const form = PK_FORMS[PK.kind];
    body.innerHTML = `
      <div style="display:grid;grid-template-columns:320px 1fr;gap:14px;align-items:start" class="pk-t-grid">
        <div>${data.items.map((r) => `<div class="pk-teacher-item ${r.id === cur.id ? 'on' : ''}" data-id="${r.id}">
          <b>${esc17(r.real_name || r.username)}</b>
          <div class="meta">${r.status === 'SCORED' ? '已评分 ' + r.teacher_score + ' 分' : (r.status === 'SUBMITTED' ? '待评分' : '草稿')} · 任务分 ${r.score == null ? '—' : r.score}</div>
          <div class="meta">${esc17(r.updated_at || '')}</div></div>`).join('')}</div>
        <div class="pk-group">
          <h4>${esc17(cur.real_name || cur.username)} 的${PK.kind === 'DD' ? '尽调' : '审查'}报告
            <span class="meta">（任务状态：${esc17(cur.assign_status)}）</span></h4>
          ${form.groups.map((g) => `<div style="margin-bottom:12px"><div class="meta" style="font-weight:700;color:#1e3a8a;margin:6px 0">${esc17(g.title)}</div>
            ${g.fields.map((f) => {
              const v = (cur.payload || {})[f.k];
              return `<div style="font-size:13px;margin:4px 0"><span class="meta">${esc17(f.label)}：</span>${v ? esc17(v) : '<span class="qi-err">未填写</span>'}</div>`;
            }).join('')}</div>`).join('')}
          <div style="background:#f8fafc;border-radius:8px;padding:10px 12px;margin:8px 0"><b>总体结论：</b>${esc17(cur.conclusion || '（未填写）')}</div>
          <div class="pk-grid" style="grid-template-columns:160px 1fr">
            <div><label>报告评分（0-100）</label><input id="tgScore" type="number" min="0" max="100" value="${cur.teacher_score == null ? '' : cur.teacher_score}"></div>
            <div><label>教师评语</label><input id="tgComment" value="${esc17(cur.teacher_comment || '')}" placeholder="如：调查扎实，现金流分析可再细化"></div>
          </div>
          <div class="pk-actions"><button class="btn primary" id="tgGrade">提交评分并同步任务总分</button><span id="tgMsg" class="qi-ok"></span></div>
        </div>
      </div>`;
    $17all('.pk-teacher-item', body).forEach((it) => { it.onclick = () => { PK.teacherId = Number(it.dataset.id); renderTeacherPractical(view); }; });
    $17('#tgGrade', body).onclick = async () => {
      const score = $17('#tgScore', body).value;
      const comment = $17('#tgComment', body).value;
      if (score === '' || Number(score) < 0 || Number(score) > 100) return toast('请输入 0-100 的评分', 'err');
      try {
        const r = await api('/v17/practical/grade', { method: 'POST', body: { report_id: cur.id, teacher_score: Number(score), teacher_comment: comment } });
        $17('#tgMsg', body).textContent = '已提交，任务总分 ' + r.task_score;
        toast('评分成功，已同步任务成绩');
        renderTeacherPractical(view);
      } catch (e) { toast(e.message, 'err'); }
    };
  }

  /* ============================================================ 题库批量导入 + 测验关联 */
  PAGES.qimport = async (view) => {
    await ensureMe();
    if (!isTeacher()) { view.innerHTML = '<div class="alert bad">该功能仅教师/管理员可用。</div>'; return; }
    view.innerHTML = `
      <div class="page-head"><div><h1>📥 题库批量导入与测验关联</h1>
      <div class="sub">下载 CSV 模板，用 Excel 编辑后另存为「CSV UTF-8」即可批量导题；并可把测验关联到实训任务步骤，学生及格后自动回写成绩。</div></div></div>
      <div class="pk-group">
        <h4>第一步：下载模板并选择 CSV 文件</h4>
        <p><a class="btn primary" href="/api/v17/quiz/template.csv" download>⬇ 下载 CSV 导入模板（含示例）</a>
           <span class="meta" style="margin-left:10px">选项用竖线 | 分隔；判断题答案填 正确/错误 或 T/F；code 留空自动按题干生成幂等编码</span></p>
        <div class="qi-drop" id="qiDrop">点击选择或拖入 CSV 文件（UTF-8 编码）<input type="file" id="qiFile" accept=".csv,text/csv" style="display:none"></div>
        <div id="qiPreview"></div>
        <div class="pk-actions"><button class="btn primary" id="qiDo" disabled>确认导入</button><span id="qiMsg"></span></div>
      </div>
      <div class="pk-group">
        <h4>第二步：把测验关联到实训任务步骤（及格自动回写）</h4>
        <div class="pk-grid" style="grid-template-columns:1fr 1fr 1fr 130px auto">
          <div><label>选择测验</label><select id="mpQuiz"></select></div>
          <div><label>关联任务</label><select id="mpTask"></select></div>
          <div><label>关联步骤</label><select id="mpStep"></select></div>
          <div><label>及格分</label><input id="mpPass" type="number" value="60"></div>
          <div style="align-self:end"><button class="btn primary" id="mpSave">保存关联</button></div>
        </div>
        <div id="mpList" style="margin-top:12px"></div>
      </div>`;

    // ---- CSV 导入
    let parsedRows = [];
    const fileInput = $17('#qiFile', view);
    $17('#qiDrop', view).onclick = () => fileInput.click();
    fileInput.onchange = () => { const f = fileInput.files[0]; if (f) readCsv(f); };
    ['dragover', 'dragenter'].forEach((ev) => $17('#qiDrop', view).addEventListener(ev, (e) => e.preventDefault()));
    $17('#qiDrop', view).addEventListener('drop', (e) => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) readCsv(f); });

    function readCsv(file) {
      const reader = new FileReader();
      reader.onload = () => {
        const matrix = parseCSV(String(reader.result || ''));
        if (matrix.length < 2) { $17('#qiMsg', view).innerHTML = '<span class="qi-err">未解析到数据行，请确认是 UTF-8 CSV 且含表头。</span>'; return; }
        const head = matrix[0].map((h) => h.trim().toLowerCase());
        const idx = (names) => head.findIndex((h) => names.includes(h));
        const cMap = {
          code: idx(['code', '编码', '题目编码']), type: idx(['type', '题型']),
          stem: idx(['stem', '题干', '题目']), options: idx(['options', '选项']),
          answer: idx(['answer', '答案', '标准答案']), score: idx(['score', '分值', '分数']),
          tags: idx(['tags', '标签', '分类'])
        };
        if (cMap.stem < 0 || cMap.type < 0 || cMap.answer < 0) {
          $17('#qiMsg', view).innerHTML = '<span class="qi-err">表头缺少必需列：type/stem/answer（题型/题干/答案）。</span>'; return;
        }
        parsedRows = matrix.slice(1).filter((r) => r.some((x) => String(x).trim())).map((r) => {
          const get = (k) => (cMap[k] >= 0 ? (r[cMap[k]] || '').trim() : '');
          return { code: get('code'), type: get('type'), stem: get('stem'), options: get('options'), answer: get('answer'), score: get('score') || 5, tags: get('tags') || '批量导入' };
        });
        const pv = $17('#qiPreview', view);
        pv.innerHTML = `<div class="meta" style="margin:8px 0">解析到 <b>${parsedRows.length}</b> 行，预览前 8 行：</div>
          <div class="qi-preview"><table><thead><tr><th>题型</th><th>题干</th><th>选项</th><th>答案</th><th>分值</th></tr></thead><tbody>` +
          parsedRows.slice(0, 8).map((r) => `<tr><td>${esc17(r.type)}</td><td>${esc17(r.stem)}</td><td>${esc17(r.options)}</td><td>${esc17(r.answer)}</td><td>${esc17(r.score)}</td></tr>`).join('') +
          '</tbody></table></div>';
        $17('#qiDo', view).disabled = false;
        $17('#qiMsg', view).innerHTML = '';
      };
      reader.readAsText(file, 'UTF-8');
    }
    $17('#qiDo', view).onclick = async () => {
      if (!parsedRows.length) return;
      const btn = $17('#qiDo', view); btn.disabled = true; btn.textContent = '导入中…';
      try {
        const r = await api('/v17/quiz/questions/import', { method: 'POST', body: { rows: parsedRows } });
        $17('#qiMsg', view).innerHTML = `<span class="qi-ok">✅ 新增 ${r.added} 题，跳过重复 ${r.skipped} 题，错误 ${r.error_count} 行。</span>` +
          (r.errors.length ? `<div class="qi-err" style="margin-top:6px">` + r.errors.map((e) => `第${e.row}行：${esc17(e.msg)}`).join('<br>') + '</div>' : '');
        btn.textContent = '确认导入'; btn.disabled = false;
      } catch (e) { $17('#qiMsg', view).innerHTML = '<span class="qi-err">' + esc17(e.message) + '</span>'; btn.disabled = false; btn.textContent = '确认导入'; }
    };

    // ---- 测验关联
    const [quizzes, tasks, maps] = await Promise.all([
      api('/quiz/list'), api('/tasks'), api('/v17/quiz/map')
    ]);
    const qSel = $17('#mpQuiz', view), tSel = $17('#mpTask', view), sSel = $17('#mpStep', view);
    qSel.innerHTML = (quizzes.items || []).map((q) => `<option value="${q.id}">${esc17(q.title)}（${q.qcount || 0}题）</option>`).join('') || '<option value="">暂无测验，请先在班级测验中创建</option>';
    tSel.innerHTML = (tasks.items || []).map((t) => `<option value="${esc17(t.code)}">${esc17(t.code)} ${esc17(t.name)}</option>`).join('');
    const fillSteps = () => {
      const t = (tasks.items || []).find((x) => x.code === tSel.value);
      let steps = [];
      try { steps = t ? JSON.parse(t.steps || '[]') : []; } catch (e) { steps = []; }
      sSel.innerHTML = steps.map((s) => `<option value="${esc17(s.code)}">${esc17(s.code)} ${esc17(s.title)}</option>`).join('');
    };
    tSel.onchange = fillSteps; fillSteps();
    $17('#mpSave', view).onclick = async () => {
      if (!qSel.value) return toast('请先选择测验（没有测验请先到班级测验创建）', 'err');
      try {
        await api('/v17/quiz/map', { method: 'POST', body: { quiz_id: Number(qSel.value), task_code: tSel.value, step_code: sSel.value, need_pass: Number($17('#mpPass', view).value || 60) } });
        toast('关联已保存，学生及格后自动回写');
        loadMaps();
      } catch (e) { toast(e.message, 'err'); }
    };
    async function loadMaps() {
      const m = await api('/v17/quiz/map');
      $17('#mpList', view).innerHTML = m.items.length ? `<div class="qi-preview"><table><thead><tr><th>测验</th><th>任务</th><th>步骤</th><th>及格分</th></tr></thead><tbody>` +
        m.items.map((x) => `<tr><td>${esc17(x.quiz_title || x.quiz_id)}</td><td>${esc17(x.task_code)}</td><td>${esc17(x.step_code)}</td><td>${x.need_pass}</td></tr>`).join('') +
        '</tbody></table></div>' : '<div class="meta">尚未配置任何测验关联。</div>';
    }
    loadMaps();
  };

  function parseCSV(text) {
    if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);
    const rows = []; let row = [], cur = '', q = false;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (q) {
        if (c === '"') { if (text[i + 1] === '"') { cur += '"'; i++; } else q = false; }
        else cur += c;
      } else if (c === '"') q = true;
      else if (c === ',') { row.push(cur); cur = ''; }
      else if (c === '\n') { row.push(cur); rows.push(row); row = []; cur = ''; }
      else if (c !== '\r') cur += c;
    }
    if (cur !== '' || row.length) { row.push(cur); rows.push(row); }
    return rows.filter((r) => r.some((x) => String(x).trim() !== ''));
  }
})();
