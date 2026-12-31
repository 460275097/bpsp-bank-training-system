/* ============================================================
 * BPSP v2.5 多机同步 + 教学强管控 前端
 * 学生：登录页激活向导 / 我的同步·作业·统一考试 / 营业锁定提示 / 离线自动补报
 * 教师·管理员：多机管控中心（总览强控 / 批量建号 / 设备到达 / 统一考试 / 布置通知 / 汇聚成绩册）
 * 依赖 app.js 全局：api toast $ $$ S PAGES NAV ROUTE_TITLES buildNav go openModal
 * ============================================================ */
(function () {
  'use strict';
  if (window.__BPSP_SYNC_V25__) return;
  window.__BPSP_SYNC_V25__ = true;

  const E = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const FT = (s) => (s ? String(s).replace('T', ' ').slice(0, 16) : '—');
  const KINDS = { TASK: '实训任务', LEARN: '学习内容', QUIZ: '测验', SCENARIO: '情景实训', PACK: '开课包', NOTICE: '课堂通知' };
  const KIND_ICON = { TASK: '✓', LEARN: '📚', QUIZ: '🎯', SCENARIO: '🎭', PACK: '📦', NOTICE: '📢' };
  const DAY_CN = { OPEN: '营业中', CLOSED: '未开门 / 已关门', CLOSED_DAYEND: '已日终结账' };

  const S25 = {
    state: null,
    stuTab: 'assign',
    adminTab: 'overview',
    adminClass: 'ALL',
    classes: [],
    papers: [],
    examSid: null,
    examAnswers: {},
    examTimer: null,
    examTick: 0,
    examSaveTimer: null,
  };

  const CSS = `
.s25-wrap{display:flex;flex-direction:column;gap:14px}
.s25-hero{background:linear-gradient(135deg,#1e3a8a,#2563eb);color:#fff;border-radius:16px;padding:18px 22px}
.s25-hero h2{margin:0 0 6px;font-size:19px}
.s25-hero p{margin:0;font-size:13px;line-height:1.8;opacity:.92}
.s25-tabs{display:flex;gap:8px;flex-wrap:wrap;background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:8px}
.s25-tab{padding:8px 15px;border-radius:9px;cursor:pointer;font-size:13.5px;color:#475569;border:1px solid transparent;background:transparent;white-space:nowrap}
.s25-tab:hover{background:#eff6ff;color:#1d4ed8}
.s25-tab.on{background:#2563eb;color:#fff;font-weight:700}
.s25-card{background:#fff;border:1px solid #e5e7eb;border-radius:14px;padding:16px 18px}
.s25-card h3{margin:0 0 12px;font-size:15.5px;color:#1e3a8a;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.s25-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:11px}
.s25-stat{background:#f8fafc;border:1px solid #eef2f7;border-radius:12px;padding:12px 14px}
.s25-stat .lab{font-size:12px;color:#64748b}
.s25-stat .val{font-size:23px;font-weight:800;color:#1d4ed8;margin-top:3px}
.s25-stat .val small{font-size:12px;color:#94a3b8;font-weight:500;margin-left:3px}
.s25-code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:30px;font-weight:800;letter-spacing:5px;color:#1d4ed8;background:#eff6ff;border:1.5px dashed #93c5fd;border-radius:12px;padding:10px 18px;display:inline-block}
.s25-row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.s25-field{display:flex;flex-direction:column;gap:4px}
.s25-field label{font-size:12px;color:#475569;font-weight:600}
.s25-field input,.s25-field select,.s25-field textarea{padding:8px 10px;border:1px solid #d1d5db;border-radius:8px;font-size:13.5px;font-family:inherit;box-sizing:border-box}
.s25-field textarea{min-height:96px;resize:vertical}
.s25-table{width:100%;border-collapse:collapse;font-size:12.8px;background:#fff}
.s25-table th,.s25-table td{border-bottom:1px solid #eef2f7;padding:8px 10px;text-align:left;vertical-align:top}
.s25-table th{background:#f8fafc;color:#475569;font-weight:700;white-space:nowrap}
.s25-table tr:hover td{background:#f8fbff}
.s25-badge{font-size:11.5px;padding:2px 9px;border-radius:999px;font-weight:700;white-space:nowrap;display:inline-block}
.b-green{background:#dcfce7;color:#166534}.b-gray{background:#e5e7eb;color:#475569}.b-red{background:#fee2e2;color:#991b1b}
.b-blue{background:#dbeafe;color:#1e40af}.b-amber{background:#fef3c7;color:#92400e}.b-purple{background:#ede9fe;color:#5b21b6}
.s25-btn{padding:7px 14px;border-radius:8px;border:1px solid #2563eb;background:#2563eb;color:#fff;font-size:13px;cursor:pointer}
.s25-btn:hover{background:#1d4ed8}
.s25-btn.ghost{background:#fff;color:#2563eb}
.s25-btn.gray{background:#e2e8f0;border-color:#e2e8f0;color:#1e293b}
.s25-btn.danger{background:#dc2626;border-color:#dc2626}
.s25-btn.warn{background:#f59e0b;border-color:#f59e0b}
.s25-btn.sm{padding:4px 10px;font-size:12px}
.s25-btn:disabled{opacity:.55;cursor:not-allowed}
.s25-empty{border:1px dashed #cbd5e1;border-radius:12px;padding:30px;text-align:center;color:#94a3b8;font-size:13.5px;background:#fff}
.s25-mut{color:#94a3b8;font-size:12px}
.s25-ok{color:#166534}.s25-err{color:#991b1b}
#s25DayBar{margin:0 0 10px;border-radius:11px;overflow:hidden;display:none}
#s25DayBar .inner{display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:10px 16px;color:#fff;font-size:13.5px;font-weight:600}
#s25DayBar .inner span{margin-left:auto;font-weight:500;opacity:.9}
.s25-hub-head{display:flex;gap:14px;flex-wrap:wrap;align-items:center}
.s25-pill{display:inline-flex;align-items:center;gap:6px;font-size:12.5px;padding:5px 12px;border-radius:999px;font-weight:600}
.s25-dot{width:8px;height:8px;border-radius:50%;display:inline-block}
.s25-assign{background:#fff;border:1px solid #e5e7eb;border-left:4px solid #2563eb;border-radius:11px;padding:12px 15px;margin-bottom:10px}
.s25-assign.done{opacity:.62;border-left-color:#16a34a}
.s25-assign .t{font-size:14.5px;font-weight:700;color:#111827;margin:3px 0}
.s25-assign .m{font-size:12.5px;color:#64748b;line-height:1.7}
.s25-exam-card{background:linear-gradient(135deg,#fff7ed,#fef3c7);border:1.5px solid #f59e0b;border-radius:13px;padding:14px 18px;margin-bottom:10px;display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.s25-exam-card .tt{font-size:15px;font-weight:800;color:#92400e}
.s25-timer{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:22px;font-weight:800;color:#b45309}
.s25-login{margin-top:16px;border-top:1px dashed #cbd5e1;padding-top:14px}
.s25-login summary{cursor:pointer;font-size:13.5px;font-weight:700;color:#1d4ed8;outline:none}
.s25-login .box{margin-top:12px;display:flex;flex-direction:column;gap:10px}
.s25-login input{padding:9px 11px;border:1px solid #d1d5db;border-radius:9px;font-size:13.5px;box-sizing:border-box;width:100%}
.s25-login .grid2{display:grid;grid-template-columns:1fr 1fr;gap:9px}
.s25-exam-mask{position:fixed;inset:0;background:rgba(15,23,42,.55);z-index:10000;display:flex;align-items:center;justify-content:center;padding:24px}
.s25-exam-box{background:#f8fafc;border-radius:18px;width:min(880px,100%);max-height:92vh;display:flex;flex-direction:column;overflow:hidden}
.s25-exam-top{background:#1e3a8a;color:#fff;padding:14px 22px;display:flex;align-items:center;gap:16px;flex-wrap:wrap}
.s25-exam-top .ttl{font-size:16px;font-weight:800}
.s25-exam-body{padding:20px 24px;overflow:auto;flex:1}
.s25-q{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:14px 16px;margin-bottom:13px}
.s25-q .stem{font-size:14.5px;font-weight:700;color:#111827;margin-bottom:10px;line-height:1.7}
.s25-q .opt{display:flex;gap:9px;align-items:flex-start;padding:8px 10px;border:1px solid #eef2f7;border-radius:9px;margin-bottom:7px;cursor:pointer;font-size:13.5px;line-height:1.6}
.s25-q .opt:hover{background:#eff6ff;border-color:#bfdbfe}
.s25-exam-foot{padding:13px 22px;border-top:1px solid #e5e7eb;background:#fff;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.s25-kv{display:grid;grid-template-columns:130px 1fr;gap:6px 12px;font-size:13px;margin:6px 0}
.s25-kv .k{color:#64748b;text-align:right}
.s25-result-score{font-size:40px;font-weight:900;color:#16a34a}
@media(max-width:720px){.s25-login .grid2{grid-template-columns:1fr}.s25-kv{grid-template-columns:1fr}.s25-kv .k{text-align:left}}
`;
  const styleEl = document.createElement('style');
  styleEl.textContent = CSS;
  document.head.appendChild(styleEl);

  const todayStr = () => {
    const d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  };
  const remainText = (sec) => {
    if (sec == null) return '—';
    sec = Math.max(0, sec | 0);
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return (h ? String(h).padStart(2, '0') + ':' : '') + String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0');
  };
  const copyText = async (txt, btn) => {
    let ok = false;
    try { await navigator.clipboard.writeText(txt); ok = true; } catch (e) {
      try {
        const ta = document.createElement('textarea');
        ta.value = txt; ta.style.position = 'fixed'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select();
        ok = document.execCommand('copy'); ta.remove();
      } catch (e2) { ok = false; }
    }
    if (btn) { const old = btn.textContent; btn.textContent = ok ? '已复制 ✓' : '复制失败，请手动选择'; setTimeout(() => { btn.textContent = old; }, 1600); }
    else toast(ok ? '已复制' : '复制失败，请手动复制', ok ? 'ok' : 'err');
  };
  const dayBadge = (st) => {
    if (!st) return '<span class="s25-badge b-gray">未知</span>';
    const map = { OPEN: 'b-green', CLOSED: 'b-red', CLOSED_DAYEND: 'b-amber' };
    return `<span class="s25-badge ${map[st.status] || 'b-gray'}">${E(DAY_CN[st.status] || st.status || '未知')}</span>`;
  };

  /* ============================================================ 全局学生轮询 + 营业锁定条 */
  function ensureDayBar() {
    let bar = document.getElementById('s25DayBar');
    if (!bar) {
      bar = document.createElement('div');
      bar.id = 's25DayBar';
      const mw = document.getElementById('mainWrap');
      if (mw) mw.insertBefore(bar, mw.firstChild);
    }
    return bar;
  }
  function renderDayBar(st) {
    const bar = ensureDayBar();
    if (!bar) return;
    const d = st && st.center_day;
    if (!d || !d.status || d.status === 'OPEN') { bar.style.display = 'none'; bar.innerHTML = ''; return; }
    const cfg = {
      CLOSED: ['⛔ 教师已关门（或尚未开门）：柜面存/取/转等交易暂时不能办理；学习中心、成绩与已下发作业仍可查看。', '#b91c1c'],
      CLOSED_DAYEND: ['🔒 教师已日终结账：今日柜面交易已锁定，等待下一次开门。', '#9a3412'],
    }[d.status] || ['当前柜面业务已被教师锁定。', '#b91c1c'];
    bar.style.display = 'block';
    bar.innerHTML = `<div class="inner" style="background:${cfg[1]}"><span>${cfg[0]}</span><span>营业日 ${E(d.business_date || '')} · 状态以教师端为准</span></div>`;
  }
  async function pollState() {
    if (typeof S === 'undefined' || !S || !S.me) return null;
    const role = String(S.me.role || '').toUpperCase();
    if (role === 'TEACHER' || role === 'ADMIN') return null;
    try {
      const st = await api('/sync/local/state');
      S25.state = st;
      renderDayBar(st);
      document.dispatchEvent(new CustomEvent('s25state', { detail: st }));
      return st;
    } catch (e) { return null; }
  }
  setInterval(pollState, 5000);
  // 学生中心“进行中考试”卡片上的倒计时每秒走动；到点触发一次状态刷新（本地代理会强制收卷）
  setInterval(() => {
    document.querySelectorAll('[data-cardtimer]').forEach((el) => {
      let sec = parseInt(el.dataset.sec || '0', 10) - 1;
      el.dataset.sec = String(sec);
      el.textContent = sec <= 0 ? '已到点' : remainText(sec);
      if (sec === 0) pollState();
    });
  }, 1000);

  /* ============================================================ 登录页：学生机首次激活向导（免登录） */
  async function bootLoginWizard() {
    const card = document.querySelector('#login .login-card');
    if (!card || document.getElementById('s25LoginBox')) return;
    let st = null;
    try { st = await api('/sync/local/state'); } catch (e) { return; }
    if (!st || st.mode !== 'student') return;
    const wrap = document.createElement('div');
    wrap.className = 's25-login';
    wrap.id = 's25LoginBox';
    card.appendChild(wrap);
    renderLoginBox(wrap, st);
  }
  function loginFormHtml(st) {
    const cfg = st || {};
    return `
      <div class="box">
        <div class="s25-field"><label>教师中心地址（教师机 EXE 或学校服务器网页地址，形如 http://192.168.1.10:8780）</label>
          <input id="s25ActUrl" placeholder="http://教师机局域网IP:8780" value="${E(cfg.center_url || '')}"></div>
        <div class="grid2">
          <div class="s25-field"><label>班级激活码（教师管控中心首页可查）</label>
            <input id="s25ActCode" placeholder="8 位激活码" value="${E(cfg.class_code || '')}"></div>
          <div class="s25-field"><label>本机名称（可选，如 机房-01）</label>
            <input id="s25ActDev" placeholder="留空则使用本机 IP"></div>
        </div>
        <div class="grid2">
          <div class="s25-field"><label>学号 / 姓名账号（教师批量建号的账号）</label>
            <input id="s25ActUser" placeholder="如 2026001 或 张三" value="${E(cfg.username || '')}"></div>
          <div class="s25-field"><label>密码（初始密码 12345678）</label>
            <input id="s25ActPw" type="text" value="12345678"></div>
        </div>
        <div class="row" style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
          <button class="s25-btn" id="s25ActBtn">激活并创建本机账号</button>
          <span id="s25ActMsg" class="s25-mut"></span>
        </div>
        <div class="s25-mut">激活成功后，本机会自动创建同名登录账号，随后用该账号和密码登录即可；断网时仍可做题，联网后自动汇总。</div>
      </div>`;
  }
  function renderLoginBox(wrap, st) {
    if (st && st.configured) {
      wrap.innerHTML = `<details open><summary>🔄 多机同步：本机已连接教师中心（点击可重新配置）</summary>
        <div class="box" style="margin-top:10px">
          <div class="s25-pill b-green"><span class="s25-dot" style="background:#16a34a"></span>已配置 · ${E(st.center_url || '')} · 账号 ${E(st.real_name || st.username || '')}（尾号 ${E(st.token_tail || '')}）</div>
          <details><summary class="s25-mut" style="cursor:pointer">重新填写中心地址 / 激活码</summary>${loginFormHtml(st)}</details>
        </div></details>`;
    } else {
      wrap.innerHTML = `<details open><summary>🔄 学生机首次使用：填写教师中心信息进行激活（仅需一次）</summary>${loginFormHtml(st)}</details>`;
    }
    const btn = wrap.querySelector('#s25ActBtn');
    if (btn) btn.onclick = () => doActivate(wrap);
  }
  async function doActivate(wrap) {
    const msg = wrap.querySelector('#s25ActMsg');
    const payload = {
      center_url: wrap.querySelector('#s25ActUrl').value.trim(),
      class_code: wrap.querySelector('#s25ActCode').value.trim(),
      username: wrap.querySelector('#s25ActUser').value.trim(),
      password: wrap.querySelector('#s25ActPw').value,
      device_name: wrap.querySelector('#s25ActDev').value.trim(),
    };
    if (!payload.center_url || !payload.class_code || !payload.username) {
      msg.className = 's25-err'; msg.textContent = '请完整填写中心地址、激活码和学号/姓名账号'; return;
    }
    const btn = wrap.querySelector('#s25ActBtn');
    btn.disabled = true; msg.className = 's25-mut'; msg.textContent = '正在连接教师中心并创建本机账号…';
    try {
      const r = await api('/sync/local/activate', { method: 'POST', body: payload });
      msg.className = 's25-ok';
      msg.innerHTML = `✅ 激活成功！本机账号 <b>${E(r.local_username || payload.username)}</b> 已创建，请用该账号和密码 <b>${E(r.local_password || payload.password)}</b> 登录。`;
      const u = document.getElementById('username'), p = document.getElementById('password');
      if (u) { u.value = r.local_username || payload.username; u.focus(); }
      if (p) p.value = r.local_password || payload.password;
      toast('激活成功，请登录');
      try { const st = await api('/sync/local/state'); renderLoginBox(wrap, st); } catch (e) {}
    } catch (e) {
      msg.className = 's25-err'; msg.textContent = '激活失败：' + e.message;
      btn.disabled = false;
    }
  }
  bootLoginWizard();

  /* ============================================================ 学生页：我的同步·作业·考试 */
  PAGES.synchub = async function (view) {
    view.innerHTML = `
      <div class="s25-wrap">
        <div class="s25-card">
          <div class="s25-hub-head">
            <div style="font-size:16px;font-weight:800;color:#1e3a8a">🔄 我的多机同步中心</div>
            <span id="s25HubPill"></span>
            <span style="flex:1"></span>
            <button class="s25-btn ghost sm" id="s25SyncNow">立即同步</button>
            <button class="s25-btn gray sm" id="s25Reconfig">同步设置</button>
          </div>
          <div id="s25HubMeta" class="s25-mut" style="margin-top:9px"></div>
        </div>
        <div id="s25HubDay"></div>
        <div id="s25HubExams"></div>
        <div class="s25-tabs">
          <button class="s25-tab on" data-stutab="assign">📋 教师布置 / 作业</button>
          <button class="s25-tab" data-stutab="grades">⭐ 我的成绩与批阅</button>
          <button class="s25-tab" data-stutab="about">ℹ️ 同步与离线说明</button>
        </div>
        <div id="s25StuTab"></div>
      </div>`;
    view.querySelectorAll('[data-stutab]').forEach((b) => b.onclick = () => {
      S25.stuTab = b.dataset.stutab;
      view.querySelectorAll('[data-stutab]').forEach((x) => x.classList.toggle('on', x === b));
      loadStuTab();
    });
    view.querySelector('#s25SyncNow').onclick = async (e) => {
      e.target.disabled = true; e.target.textContent = '同步中…';
      try { const r = await api('/sync/local/sync-now', { method: 'POST', body: {} }); toast('同步完成：上报 ' + (r.pushed != null ? r.pushed : '—') + ' 条，接收 ' + (r.pulled != null ? r.pulled : '—') + ' 条'); }
      catch (err) { toast('同步失败：' + err.message, 'err'); }
      e.target.disabled = false; e.target.textContent = '立即同步';
      pollState(); loadStuTab();
    };
    view.querySelector('#s25Reconfig').onclick = () => openStuConfig();
    document.addEventListener('s25state', onStuState);
    await pollState();
    renderHubHead(); renderHubDay(); renderHubExams();
    loadStuTab();
  };

  function onStuState(ev) {
    if (typeof S === 'undefined' || !S || S.route !== 'synchub') return;
    S25.state = ev.detail;
    renderHubHead(); renderHubDay(); renderHubExams();
  }
  function renderHubHead() {
    const pill = document.getElementById('s25HubPill');
    const meta = document.getElementById('s25HubMeta');
    if (!pill || !meta) return;
    const st = S25.state;
    if (!st) { pill.innerHTML = '<span class="s25-pill b-gray">状态读取中…</span>'; meta.textContent = ''; return; }
    if (!st.configured) {
      pill.innerHTML = '<span class="s25-pill b-amber"><span class="s25-dot" style="background:#f59e0b"></span>尚未连接教师中心</span>';
      meta.innerHTML = '请点击右上角“同步设置”，填写教师中心地址、激活码与本人账号完成激活；未激活前也可以先在本机做题，激活后会自动汇总。';
      return;
    }
    const err = st.last_error;
    pill.innerHTML = err
      ? '<span class="s25-pill b-red"><span class="s25-dot" style="background:#dc2626"></span>暂时连不上中心（离线可做题，恢复后自动补报）</span>'
      : '<span class="s25-pill b-green"><span class="s25-dot" style="background:#16a34a"></span>已连接教师中心 · 自动同步中</span>';
    meta.innerHTML = `中心：${E(st.center_url)} ｜ 账号：${E(st.real_name || st.username)} ｜ 待上报 <b>${st.pending_outbox || 0}</b> 条 ｜ 上次同步：${E(FT(st.last_sync))}${err ? ' ｜ <span class="s25-err">最近错误：' + E(err) + '</span>' : ''}`;
  }
  function renderHubDay() {
    const host = document.getElementById('s25HubDay');
    if (!host) return;
    const d = S25.state && S25.state.center_day;
    if (!d) { host.innerHTML = '<div class="s25-card"><span class="s25-mut">尚未收到教师端营业状态；教师在“多机管控中心”开门后，这里与柜面交易将同步放行。</span></div>'; return; }
    const open = d.status === 'OPEN';
    host.innerHTML = `<div class="s25-card" style="border-left:5px solid ${open ? '#16a34a' : '#dc2626'}">
      <div class="s25-row"><b style="font-size:15px">网点营业状态：</b>${dayBadge(d)}
      <span class="s25-mut">营业日 ${E(d.business_date || '')}</span></div>
      <div class="s25-mut" style="margin-top:7px">${open ? '当前可以正常办理柜面业务；教师关门或日终后，本机会在数秒内锁定存/取/转等交易。' : '柜面交易已被教师锁定，如有疑问请联系老师；可继续查看学习内容、已下发作业与成绩。'}</div>
    </div>`;
  }
  function renderHubExams() {
    const host = document.getElementById('s25HubExams');
    if (!host) return;
    const exams = (S25.state && S25.state.active_exams) || [];
    if (!exams.length) { host.innerHTML = ''; return; }
    host.innerHTML = exams.map((x) => `
      <div class="s25-exam-card">
        <div style="flex:1;min-width:200px">
          <div class="ttl">📝 统一考试：${E(x.title)}</div>
          <div class="s25-mut" style="margin-top:3px">时长 ${x.duration_min} 分钟 · 到点自动交卷 · 教师也可立即收卷</div>
        </div>
        <div class="s25-timer" data-cardtimer="${E(x.session_id)}" data-sec="${x.remain_sec == null ? 0 : x.remain_sec}">${remainText(x.remain_sec)}</div>
        <button class="s25-btn warn" data-openexam="${E(x.session_id)}">进入考试</button>
      </div>`).join('');
    host.querySelectorAll('[data-openexam]').forEach((b) => b.onclick = () => openExam(b.dataset.openexam));
  }

  async function loadStuTab() {
    const host = document.getElementById('s25StuTab');
    if (!host) return;
    if (S25.stuTab === 'assign') return loadAssignments(host);
    if (S25.stuTab === 'grades') return loadMyGrades(host);
    host.innerHTML = `
      <div class="s25-card">
        <h3>ℹ️ 多机同步与离线使用说明</h3>
        <div class="s25-kv"><div class="k">运行模式</div><div class="v">学生机独立 EXE + 本地数据库（可完全离线做题），联网时每 5 秒自动与教师中心收发数据。</div></div>
        <div class="s25-kv"><div class="k">数据隔离</div><div class="v">每台学生机使用自己的本地库与本人登录账号，同学之间互不影响；成果按账号加密上报、汇聚到教师端。</div></div>
        <div class="s25-kv"><div class="k">离线能做什么</div><div class="v">已下发的作业、学习、情景、统一考试都可在断网时继续；考试按教师设定的截止时间在本机计时，到点即使断网也会强制交卷并本地判分。</div></div>
        <div class="s25-kv"><div class="k">恢复联网后</div><div class="v">积压成果自动补报，教师的关门/开门、新作业、考试、批阅自动补接收；命令按版本顺序应用，旧状态不会覆盖新状态。</div></div>
        <div class="s25-kv"><div class="k">营业强控</div><div class="v">教师关门或日终后，本机下一笔柜面交易即被系统硬拦截，不只是界面提示。</div></div>
        <div class="s25-kv"><div class="k">当前版本</div><div class="v">BPSP v2.5.0 多机同步版</div></div>
      </div>`;
  }
  async function loadAssignments(host) {
    host.innerHTML = '<div class="s25-empty">加载中…</div>';
    let items = [];
    try { const r = await api('/sync/local/assignments?kind=ALL'); items = r.items || []; }
    catch (e) { host.innerHTML = `<div class="s25-empty s25-err">加载失败：${E(e.message)}</div>`; return; }
    if (!items.length) { host.innerHTML = '<div class="s25-empty">教师还没有下发作业或通知。<br>教师在“多机管控中心 → 布置与通知”发布后，会在联网数秒内出现在这里。</div>'; return; }
    host.innerHTML = items.map((a) => {
      const p = a.payload_obj || {};
      const req = a.requirement || p.requirement || p.content || '';
      const due = a.due_at || p.due_at || '';
      return `<div class="s25-assign ${a.done ? 'done' : ''}">
        <div class="s25-row">
          <span class="s25-badge b-blue">${KIND_ICON[a.kind] || '📌'} ${E(KINDS[a.kind] || a.kind)}</span>
          ${a.ref_code ? `<span class="s25-badge b-purple">关联 ${E(a.ref_code)}</span>` : ''}
          ${due ? `<span class="s25-mut">截止：${E(FT(due))}</span>` : ''}
          <span style="flex:1"></span>
          ${a.done ? '<span class="s25-badge b-green">已完成 ✓</span>' : `<button class="s25-btn sm" data-done="${a.id}">标记已完成</button>`}
        </div>
        <div class="t">${E(a.title || '（无标题）')}</div>
        ${req ? `<div class="m">${E(req).replace(/\n/g, '<br>')}</div>` : ''}
        ${a.teacher_comment ? `<div class="m" style="color:#166534">教师批阅：${E(a.teacher_comment)}${a.local_score != null ? '（' + E(a.local_score) + ' 分）' : ''}</div>` : ''}
        <div class="s25-mut" style="margin-top:5px">接收于 ${E(FT(a.received_at))}</div>
      </div>`;
    }).join('');
    host.querySelectorAll('[data-done]').forEach((b) => b.onclick = async () => {
      b.disabled = true;
      try { await api(`/sync/local/assignments/${b.dataset.done}/done`, { method: 'POST', body: {} }); toast('已标记完成并上报教师'); loadAssignments(host); }
      catch (e) { toast(e.message, 'err'); b.disabled = false; }
    });
  }
  async function loadMyGrades(host) {
    host.innerHTML = '<div class="s25-empty">加载中…</div>';
    let items = [];
    try { const r = await api('/sync/local/grades'); items = r.items || []; }
    catch (e) { host.innerHTML = `<div class="s25-empty s25-err">加载失败：${E(e.message)}</div>`; return; }
    if (!items.length) { host.innerHTML = '<div class="s25-empty">暂无教师批阅回写。<br>教师在汇聚成绩册中批阅/调分后，会自动下发到这里。</div>'; return; }
    host.innerHTML = `<div class="s25-card" style="padding:0;overflow:hidden"><table class="s25-table">
      <thead><tr><th>项目</th><th>分数</th><th>教师评语</th><th>批阅教师</th><th>时间</th></tr></thead><tbody>
      ${items.map((g) => `<tr>
        <td><b>${E(g.title || g.record_key || '批阅')}</b></td>
        <td><b style="color:#1d4ed8;font-size:15px">${g.score == null ? '—' : E(g.score)}</b></td>
        <td>${E(g.comment || '')}</td><td>${E(g.graded_by || '')}</td><td class="s25-mut">${E(FT(g.created_at))}</td>
      </tr>`).join('')}
      </tbody></table></div>`;
  }
  function openStuConfig() {
    const st = S25.state || {};
    openModal('同步设置（学生机）', loginFormHtml(st),
      '<button class="s25-btn gray" data-close>关闭</button><button class="s25-btn" id="s25CfgSave">保存并重新激活</button>',
      (host, close) => {
        const innerAct = host.querySelector('#s25ActBtn');
        if (innerAct) innerAct.style.display = 'none';
        host.querySelector('#s25CfgSave').onclick = async () => {
          const msg = host.querySelector('#s25ActMsg');
          const payload = {
            center_url: host.querySelector('#s25ActUrl').value.trim(),
            class_code: host.querySelector('#s25ActCode').value.trim(),
            username: host.querySelector('#s25ActUser').value.trim(),
            password: host.querySelector('#s25ActPw').value,
            device_name: host.querySelector('#s25ActDev').value.trim(),
          };
          try {
            const r = await api('/sync/local/activate', { method: 'POST', body: payload });
            toast('已保存并激活，本机账号：' + (r.local_username || payload.username));
            close(); pollState();
          } catch (e) { msg.className = 's25-err'; msg.textContent = '保存失败：' + e.message; }
        };
      });
  }

  /* ---------------- 统一考试器 ---------------- */
  function ensureExamOverlay() {
    let ov = document.getElementById('s25ExamOverlay');
    if (!ov) {
      ov = document.createElement('div');
      ov.id = 's25ExamOverlay';
      ov.className = 's25-exam-mask';
      ov.style.display = 'none';
      document.body.appendChild(ov);
    }
    return ov;
  }
  async function openExam(sid) {
    S25.examSid = sid;
    S25.examAnswers = {};
    const ov = ensureExamOverlay();
    ov.style.display = 'flex';
    await refreshExam(true);
    clearInterval(S25.examTimer);
    S25.examTick = 0;
    S25.examTimer = setInterval(examTick, 1000);
  }
  function closeExam() {
    const ov = document.getElementById('s25ExamOverlay');
    if (ov) ov.style.display = 'none';
    clearInterval(S25.examTimer);
    S25.examSid = null;
    pollState();
  }
  async function examTick() {
    S25.examTick++;
    const tEl = document.getElementById('s25ExamRemain');
    if (tEl) {
      const cur = parseInt(tEl.dataset.sec || '0', 10) - 1;
      tEl.dataset.sec = String(cur);
      tEl.textContent = remainText(cur);
      if (cur <= 0) { await submitExam(true); return; }
    }
    if (S25.examTick % 5 === 0) { try { await refreshExam(false); } catch (e) {} }
  }
  async function refreshExam(first) {
    if (!S25.examSid) return;
    const ov = ensureExamOverlay();
    let ex;
    try { ex = await api('/sync/local/exam/' + encodeURIComponent(S25.examSid)); }
    catch (e) { if (first) ov.innerHTML = `<div class="s25-exam-box"><div class="s25-exam-body">考试加载失败：${E(e.message)}</div></div>`; return; }
    if (ex.answers && Object.keys(ex.answers).length) S25.examAnswers = ex.answers;
    if (ex.status && ex.status !== 'TAKING') { renderExamResult(ex); return; }
    renderExamPaper(ex);
  }
  function renderExamPaper(ex) {
    const ov = ensureExamOverlay();
    const qs = ex.questions || [];
    const typeCN = { SINGLE: '单选题', MULTI: '多选题', JUDGE: '判断题' };
    ov.innerHTML = `<div class="s25-exam-box">
      <div class="s25-exam-top">
        <span class="ttl">${E(ex.title)}</span>
        <span class="s25-badge b-amber" style="background:rgba(255,255,255,.2);color:#fff">${qs.length} 题 · ${ex.duration_min} 分钟</span>
        <span style="flex:1"></span>
        <span>剩余 <b class="s25-timer" id="s25ExamRemain" data-sec="${ex.remain_sec == null ? 0 : ex.remain_sec}" style="color:#fde68a">${remainText(ex.remain_sec)}</b></span>
      </div>
      <div class="s25-exam-body">
        ${qs.map((q, i) => {
          const qid = String(q.qid != null ? q.qid : (q.id != null ? q.id : i));
          const ans = S25.examAnswers[qid] || '';
          let opts = q.options || [];
          if (q.type === 'JUDGE' || !opts.length) opts = ['正确（T）', '错误（F）'];
          const inputType = q.type === 'MULTI' ? 'checkbox' : 'radio';
          return `<div class="s25-q" data-qid="${E(qid)}" data-qtype="${E(q.type)}">
            <div class="stem">${i + 1}. <span class="s25-badge b-blue">${E(typeCN[q.type] || q.type)}</span> ${E(q.stem || q.title || '')} <span class="s25-mut">（${q.score || 0} 分）</span></div>
            ${opts.map((op, oi) => {
              const letter = q.type === 'JUDGE' ? (oi === 0 ? 'T' : 'F') : String.fromCharCode(65 + oi);
              const checked = q.type === 'MULTI' ? ans.includes(letter) : ans === letter;
              return `<label class="opt"><input type="${inputType}" name="q_${E(qid)}" value="${letter}" ${checked ? 'checked' : ''}>
                <span><b>${letter}.</b> ${E(q.type === 'JUDGE' ? (oi === 0 ? '正确' : '错误') : op)}</span></label>`;
            }).join('')}
          </div>`;
        }).join('')}
      </div>
      <div class="s25-exam-foot">
        <span class="s25-mut">答案会自动暂存；到点自动交卷，也可提前交卷。</span>
        <span style="flex:1"></span>
        <button class="s25-btn gray" id="s25ExamSave">暂存答案</button>
        <button class="s25-btn danger" id="s25ExamSubmit">交卷</button>
      </div>
    </div>`;
    ov.querySelectorAll('.s25-q').forEach((box) => {
      const qid = box.dataset.qid, qtype = box.dataset.qtype;
      box.querySelectorAll('input').forEach((inp) => {
        inp.addEventListener('change', () => {
          if (qtype === 'MULTI') {
            const vals = Array.from(box.querySelectorAll('input:checked')).map((x) => x.value).sort();
            S25.examAnswers[qid] = vals.join('');
          } else {
            S25.examAnswers[qid] = inp.value;
          }
          scheduleExamSave();
        });
      });
    });
    ov.querySelector('#s25ExamSave').onclick = async () => { await saveExamAnswers(); toast('答案已暂存'); };
    ov.querySelector('#s25ExamSubmit').onclick = () => {
      if (confirm('确认交卷？交卷后不能再修改答案。')) submitExam(false);
    };
  }
  function scheduleExamSave() {
    clearTimeout(S25.examSaveTimer);
    S25.examSaveTimer = setTimeout(saveExamAnswers, 1000);
  }
  async function saveExamAnswers() {
    if (!S25.examSid) return;
    try { await api(`/sync/local/exam/${encodeURIComponent(S25.examSid)}/save`, { method: 'POST', body: { answers: S25.examAnswers } }); }
    catch (e) { /* 离线时本地已保留，稍后随交卷提交 */ }
  }
  async function submitExam(auto) {
    if (!S25.examSid) return;
    clearInterval(S25.examTimer);
    try {
      const r = await api(`/sync/local/exam/${encodeURIComponent(S25.examSid)}/submit`,
        { method: 'POST', body: { answers: S25.examAnswers } });
      renderExamResult(Object.assign({ status: 'SUBMITTED' }, r.result || {}), auto);
    } catch (e) {
      toast('交卷失败：' + e.message + '，答案已保留，可重试', 'err');
      S25.examTimer = setInterval(examTick, 1000);
    }
  }
  function renderExamResult(ex, auto) {
    const ov = ensureExamOverlay();
    const score = ex.score;
    ov.innerHTML = `<div class="s25-exam-box" style="width:min(520px,100%)">
      <div class="s25-exam-top"><span class="ttl">${E(ex.title || '统一考试')}</span></div>
      <div class="s25-exam-body" style="text-align:center">
        <div style="font-size:15px;color:#475569;margin-bottom:8px">${ex.forced ? '教师已收卷 / 考试已结束' : (auto ? '已到时间，系统自动交卷' : '交卷成功')}</div>
        <div class="s25-result-score">${score == null ? '已提交' : E(score) + ' 分'}</div>
        <div class="s25-mut" style="margin-top:8px">客观题已由系统自动判分；若含教师批阅题，最终成绩以教师汇聚成绩册为准。</div>
      </div>
      <div class="s25-exam-foot" style="justify-content:center">
        <button class="s25-btn" id="s25ExamClose">关闭并返回</button>
      </div></div>`;
    ov.querySelector('#s25ExamClose').onclick = closeExam;
    pollState();
  }

  /* ============================================================ 教师 / 管理员：多机管控中心 */
  PAGES.syncadmin = async function (view) {
    view.innerHTML = `
      <div class="s25-wrap">
        <div class="s25-hero">
          <h2>🛰 多机管控中心（v2.5）</h2>
          <p>一套软件三种用法：<b>教师机 EXE 一键开中心</b>（机房局域网）、<b>学校服务器网页部署</b>（校内外网/VPN）、<b>学生机独立 EXE 离线做题自动汇总</b>。
          教师在此批量建号、开关营业、统一开考/收卷、布置作业学习考试、查看全班汇聚成绩；学生机联网数秒内收到，断网时照常作答、恢复后自动补报。</p>
        </div>
        <div class="s25-tabs" id="s25AdminTabs">
          <button class="s25-tab on" data-atab="overview">① 总览·营业强控</button>
          <button class="s25-tab" data-atab="roster">② 学生名册·批量建号</button>
          <button class="s25-tab" data-atab="devices">③ 设备·命令到达</button>
          <button class="s25-tab" data-atab="exam">④ 统一考试</button>
          <button class="s25-tab" data-atab="publish">⑤ 布置·学习·通知</button>
          <button class="s25-tab" data-atab="grade">⑥ 汇聚成绩册</button>
        </div>
        <div id="s25AdminBody"></div>
      </div>`;
    view.querySelectorAll('[data-atab]').forEach((b) => b.onclick = () => {
      S25.adminTab = b.dataset.atab;
      view.querySelectorAll('[data-atab]').forEach((x) => x.classList.toggle('on', x === b));
      loadAdminTab();
    });
    // 预载班级列表（供各 Tab 的班级下拉/datalist）
    try { const r = await api('/sync/admin/students'); S25.classes = r.classes || []; } catch (e) {}
    loadAdminTab();
  };

  function classDatalist() {
    return `<datalist id="s25ClassList">${(S25.classes || []).map((c) => `<option value="${E(c)}">`).join('')}<option value="ALL">全部班级（ALL）</option></datalist>`;
  }
  function classInput(id, value, ph) {
    return `<input id="${id}" list="s25ClassList" value="${E(value || 'ALL')}" placeholder="${E(ph || 'ALL=全部班级，或填班级名')}" style="min-width:170px">${classDatalist()}`;
  }

  async function loadAdminTab() {
    const host = document.getElementById('s25AdminBody');
    if (!host) return;
    host.innerHTML = '<div class="s25-empty">加载中…</div>';
    try {
      if (S25.adminTab === 'overview') return renderAdminOverview(host);
      if (S25.adminTab === 'roster') return renderAdminRoster(host);
      if (S25.adminTab === 'devices') return renderAdminDevices(host);
      if (S25.adminTab === 'exam') return renderAdminExam(host);
      if (S25.adminTab === 'publish') return renderAdminPublish(host);
      if (S25.adminTab === 'grade') return renderAdminGrade(host);
    } catch (e) {
      host.innerHTML = `<div class="s25-empty s25-err">加载失败：${E(e.message)}<br><br><button class="s25-btn sm" id="s25AdminRetry">重试</button></div>`;
      const rb = document.getElementById('s25AdminRetry');
      if (rb) rb.onclick = () => loadAdminTab();
    }
  }

  /* ---------------- Tab1 总览 + 营业强控 ---------------- */
  async function renderAdminOverview(host) {
    const o = await api('/sync/admin/overview');
    const ds = o.day_state || {};
    host.innerHTML = `
      <div class="s25-card">
        <h3>🔑 班级激活码与学生机接入地址
          <button class="s25-btn ghost sm" id="s25CopyCode">复制激活码</button>
          <button class="s25-btn gray sm" id="s25ResetCode">重置激活码</button>
        </h3>
        <div class="s25-row" style="align-items:flex-start">
          <div class="s25-code">${E(o.activate_code)}</div>
          <div style="font-size:13px;line-height:2;color:#334155">
            <div>学生机在登录页“学生机首次使用”中填写：</div>
            <div>中心地址：<b>${E(o.center_url_hint || ('http://' + o.lan_ip + ':' + (o.port || '8780')))}</b>（教师机/服务器局域网地址）</div>
            <div>激活码：<b>${E(o.activate_code)}</b> ｜ 初始密码：<b>12345678</b></div>
            <div class="s25-mut">若学生机在校外：可把中心部署到学校服务器并配公网域名/HTTPS，或使用 VPN / 内网穿透（见《多机同步与部署方案》）。</div>
          </div>
        </div>
      </div>
      <div class="s25-grid">
        <div class="s25-stat"><div class="lab">名册学生</div><div class="val">${o.students}<small>人</small></div></div>
        <div class="s25-stat"><div class="lab">在线设备</div><div class="val">${o.devices_online}<small>/ ${o.devices_total} 台</small></div></div>
        <div class="s25-stat"><div class="lab">汇聚成果</div><div class="val">${o.records}<small>条</small></div></div>
        <div class="s25-stat"><div class="lab">已发命令</div><div class="val">${o.commands}<small>条</small></div></div>
        <div class="s25-stat"><div class="lab">进行中考试</div><div class="val">${o.running_exams}<small>场</small></div></div>
        <div class="s25-stat"><div class="lab">当前营业</div><div class="val" style="font-size:17px;padding-top:5px">${dayBadge(ds)}</div></div>
      </div>
      <div class="s25-card">
        <h3>🏦 营业强控（开门 / 关门 / 日终）—— 学生机数秒内生效，柜面交易硬拦截</h3>
        <div class="s25-row">
          <div class="s25-field"><label>营业日期</label><input type="date" id="s25DayDate" value="${E(ds.business_date || todayStr())}"></div>
          <div class="s25-field"><label>生效班级</label>${classInput('s25DayClass', 'ALL')}</div>
          <div class="s25-field" style="align-self:flex-end">
            <div class="s25-row">
              <button class="s25-btn" data-day="OPEN">✅ 开门营业</button>
              <button class="s25-btn danger" data-day="CLOSE">⛔ 立即关门</button>
              <button class="s25-btn warn" data-day="DAYEND">🔒 日终结账</button>
            </div>
          </div>
        </div>
        <div class="s25-mut" style="margin-top:10px">当前中心状态：${E(DAY_CN[ds.status] || ds.status || '默认未开门')}${ds.updated_by ? '（' + E(ds.updated_by) + ' 于 ' + E(FT(ds.updated_at)) + '）' : ''}。关门/日终后，学生下一笔存、取、转等柜面交易立即被系统拦截；已下发的学习与考试不受影响，统一考试到点仍会自动收卷。</div>
      </div>`;
    document.getElementById('s25CopyCode').onclick = (e) => copyText(o.activate_code, e.target);
    document.getElementById('s25ResetCode').onclick = async () => {
      if (!confirm('重置后，旧激活码立即失效；已激活的学生机不受影响，新学生需用新激活码。确认重置？')) return;
      try { const r = await api('/sync/admin/activate-code/reset', { method: 'POST', body: {} }); toast('新激活码：' + r.activate_code); loadAdminTab(); }
      catch (e) { toast(e.message, 'err'); }
    };
    host.querySelectorAll('[data-day]').forEach((b) => b.onclick = async () => {
      const action = b.dataset.day;
      const word = { OPEN: '开门', CLOSE: '关门（学生将立即不能办理柜面交易）', DAYEND: '日终结账（学生柜面交易锁定）' }[action];
      if (!confirm('确认向全班学生机下发「' + word + '」指令？')) return;
      b.disabled = true;
      try {
        await api('/sync/admin/day', { method: 'POST', body: { action, business_date: host.querySelector('#s25DayDate').value, class_name: host.querySelector('#s25DayClass').value || 'ALL' } });
        toast('指令已下发，学生机将在数秒内执行'); loadAdminTab();
      } catch (e) { toast(e.message, 'err'); b.disabled = false; }
    });
  }

  /* ---------------- Tab2 名册 + 批量建号 ---------------- */
  async function renderAdminRoster(host) {
    const r = await api('/sync/admin/students');
    S25.classes = r.classes || [];
    host.innerHTML = `
      <div class="s25-card">
        <h3>📥 批量添加 / 更新学生（账号可直接用姓名，初始密码统一 12345678）</h3>
        <div class="s25-row" style="align-items:flex-end;margin-bottom:10px">
          <div class="s25-field"><label>班级名称</label><input id="s25BatchClass" value="默认班级" list="s25ClassList" style="min-width:180px">${classDatalist()}</div>
          <div class="s25-field"><label>统一初始密码</label><input id="s25BatchPw" value="12345678" style="min-width:150px"></div>
        </div>
        <div class="s25-field"><label>粘贴学生名单（每行一个，支持三种格式，可直接从 Excel 两列复制）</label>
          <textarea id="s25BatchText" placeholder="2026001,张三&#10;2026002,李四&#10;王小明（只有一列时，账号就用姓名“王小明”）&#10;2026003,赵六,abc999（三列时第三列为该生单独密码，可省略）"></textarea></div>
        <div class="s25-row" style="margin-top:10px">
          <button class="s25-btn" id="s25BatchBtn">批量导入 / 更新</button>
          <span class="s25-mut">已存在的账号会更新姓名与班级，不会重复建号；导入后学生用“账号 + 初始密码”在学生机激活并登录。</span>
        </div>
        <div id="s25BatchResult"></div>
      </div>
      <div class="s25-card">
        <h3>➕ 单个添加</h3>
        <div class="s25-row" style="align-items:flex-end">
          <div class="s25-field"><label>账号（学号或姓名）</label><input id="s25OneUser"></div>
          <div class="s25-field"><label>姓名</label><input id="s25OneName"></div>
          <div class="s25-field"><label>班级</label><input id="s25OneClass" value="默认班级" list="s25ClassList"></div>
          <div class="s25-field"><label>初始密码</label><input id="s25OnePw" value="12345678"></div>
          <button class="s25-btn" id="s25OneBtn">添加</button>
        </div>
      </div>
      <div class="s25-card" style="padding:0;overflow:hidden">
        <h3 style="padding:16px 18px 0">👥 学生名册（${r.items.length}）</h3>
        <div style="overflow:auto"><table class="s25-table">
          <thead><tr><th>账号</th><th>姓名</th><th>班级</th><th>设备</th><th>状态</th><th>成果数</th><th>最后心跳</th><th>操作</th></tr></thead>
          <tbody>${r.items.length ? r.items.map((s) => `<tr>
            <td><b>${E(s.username)}</b></td><td>${E(s.real_name || '')}</td><td>${E(s.class_name)}</td>
            <td>${s.dev_n || 0} 台</td>
            <td>${s.online ? '<span class="s25-badge b-green">在线</span>' : '<span class="s25-badge b-gray">离线</span>'}</td>
            <td>${s.rec_n || 0}</td><td class="s25-mut">${E(FT(s.last_beat))}</td>
            <td class="s25-row" style="gap:6px">
              <button class="s25-btn ghost sm" data-resetpw="${E(s.username)}">重置密码</button>
              <button class="s25-btn danger sm" data-delstu="${E(s.username)}">删除</button>
            </td></tr>`).join('') : '<tr><td colspan="8" class="s25-empty" style="border:none">还没有学生，请先在上方批量导入。</td></tr>'}
          </tbody></table></div>
      </div>`;
    document.getElementById('s25BatchBtn').onclick = async (e) => {
      const btn = e.target; btn.disabled = true;
      const body = {
        class_name: document.getElementById('s25BatchClass').value.trim() || '默认班级',
        default_password: document.getElementById('s25BatchPw').value || '12345678',
        text: document.getElementById('s25BatchText').value,
      };
      try {
        const res = await api('/sync/admin/students/batch', { method: 'POST', body });
        document.getElementById('s25BatchResult').innerHTML = `<div class="s25-card" style="background:#f0fdf4;border-color:#bbf7d0;margin-top:12px">
          <b class="s25-ok">导入完成：新建 ${res.created} 人，更新 ${res.updated} 人，共识别 ${res.total} 行；统一初始密码 ${E(res.default_password)}。</b>
          <div class="s25-mut" style="margin-top:6px;max-height:160px;overflow:auto">${(res.results || []).map((x) => (x.ok ? '✅' : '⚠️') + ' 第' + x.row + '行 ' + E(x.message || '')).join('<br>')}</div></div>`;
        toast('批量导入完成'); renderAdminRoster(host);
      } catch (err) { toast(err.message, 'err'); btn.disabled = false; }
    };
    document.getElementById('s25OneBtn').onclick = async () => {
      const body = {
        username: document.getElementById('s25OneUser').value.trim(),
        real_name: document.getElementById('s25OneName').value.trim(),
        class_name: document.getElementById('s25OneClass').value.trim() || '默认班级',
        password: document.getElementById('s25OnePw').value || '12345678',
      };
      if (!body.username) return toast('请填写账号', 'err');
      try { await api('/sync/admin/students', { method: 'POST', body }); toast('已添加：' + body.username); renderAdminRoster(host); }
      catch (e) { toast(e.message, 'err'); }
    };
    host.querySelectorAll('[data-resetpw]').forEach((b) => b.onclick = async () => {
      const pw = prompt('将学生 ' + b.dataset.resetpw + ' 的密码重置为：', '12345678');
      if (pw == null) return;
      try { await api('/sync/admin/students/reset-pw', { method: 'POST', body: { username: b.dataset.resetpw, password: pw || '12345678' } }); toast('密码已重置'); }
      catch (e) { toast(e.message, 'err'); }
    });
    host.querySelectorAll('[data-delstu]').forEach((b) => b.onclick = async () => {
      if (!confirm('确认从名册删除学生 ' + b.dataset.delstu + '？其已汇聚的成绩记录会保留。')) return;
      try { await api('/sync/admin/students/remove', { method: 'POST', body: { username: b.dataset.delstu } }); toast('已删除'); renderAdminRoster(host); }
      catch (e) { toast(e.message, 'err'); }
    });
  }

  /* ---------------- Tab3 设备 + 命令到达 ---------------- */
  async function renderAdminDevices(host) {
    const [d, c] = await Promise.all([api('/sync/admin/devices'), api('/sync/admin/commands')]);
    host.innerHTML = `
      <div class="s25-card" style="padding:0;overflow:hidden">
        <h3 style="padding:16px 18px 0">💻 学生设备（${d.items.length}）<button class="s25-btn ghost sm" id="s25DevRefresh" style="margin-left:auto">刷新</button></h3>
        <div style="overflow:auto"><table class="s25-table">
          <thead><tr><th>学生</th><th>设备名</th><th>IP</th><th>版本</th><th>本机营业态</th><th>最后心跳</th><th>状态</th><th>操作</th></tr></thead>
          <tbody>${d.items.length ? d.items.map((x) => `<tr>
            <td><b>${E(x.real_name || x.username || '')}</b><br><span class="s25-mut">${E(x.username || '')} · ${E(x.class_name || '')}</span></td>
            <td>${E(x.device_name || '')}</td><td class="s25-mut">${E(x.last_ip || '')}</td><td>${E(x.app_version || '')}</td>
            <td>${x.local_day_status ? dayBadge({ status: x.local_day_status, business_date: x.local_business_date }) : '<span class="s25-mut">—</span>'}</td>
            <td class="s25-mut">${E(FT(x.last_heartbeat))}</td>
            <td>${x.revoked ? '<span class="s25-badge b-red">已吊销</span>' : (x.online ? '<span class="s25-badge b-green">在线</span>' : '<span class="s25-badge b-gray">离线</span>')}</td>
            <td>${x.revoked ? '' : `<button class="s25-btn danger sm" data-revoke="${E(x.device_token || '')}">吊销</button>`}</td>
          </tr>`).join('') : '<tr><td colspan="8" class="s25-empty" style="border:none">暂无设备激活；学生机用激活码激活后出现在这里。</td></tr>'}
          </tbody></table></div>
      </div>
      <div class="s25-card" style="padding:0;overflow:hidden">
        <h3 style="padding:16px 18px 0">📡 命令 / 布置到达情况（${c.items.length}，ACK=已成功应用的学生机数）</h3>
        <div style="overflow:auto"><table class="s25-table">
          <thead><tr><th>#</th><th>类型</th><th>标题</th><th>班级</th><th>下发时间</th><th>有效期至</th><th>ACK</th><th>状态</th></tr></thead>
          <tbody>${c.items.length ? c.items.map((x) => `<tr>
            <td>${x.id}</td><td><span class="s25-badge b-purple">${E(x.type)}</span></td><td>${E(x.title || '')}</td>
            <td>${E(x.class_name || 'ALL')}</td><td class="s25-mut">${E(FT(x.created_at))}</td>
            <td class="s25-mut">${E(FT(x.expire_at))}</td><td><b>${x.ack_n || 0}</b></td>
            <td><span class="s25-badge ${x.status === 'ACTIVE' ? 'b-green' : 'b-gray'}">${E(x.status)}</span></td>
          </tr>`).join('') : '<tr><td colspan="8" class="s25-empty" style="border:none">还没有下发过命令。</td></tr>'}
          </tbody></table></div>
      </div>`;
    document.getElementById('s25DevRefresh').onclick = () => renderAdminDevices(host);
    host.querySelectorAll('[data-revoke]').forEach((b) => b.onclick = async () => {
      if (!confirm('吊销该设备后，这台学生机将无法继续同步（本地做题不受影响）。确认？')) return;
      try { await api('/sync/admin/devices/revoke', { method: 'POST', body: { device_token: b.dataset.revoke } }); toast('已吊销'); renderAdminDevices(host); }
      catch (e) { toast(e.message, 'err'); }
    });
  }

  /* ---------------- Tab4 统一考试 ---------------- */
  async function loadPapers() {
    if (S25.papers.length) return S25.papers;
    const r = await api('/sync/admin/exam/papers');
    S25.papers = r.items || [];
    return S25.papers;
  }
  async function renderAdminExam(host) {
    const [papers, sessions] = await Promise.all([loadPapers(), api('/sync/admin/exam/sessions')]);
    host.innerHTML = `
      <div class="s25-card">
        <h3>📝 统一开考（全班同一时间、统一限时、到点自动强制收卷）</h3>
        <div class="s25-row" style="align-items:flex-end">
          <div class="s25-field" style="min-width:280px"><label>选择试卷（来自题库/测验，需已含题目）</label>
            <select id="s25Paper"><option value="">— 请选择试卷 —</option>
            ${papers.map((p) => `<option value="${p.id}" data-dur="${p.duration_min || 20}">${E(p.title || p.code || ('试卷#' + p.id))}（${p.qn || 0}题 · ${p.duration_min || 20}分钟 · ${E(p.status || '')}）</option>`).join('')}
            </select></div>
          <div class="s25-field"><label>考试标题（可空）</label><input id="s25ExamTitle" placeholder="默认用试卷名"></div>
          <div class="s25-field"><label>限时（分钟）</label><input id="s25ExamDur" type="number" value="20" min="1" style="width:110px"></div>
          <div class="s25-field"><label>生效班级</label>${classInput('s25ExamClass', 'ALL')}</div>
          <button class="s25-btn warn" id="s25ExamStart">🚀 统一开考</button>
        </div>
        <div class="s25-mut" style="margin-top:10px">开考后题目快照立即下发到在线学生机；学生进入“我的同步中心”作答，倒计时以教师设定的截止时间为准，<b>到点即使断网也会在本机强制交卷并判客观题</b>；教师也可在下方立即收卷。</div>
        <div id="s25ExamStartResult"></div>
      </div>
      <div class="s25-card" style="padding:0;overflow:hidden">
        <h3 style="padding:16px 18px 0">⏱ 考试场次与强制收卷（${sessions.items.length}）
          <button class="s25-btn ghost sm" id="s25SessRefresh" style="margin-left:auto">刷新</button></h3>
        <div style="overflow:auto"><table class="s25-table">
          <thead><tr><th>考试</th><th>班级</th><th>开始</th><th>截止</th><th>时长</th><th>状态</th><th>操作</th></tr></thead>
          <tbody>${sessions.items.length ? sessions.items.map((x) => `<tr>
            <td><b>${E(x.title)}</b></td><td>${E(x.class_name)}</td>
            <td class="s25-mut">${E(FT(x.start_at))}</td><td class="s25-mut">${E(FT(x.end_at))}</td><td>${x.duration_min}分</td>
            <td>${x.status === 'RUNNING' ? '<span class="s25-badge b-green">进行中</span>' : x.status === 'FORCED' ? '<span class="s25-badge b-red">已强制收卷</span>' : `<span class="s25-badge b-gray">${E(x.status)}</span>`}</td>
            <td>${x.status === 'RUNNING' ? `<button class="s25-btn danger sm" data-force="${E(x.session_id)}" data-title="${E(x.title)}">立即强制收卷</button>` : '—'}</td>
          </tr>`).join('') : '<tr><td colspan="7" class="s25-empty" style="border:none">还没有统一考试。</td></tr>'}
          </tbody></table></div>
      </div>`;
    const paperSel = document.getElementById('s25Paper');
    paperSel.onchange = () => {
      const op = paperSel.selectedOptions[0];
      if (op && op.dataset.dur) document.getElementById('s25ExamDur').value = op.dataset.dur;
    };
    document.getElementById('s25ExamStart').onclick = async (e) => {
      const quiz_id = paperSel.value;
      if (!quiz_id) return toast('请选择一份试卷', 'err');
      if (!confirm('确认向全班下发统一考试？开考后学生机将收到题目与倒计时。')) return;
      const btn = e.target; btn.disabled = true;
      try {
        const r = await api('/sync/admin/exam/start', { method: 'POST', body: {
          quiz_id: Number(quiz_id), title: document.getElementById('s25ExamTitle').value.trim(),
          duration_min: Number(document.getElementById('s25ExamDur').value || 20),
          class_name: document.getElementById('s25ExamClass').value || 'ALL' } });
        document.getElementById('s25ExamStartResult').innerHTML = `<div class="s25-card" style="background:#f0fdf4;border-color:#bbf7d0;margin-top:12px">
          <b class="s25-ok">✅ 已开考：${r.question_count} 题，截止 ${E(FT(r.end_at))}。</b> 考试场次号 ${E(r.session_id.slice(0, 8))}，学生机数秒内收到。</div>`;
        toast('统一考试已下发'); renderAdminExam(host);
      } catch (err) { toast(err.message, 'err'); btn.disabled = false; }
    };
    document.getElementById('s25SessRefresh').onclick = () => renderAdminExam(host);
    host.querySelectorAll('[data-force]').forEach((b) => b.onclick = async () => {
      if (!confirm('确认立即强制收卷「' + b.dataset.title + '」？所有在线/已下发学生机将立即交卷。')) return;
      try { await api('/sync/admin/exam/force-submit', { method: 'POST', body: { session_id: b.dataset.force } }); toast('收卷指令已下发'); renderAdminExam(host); }
      catch (e) { toast(e.message, 'err'); }
    });
  }

  /* ---------------- Tab5 布置 / 学习 / 通知 ---------------- */
  async function renderAdminPublish(host) {
    let papers = [];
    try { papers = await loadPapers(); } catch (e) {}
    host.innerHTML = `
      <div class="s25-card">
        <h3>📤 布置任务 / 学习 / 测验 / 情景 / 开课包</h3>
        <div class="s25-row" style="align-items:flex-end">
          <div class="s25-field"><label>类型</label>
            <select id="s25PubKind">
              <option value="TASK">实训任务</option><option value="LEARN">学习内容/章节</option>
              <option value="QUIZ">测验（可附试卷）</option><option value="SCENARIO">情景实训</option>
              <option value="PACK">开课包</option>
            </select></div>
          <div class="s25-field" style="min-width:240px;flex:1"><label>标题 *</label><input id="s25PubTitle" placeholder="如：完成 E31 个人存款证明业务"></div>
          <div class="s25-field"><label>关联编号（可选）</label><input id="s25PubRef" placeholder="如 E31 / 第17章 / Q…"></div>
        </div>
        <div class="s25-field" style="margin-top:10px"><label>要求说明</label><textarea id="s25PubReq" placeholder="把具体要求、步骤、提交标准写给学生；学生机离线也能看到。"></textarea></div>
        <div class="s25-row" style="margin-top:10px;align-items:flex-end">
          <div class="s25-field"><label>截止时间（可选）</label><input id="s25PubDue" type="datetime-local"></div>
          <div class="s25-field"><label>生效班级</label>${classInput('s25PubClass', 'ALL')}</div>
          <div class="s25-field" id="s25PubQuizWrap" style="display:none;min-width:260px"><label>附带试卷（QUIZ 类型可选）</label>
            <select id="s25PubQuiz"><option value="">不附试卷，仅发说明</option>
            ${papers.map((p) => `<option value="${p.id}">${E(p.title || p.code || ('试卷#' + p.id))}（${p.qn || 0}题）</option>`).join('')}</select></div>
          <button class="s25-btn" id="s25PubBtn">发布到学生机</button>
        </div>
        <div class="s25-mut" style="margin-top:8px">发布后进入命令 feed，在线学生机 5 秒内收到并出现在“教师布置”；离线学生机在下次联网时自动补收。</div>
      </div>
      <div class="s25-card">
        <h3>📢 发课堂通知</h3>
        <div class="s25-row" style="align-items:flex-end">
          <div class="s25-field" style="min-width:240px;flex:1"><label>通知标题</label><input id="s25NoticeTitle" placeholder="如：今晚 20:00 前完成日终轧账"></div>
          <div class="s25-field"><label>班级</label>${classInput('s25NoticeClass', 'ALL')}</div>
        </div>
        <div class="s25-field" style="margin-top:10px"><label>通知内容</label><textarea id="s25NoticeContent" style="min-height:70px"></textarea></div>
        <button class="s25-btn warn" id="s25NoticeBtn" style="margin-top:10px">发送通知</button>
      </div>`;
    const kindSel = document.getElementById('s25PubKind');
    kindSel.onchange = () => { document.getElementById('s25PubQuizWrap').style.display = kindSel.value === 'QUIZ' ? 'flex' : 'none'; };
    document.getElementById('s25PubBtn').onclick = async (e) => {
      const title = document.getElementById('s25PubTitle').value.trim();
      if (!title) return toast('请填写标题', 'err');
      const dueV = document.getElementById('s25PubDue').value;
      const body = {
        kind: kindSel.value, title, requirement: document.getElementById('s25PubReq').value,
        ref_code: document.getElementById('s25PubRef').value.trim(),
        due_at: dueV ? dueV.replace('T', ' ') + ':00' : '',
        class_name: document.getElementById('s25PubClass').value || 'ALL',
      };
      const qid = document.getElementById('s25PubQuiz').value;
      if (kindSel.value === 'QUIZ' && qid) body.quiz_id = Number(qid);
      e.target.disabled = true;
      try { await api('/sync/admin/publish', { method: 'POST', body }); toast('已发布，学生机将自动收到'); e.target.disabled = false; }
      catch (err) { toast(err.message, 'err'); e.target.disabled = false; }
    };
    document.getElementById('s25NoticeBtn').onclick = async (e) => {
      const title = document.getElementById('s25NoticeTitle').value.trim() || '课堂通知';
      try {
        await api('/sync/admin/notice', { method: 'POST', body: { title, content: document.getElementById('s25NoticeContent').value, class_name: document.getElementById('s25NoticeClass').value || 'ALL' } });
        toast('通知已发送'); document.getElementById('s25NoticeTitle').value = ''; document.getElementById('s25NoticeContent').value = '';
      } catch (err) { toast(err.message, 'err'); }
    };
  }

  /* ---------------- Tab6 汇聚成绩册 ---------------- */
  async function renderAdminGrade(host) {
    const cls = S25.adminClass || 'ALL';
    const [gb, rec] = await Promise.all([
      api('/sync/admin/gradebook?class_name=' + encodeURIComponent(cls)),
      api('/sync/admin/records?class_name=' + encodeURIComponent(cls) + '&limit=200'),
    ]);
    const sm = gb.summary || {};
    host.innerHTML = `
      <div class="s25-card">
        <h3>📊 多机汇聚成绩册
          <span style="flex:1"></span>
          <select id="s25GradeClass" style="padding:7px 10px;border:1px solid #d1d5db;border-radius:8px">
            <option value="ALL">全部班级</option>${(S25.classes || []).map((c) => `<option value="${E(c)}" ${c === cls ? 'selected' : ''}>${E(c)}</option>`).join('')}
          </select>
          <button class="s25-btn ghost sm" id="s25GradeRefresh">刷新</button>
          <button class="s25-btn sm" id="s25GradeCsv">⬇ 导出 CSV（Excel 可开）</button>
        </h3>
        <div class="s25-grid">
          <div class="s25-stat"><div class="lab">名册人数</div><div class="val">${sm.student_count || 0}</div></div>
          <div class="s25-stat"><div class="lab">已上报</div><div class="val">${sm.submitted_count || 0}</div></div>
          <div class="s25-stat"><div class="lab">已评总评</div><div class="val">${sm.graded_count || 0}</div></div>
          <div class="s25-stat"><div class="lab">平均总评</div><div class="val">${sm.avg_total == null ? '—' : sm.avg_total}</div></div>
          <div class="s25-stat"><div class="lab">及格率</div><div class="val">${sm.pass_rate || 0}<small>%</small></div></div>
        </div>
      </div>
      <div class="s25-card" style="padding:0;overflow:hidden">
        <div style="overflow:auto"><table class="s25-table">
          <thead><tr><th>账号</th><th>姓名</th><th>班级</th><th>任务30%</th><th>测验30%</th><th>情景25%</th><th>考勤15%</th><th>总评</th><th>等级</th><th>记录</th><th>最后同步</th><th>批阅</th></tr></thead>
          <tbody>${(gb.students || []).length ? gb.students.map((s) => {
            const c = s.components || {};
            return `<tr>
              <td><b>${E(s.username)}</b></td><td>${E(s.real_name || '')}</td><td>${E(s.class_name || '')}</td>
              <td>${c.task == null ? '—' : c.task}</td><td>${c.quiz == null ? '—' : c.quiz}</td>
              <td>${c.scenario == null ? '—' : c.scenario}</td><td>${c.attendance == null ? '—' : c.attendance}</td>
              <td><b style="font-size:15px;color:#1d4ed8">${s.total == null ? '—' : s.total}</b></td>
              <td>${s.grade ? `<span class="s25-badge ${s.total >= 60 ? 'b-green' : 'b-red'}">${E(s.grade)}</span>` : '—'}</td>
              <td>${s.record_count || 0}</td><td class="s25-mut">${E(FT(s.last_sync))}</td>
              <td><button class="s25-btn ghost sm" data-gradeuser="${E(s.username)}" data-gradename="${E(s.real_name || '')}">批阅/调分</button></td>
            </tr>`;
          }).join('') : '<tr><td colspan="12" class="s25-empty" style="border:none">该班级暂无学生。</td></tr>'}
          </tbody></table></div>
        <div class="s25-mut" style="padding:10px 16px">总评按“有成绩的组成项”权重归一计算（默认 任务30% / 测验30% / 情景25% / 考勤15%），未产生的项目不计入分母，避免缺项被当 0 分。</div>
      </div>
      <div class="s25-card" style="padding:0;overflow:hidden">
        <h3 style="padding:16px 18px 0">📥 原始上报流水（${(rec.items || []).length}）</h3>
        <div style="overflow:auto;max-height:420px"><table class="s25-table">
          <thead><tr><th>时间</th><th>学生</th><th>类型</th><th>标题</th><th>分数</th><th>状态</th></tr></thead>
          <tbody>${(rec.items || []).length ? rec.items.map((x) => `<tr>
            <td class="s25-mut">${E(FT(x.received_at))}</td>
            <td>${E(x.real_name || x.username || '')}<br><span class="s25-mut">${E(x.username || '')}</span></td>
            <td><span class="s25-badge b-purple">${E(x.record_type)}</span></td>
            <td>${E(x.title || '')}</td><td><b>${x.score == null ? '—' : E(x.score)}</b></td>
            <td>${E(x.status || '')}</td></tr>`).join('') : '<tr><td colspan="6" class="s25-empty" style="border:none">暂无上报记录；学生机联网同步后出现。</td></tr>'}
          </tbody></table></div>
      </div>`;
    document.getElementById('s25GradeClass').onchange = (e) => { S25.adminClass = e.target.value; renderAdminGrade(host); };
    document.getElementById('s25GradeRefresh').onclick = () => renderAdminGrade(host);
    document.getElementById('s25GradeCsv').onclick = () => {
      window.open('/api/sync/admin/export.csv?class_name=' + encodeURIComponent(S25.adminClass || 'ALL'), '_blank');
    };
    host.querySelectorAll('[data-gradeuser]').forEach((b) => b.onclick = () => openGradePush(b.dataset.gradeuser, b.dataset.gradename));
  }
  function openGradePush(username, realName) {
    openModal('批阅 / 调分下发：' + (realName || username), `
      <div class="s25-field" style="margin-bottom:10px"><label>成绩项目标识（可选，留空记为教师手动总评）</label>
        <input id="s25GpKey" placeholder="如 task_assignments:1 / exam:场次号，可留空"></div>
      <div class="s25-row">
        <div class="s25-field"><label>分数（0-100）</label><input id="s25GpScore" type="number" min="0" max="100" style="width:140px"></div>
        <div class="s25-field" style="flex:1"><label>标题</label><input id="s25GpTitle" value="教师批阅"></div>
      </div>
      <div class="s25-field" style="margin-top:10px"><label>评语（会下发到该学生“我的成绩与批阅”）</label>
        <textarea id="s25GpComment" style="min-height:80px"></textarea></div>`,
      '<button class="s25-btn gray" data-close>取消</button><button class="s25-btn" id="s25GpOk">下发批阅</button>',
      (host, close) => {
        host.querySelector('#s25GpOk').onclick = async () => {
          try {
            await api('/sync/admin/grade/push', { method: 'POST', body: {
              username, record_key: host.querySelector('#s25GpKey').value.trim(),
              score: host.querySelector('#s25GpScore').value === '' ? null : Number(host.querySelector('#s25GpScore').value),
              title: host.querySelector('#s25GpTitle').value.trim() || '教师批阅',
              comment: host.querySelector('#s25GpComment').value } });
            toast('批阅已下发到学生机'); close();
          } catch (e) { toast(e.message, 'err'); }
        };
      });
  }

  /* ============================================================ 导航注入 */
  function injectNav25() {
    if (typeof NAV === 'undefined' || !NAV) return;
    if (NAV.student && !NAV.student.some((g) => g.group === '多机同步（v2.5）')) {
      NAV.student.push({ group: '多机同步（v2.5）', items: [['synchub', '我的同步·作业·考试', '🔄']] });
    }
    const adminGroup = { group: '多机管控（v2.5）', items: [['syncadmin', '多机管控中心', '🛰']] };
    if (NAV.teacher && !NAV.teacher.some((g) => g.group === '多机管控（v2.5）')) NAV.teacher.push(adminGroup);
    if (NAV.admin && !NAV.admin.some((g) => g.group === '多机管控（v2.5）')) NAV.admin.push({ group: '多机管控（v2.5）', items: [['syncadmin', '多机管控中心', '🛰']] });
    if (typeof ROUTE_TITLES !== 'undefined' && ROUTE_TITLES) {
      Object.assign(ROUTE_TITLES, { synchub: '我的同步·作业·统一考试', syncadmin: '多机管控中心（v2.5）' });
    }
  }
  injectNav25();
  setTimeout(() => { try { if (typeof buildNav === 'function' && typeof S !== 'undefined' && S && S.me) buildNav(); } catch (e) { /* ignore */ } }, 600);
})();
