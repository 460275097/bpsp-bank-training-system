/* 商业银行综合业务仿真实训平台 — 前端（原生 JS，无外部依赖） */
'use strict';

const S = { me: null, route: 'dashboard', nav: [] };

/* ---------------------------------------------------------------- 基础 */
const $ = (sel, el = document) => el.querySelector(sel);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const money = (n, d = 2) => (n == null || n === '' ? '—' : Number(n).toLocaleString('zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d }));
const num = (n, d = 2) => (n == null || n === '' ? '—' : (Number(n) % 1 === 0 ? Number(n).toLocaleString('zh-CN') : Number(n).toLocaleString('zh-CN', { minimumFractionDigits: 0, maximumFractionDigits: d })));
const pad = (n) => String(n).padStart(2, '0');

function toast(msg, type = 'ok') {
  const host = $('#toastHost');
  if (!host) return;
  if (type === 'err' && document.querySelector('.teacher-blocked-modal')) return; // v2.3 教师越权写已由专用引导弹窗说明，不再重复弹错误条
  // 相同文案去重，最多同时保留 4 条，杜绝错误 toast 堆积
  Array.from(host.children).forEach((c) => { if (c.textContent === String(msg)) c.remove(); });
  while (host.children.length >= 4) host.firstChild.remove();
  const el = document.createElement('div');
  el.className = 'toast ' + (type || 'ok');
  el.textContent = msg;
  host.appendChild(el);
  setTimeout(() => { el.style.opacity = 0; setTimeout(() => el.remove(), 300); }, type === 'err' ? 5000 : 3600);
}

async function api(path, opts = {}) {
  const init = { method: opts.method || 'GET', credentials: 'same-origin', headers: {} };
  if (opts.body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(opts.body);
  }
  let res;
  try {
    res = await fetch('/api' + path, init);
  } catch (e) {
    serviceDown();
    throw new Error('后台服务已停止，正在自动重连…（服务恢复后页面会自动刷新）');
    }
  if (res.status === 401) { showLogin(); throw new Error('登录已失效，请重新登录'); }
  const ct = res.headers.get('Content-Type') || '';
  if (!ct.includes('json')) {
    const text = await res.text();
    if (!res.ok) throw new Error(text || '请求失败');
    if (init.method !== 'GET') scheduleHelperRefresh(900);
    return text;
  }
  const data = await res.json();
  if (!res.ok) {
    if (data && data.code === 'TEACHER_WRITE_BLOCKED') {
      showTeacherBlockedModal(data.error); // v2.3 教师角色硬隔离：友好说明 + 岗位账号引导
      const blockedErr = new Error(data.error || '教师账号为教学监控视角，不能办理该学生岗位业务');
      blockedErr.code = 'TEACHER_WRITE_BLOCKED';
      throw blockedErr;
    }
    const apiErr = new Error(data.error || '请求失败');
    apiErr.code = (data && data.code) || '';
    throw apiErr;
  }
  if (init.method !== 'GET' && path !== '/logout') scheduleHelperRefresh(420);
  return data;
}

/* ---------------------------------------------------------------- 断线自愈 */
function serviceDown() {
  if (S.svcDown || document.getElementById('svcDown')) return;
  S.svcDown = true;
  const host = document.createElement('div');
  host.id = 'svcDown';
  host.className = 'svcdown';
  host.innerHTML = `<div class="svcbox">
    <div class="spin"></div>
    <h3>后台服务已停止，正在自动重连…</h3>
    <p>请<strong>不要关闭本页面</strong>。系统每 2 秒自动检测，服务恢复后页面会自动刷新并回到原来的位置。<br>
    若长时间无法恢复：双击桌面上的“商业银行综合业务仿真实训平台”图标重新启动，页面同样会自动恢复。</p>
    <p class="small" id="svcTry">已尝试 0 次</p>
    <button class="btn primary" id="svcReload">立即重试</button>
  </div>`;
  document.body.appendChild(host);
  let tries = 0;
  const tick = async () => {
    tries += 1;
    const t = document.getElementById('svcTry');
    if (t) t.textContent = `已尝试 ${tries} 次 · 每 2 秒自动检测`;
    try {
      const r = await fetch('/api/ping?t=' + Date.now(), { cache: 'no-store' });
      if (r.ok) { location.reload(); return; }
    } catch (e) { /* 服务仍未启动 */ }
    setTimeout(tick, 2000);
  };
  const btn = document.getElementById('svcReload');
  if (btn) btn.onclick = () => location.reload();
  setTimeout(tick, 1000);
}

function openModal(title, bodyHtml, footerHtml = '', onMount) {
  const host = $('#modalHost');
  host.innerHTML = `<div class="modal-mask"><div class="modal"><div class="mh"><h3>${esc(title)}</h3>
    <span class="x" data-close>&times;</span></div><div class="mb">${bodyHtml}</div>
    ${footerHtml ? `<div class="mf">${footerHtml}</div>` : ''}</div></div>`;
  const close = () => { host.innerHTML = ''; };
  host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
  host.querySelector('.modal-mask').addEventListener('mousedown', (e) => { if (e.target.classList.contains('modal-mask')) close(); });
  if (onMount) onMount(host, close);
  return close;
}

function table(cols, rows, opts = {}) {
  if (!rows || !rows.length) return `<div class="empty">${esc(opts.empty || '暂无数据')}</div>`;
  const head = cols.map((c) => `<th class="${c.cls || ''}">${esc(c.title)}</th>`).join('');
  const body = rows.map((r, i) => {
    const tds = cols.map((c) => `<td class="${c.cls || ''}">${c.render ? c.render(r, i) : esc(r[c.key])}</td>`).join('');
    const attrs = opts.onRow ? ` class="clickable" data-row="${i}"` : '';
    return `<tr${attrs}>${tds}</tr>`;
  }).join('');
  return `<div class="scroll-x"><table class="tbl"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

const TAGMAP = {
  PENDING: ['warn', '待开始'], ACCEPTED: ['info', '已承兑'], DISCOUNTED: ['info', '已贴现'],
  PARTIAL: ['warn', '部分'], CONFIRMED: ['ok', '已确认'], ACTIVE_CARD: ['ok', '正常'],
  POSTED: ['ok', '已入账'], REVERSED: ['warn', '已冲正'], FAILED: ['bad', '失败'], SUBMITTED: ['info', '待老师复核'],
  NORMAL: ['ok', '正常'], FROZEN: ['warn', '冻结'], CLOSED: ['', '已关闭'], LOST: ['warn', '已挂失'],
  CANCELLED: ['', '已销卡'], ISSUED: ['info', '已领用'], USED: ['ok', '已使用'], STOCK: ['', '在库'],
  OPEN: ['ok', '营业中'], CLOSED_DAYEND: ['', '已结账'], SCORED: ['ok', '已评分'], IN_PROGRESS: ['info', '进行中'],
  NOT_ASSIGNED: ['', '未布置'], ENABLED: ['ok', '启用'], DISABLED: ['bad', '停用'],
  APPLIED: ['info', '待审批'], APPROVED: ['info', '待放款'], ACTIVE: ['ok', '正常'], OVERDUE: ['bad', '逾期'],
  SETTLED: ['', '已结清'], REJECTED: ['bad', '已拒绝'], REPORTED: ['warn', '已报告'], REVIEWED: ['ok', '已核查'],
  ESCALATED: ['bad', '已上报'], MATCHED: ['ok', '相符'], DIFF: ['bad', '有差异'], MATURED: ['', '已到期'],
  PAID: ['ok', '已还'], UNPAID: ['', '未还'], LARGE: ['warn', '大额'], SUSPICIOUS: ['bad', '可疑'],
};
const STATUS_CN = { PENDING: '已布置·待开始', IN_PROGRESS: '进行中', SUBMITTED: '待老师复核', SCORED: '已评分', NOT_ASSIGNED: '未布置' };
const ROLE_CN = {
  TELLER: '普通柜员', TELLER_SUPER: '综合柜员', ACCOUNTANT: '会计记账员', ACCOUNTANT_CHIEF: '会计主管',
  LOAN_OFFICER: '客户经理', RISK_MANAGER: '风险经理', BRANCH_MANAGER: '支行行长', TEACHER: '教师', ADMIN: '系统管理员',
};
const roleCn = (r) => ROLE_CN[r] || r || '—';
const taskTag = (st, label) => {
  const cls = { PENDING: 'warn', IN_PROGRESS: 'info', SUBMITTED: 'warn', SCORED: 'ok', NOT_ASSIGNED: '' }[st] || '';
  return `<span class="tag ${cls}">${esc(label || STATUS_CN[st] || st || '未开始')}</span>`;
};
const isStudentBiz = (me = S.me) => !!(me && ['TELLER', 'TELLER_SUPER', 'ACCOUNTANT', 'ACCOUNTANT_CHIEF', 'LOAN_OFFICER', 'RISK_MANAGER', 'BRANCH_MANAGER'].includes(me.role));
const tag = (s, text) => { const m = TAGMAP[s] || ['', s]; return `<span class="tag ${m[0]}">${esc(text || m[1])}</span>`; };
const METHOD_LABEL = { EQUAL_PAYMENT: '等额本息', EQUAL_PRINCIPAL: '等额本金', INTEREST_ONLY: '按月付息、到期还本' };

/* ===================== v2.2 体验打磨：术语中文化 / 危险二次确认 / 统一空状态引导 ===================== */
// 补全各业务模块可能直接暴露给学生的英文状态码，统一走 tag() 显示中文
Object.assign(TAGMAP, {
  CHECKED_IN: ['info', '已签到'], TAKEN: ['ok', '已领现金箱'], BOX_OPEN: ['ok', '现金箱开启'],
  CLOSED_BOX: ['', '现金箱已上缴'], DRAFT: ['warn', '草稿'], RUNNING: ['info', '批处理中'],
  SUCCESS: ['ok', '成功'], DONE: ['ok', '完成'], VOID: ['bad', '已作废'], RETURNED: ['warn', '已退回'],
  SOLD: ['info', '已出售'], STOP_PAY: ['bad', '挂失止付'], EXPIRED: ['', '已到期'], LOCKED: ['warn', '已锁定'],
  UNLOCKED: ['', '未锁定'], PERSONAL: ['', '个人客户'], CORPORATE: ['', '对公客户'], CORP: ['', '对公客户'],
  MALE: ['', '男'], FEMALE: ['', '女'], DEBIT_DIR: ['', '借方'], CREDIT_DIR: ['', '贷方'],
  WAIT: ['warn', '待处理'], PROCESSING: ['info', '处理中'], CANCELED: ['', '已取消'],
});
// 业务码 / 科目号 / 步骤码的中文教学解释（面向学生，避免只看到 9011、DEP_SLIP 等代码）
const CODE_CN = {
  '9011': '重要空白凭证（表外科目：只登记凭证份数的收入/付出与结存，不进表内借贷总账）',
  '9013': '银行承兑汇票表外登记科目',
  DEPOSIT: '现金存款', WITHDRAW: '现金取款', TRANSFER: '账户转账',
  DEP_SLIP: '个人存款凭条', WD_SLIP: '个人取款凭条', TRF_VOUCHER: '转账凭证',
  CASHBOX_TAKE: '领用现金箱', VOUCHER_TAKE: '领用重要空白凭证', CUSTOMER_QUERY: '主动查询客户',
  PERSONAL: '个人客户', CORPORATE: '对公客户',
};
const codeCn = (c) => CODE_CN[c] || c || '—';
const isTeacher = () => String((S.me && S.me.scope) || '').toUpperCase() === 'TEACHER';

// 统一危险操作二次确认（红色主按钮，返回 Promise<boolean>；表单填写类提交不必使用）
function confirmDanger(o = {}) {
  return new Promise((resolve) => {
    const title = o.title || '请确认操作';
    const okText = o.okText || '确认执行';
    const cancelText = o.cancelText || '再想想';
    const body = `<div class="confirm-danger">
      <div class="cd-ico">${o.icon || '⚠️'}</div>
      <div class="cd-text">
        <div class="cd-title">${esc(title)}</div>
        <div class="cd-body">${o.html || esc(o.text || '该操作会改变业务数据，请确认是否继续。')}</div>
        ${o.tip ? `<div class="cd-tip">${esc(o.tip)}</div>` : ''}
      </div></div>`;
    openModal(title, body,
      `<button class="btn" data-cancel>${esc(cancelText)}</button><button class="btn danger" data-ok>${esc(okText)}</button>`,
      (host, close) => {
        const done = (v) => { close(); resolve(v); };
        host.querySelector('[data-cancel]').onclick = () => done(false);
        host.querySelector('[data-ok]').onclick = () => done(true);
        host.querySelector('.modal-mask').addEventListener('mousedown', (e) => { if (e.target.classList.contains('modal-mask')) done(false); });
        setTimeout(() => { const b = host.querySelector('[data-ok]'); if (b) b.focus(); }, 30);
      });
  });
}

// 统一“空业务页”引导组件：一句话说明 + 对应实训任务 E 编号 + 行动按钮
function guideEmpty(o = {}) {
  const tasks = (o.tasks || []).map((t) => `<span class="eg-task"><b>${esc(t.code)}</b>${esc(t.label || '')}</span>`).join('');
  const acts = (o.actions || []).map((a) => `<button class="btn sm ${a.primary ? 'primary' : ''}" onclick="go('${a.route}')">${esc(a.label)}</button>`).join('');
  return `<div class="empty-guide">
    <div class="eg-ico">${o.icon || '🧭'}</div>
    <div class="eg-main">
      <div class="eg-title">${esc(o.title || '当前还没有业务数据')}</div>
      ${o.desc ? `<div class="eg-desc">${o.desc}</div>` : ''}
      ${tasks ? `<div class="eg-tasks"><span class="eg-tl">对应实训任务</span>${tasks}</div>` : ''}
      ${acts ? `<div class="eg-actions">${acts}</div>` : ''}
      ${o.tip ? `<div class="eg-tip">${o.tip}</div>` : ''}
    </div></div>`;
}

// 按“路由 + 空态文案关键词”把各业务页裸“暂无…”自动升级为引导卡（只扫 #view，不影响弹窗内小空表）
const GUIDE_RULES = [
  { routes: ['loans'], test: /暂无贷款记录|暂无在贷贷款/, icon: '¥', title: '还没有贷款业务数据',
    desc: '贷款完整流程为“申请 → 四眼审批 → 放款 → 还款计划 → 还款 → 逾期五级分类 → 拨备计提”，需客户经理、主管/风险、综合柜员等岗位协作。',
    tasks: [{ code: 'E09', label: '贷款申请与四眼审批' }, { code: 'E10', label: '放款与还款' }, { code: 'E20', label: '审查审批与担保' }] },
  { routes: ['txns'], test: /没有符合条件的交易|暂无交易/, icon: '≡', title: '当前条件下还没有交易流水',
    desc: '完成现金存款、取款、转账等柜面交易后，流水会实时出现在这里；可先放宽上方筛选条件。',
    tasks: [{ code: 'E03', label: '现金存款' }, { code: 'E04', label: '现金取款' }, { code: 'E05', label: '账户转账' }] },
  { routes: ['accounting'], test: /暂无记账数据|该科目暂无发生额|本期无收入费用|该期间无/, icon: '∑', title: '该期间还没有记账数据',
    desc: '会计分录由柜面交易、结息、手续费、日终批处理等业务自动生成；先办理几笔业务或完成日终，再回到会计报表查看。',
    tasks: [{ code: 'E03', label: '现金存取转' }, { code: 'E07', label: '柜员日终轧账' }] },
  { routes: ['compliance'], test: /暂无大额\/可疑|今日尚无对账|暂无结息记录/, icon: '⚖', title: '暂无合规 / 对账 / 结息记录',
    desc: '大额与可疑交易由系统按阈值扫描或在业务中产生；现金/存款对账与季度结息可在本页对应页签手动执行（教学演示）。',
    tasks: [{ code: 'E11', label: '反洗钱大额可疑核查' }, { code: 'E03', label: '现金存款' }] },
  { routes: ['trade'], test: /暂无票据|暂无贷记卡|暂无代发批次/, icon: '▣', title: '暂无票据 / 银行卡 / 代发业务',
    desc: '票据承兑贴现、贷记卡发卡用卡、企业代发工资均为独立实训任务，按任务委托书的岗位与步骤办理后数据会显示在这里。',
    tasks: [{ code: 'E12', label: '票据承兑与贴现' }, { code: 'E13', label: '贷记卡发卡与用卡' }, { code: 'E14', label: '代理业务与凭证缴回' }] },
  { routes: ['ops'], test: /暂无交接记录|暂无领用凭证|暂无授权记录|暂无待复核客户/, icon: '⛨', title: '暂无运营内控记录',
    desc: '尾箱交接、重要空白凭证领用/缴回/作废、5 万元以上大额授权、客户身份识别（KYC）复核都会在此留痕。',
    tasks: [{ code: 'E01', label: '签到领箱领凭证' }, { code: 'E15', label: '支票出售闭环' }, { code: 'E18', label: '银行卡密码安全' }] },
  { routes: ['settle'], test: /暂无结算业务|暂无交换批次|暂无定期存单|暂无代扣协议/, icon: '▤', title: '暂无支付结算 / 定期 / 代扣数据',
    desc: '汇兑结算、票据交换清算、定期存款、代扣协议等业务对应支付结算与代理业务实训，可按任务步骤发起。',
    tasks: [{ code: 'E28', label: '单位结算账户与支付结算' }, { code: 'E14', label: '代理业务' }] },
  { routes: ['aging'], test: /暂无在贷业务/, icon: '⏱', title: '暂无贷款，无法分层',
    desc: '发放贷款并经过到期/逾期后，这里会按未逾期、1–90、91–180、181–360、360 天以上五档统计笔数、余额与占比，并联动五级分类。',
    tasks: [{ code: 'E10', label: '放款与还款' }, { code: 'E23', label: '贷后检查与不良处置' }] },
  { routes: ['risk'], test: /暂无预警/, icon: '⚠', title: '暂无风险预警',
    desc: '可点击右上角“扫描最近交易”按内置阈值（单笔大额现金、单日累计、短时高频等）生成预警，再由风险岗位受理、核查、处置，全过程写审计日志。',
    tasks: [{ code: 'E11', label: '大额可疑交易核查' }, { code: 'E23', label: '贷后预警处置' }], actions: [] },
  { routes: ['classroom'], test: /暂无已发布测验|暂无竞赛|暂无不及格记录/, icon: '🎯', title: '这里还没有测验 / 竞赛 / 补考数据',
    desc: '教师可在本页“题库与测验”页签点击“组卷 / 随机抽题”并发布到班级；学生发布后即可在线作答，系统自动判分并回写任务成绩。',
    tasks: [], actions: [], tip: '学生侧：请等待老师发布测验，或先到“情景实训 / 实训任务中心”完成其他内容。' },
  { routes: ['market'], test: /尚未导入数据/, icon: '◔', title: '上市银行面板数据尚未导入',
    desc: '系统已内置 42 家 A 股上市银行 2007—2025 年面板数据；若此处为空，可由教师/管理员在本页执行一次导入。',
    tasks: [{ code: 'E08', label: '上市银行同业指标分析' }, { code: 'E26', label: '120 家银行控制变量分析' }] },
  { routes: ['reports'], test: /尚未生成报表快照/, icon: '📊', title: '尚未生成报表快照',
    desc: '完成日终轧账与总账试算平衡后，可在本页生成试算平衡表或资产负债/损益报表快照，快照冻结存档、不受后续账务影响。',
    tasks: [{ code: 'E07', label: '柜员日终轧账' }] },
];

function enhanceEmptyGuides() {
  const view = $('#view');
  if (!view) return;
  const route = S.route;
  const fired = new Set(); // v2.2 同一引导规则在同一页只渲染一次，避免多个空表出现重复引导卡
  Array.from(view.querySelectorAll('.empty')).forEach((el) => {
    if (el.closest('.empty-guide')) return;
    const txt = el.textContent || '';
    for (let ri = 0; ri < GUIDE_RULES.length; ri++) {
      const rule = GUIDE_RULES[ri];
      if (fired.has(ri)) continue;
      if (rule.routes && !rule.routes.includes(route)) continue;
      if (rule.test && !rule.test.test(txt)) continue;
      const acts = rule.actions || (isTeacher() ? [
        { route: 'teacher', label: '去布置任务', primary: true },
        { route: 'gradebook', label: '开课包与成绩册' },
      ] : [
        { route: 'tasks', label: '去实训任务', primary: true },
        { route: 'learn', label: '去学习中心' },
      ]);
      el.outerHTML = guideEmpty({ ...rule, actions: acts });
      fired.add(ri);
      break;
    }
  });
  maybeTeacherMonitorNote();
}

const TEACHER_MONITOR_ROUTES = ['loans', 'trade', 'settle', 'compliance', 'ops', 'aging', 'risk', 'txns', 'voucherMgmt'];
function maybeTeacherMonitorNote() {
  if (!isTeacher() || !TEACHER_MONITOR_ROUTES.includes(S.route)) return;
  const view = $('#view');
  if (!view || view.querySelector('.teacher-monitor-note')) return;
  const note = document.createElement('div');
  note.className = 'alert info teacher-monitor-note mt14';
  note.innerHTML = '👩‍🏫 <b>教师只读监控视角：</b>本页用于查看全班业务，批处理类按钮仅用于课堂教学演示；学生柜面办理请由学生 / 主管岗位账号操作，避免污染演示数据。';
  const head = view.querySelector('.page-head');
  if (head && head.nextSibling) view.insertBefore(note, head.nextSibling);
  else view.prepend(note);
}

/* ---------------- v2.3 教师写操作硬隔离：友好引导弹窗 + 业务按钮收敛（后端为最终闸门） ---------------- */
function showTeacherBlockedModal(serverMsg) {
  if (document.querySelector('.teacher-blocked-modal')) return; // 同一屏只保留一个引导弹窗
  const acc = (u, d) => `<span style="display:block"><b style="color:#1f4e9c">${u}</b>　${d}</span>`;
  const body = `
  <div style="line-height:1.7">
    <div style="text-align:center;font-size:34px;line-height:1;margin:2px 0 8px">🔒</div>
    <p style="margin:0 0 8px"><b>教师账号为「教学组织 · 学情评价 · 只读业务监控」视角，不能办理学生 / 主管岗位的单笔柜面、客户与信贷业务。</b></p>
    <p class="small" style="color:#8a5a00;background:#fff7e6;border:1px solid #ffe1a8;border-radius:8px;padding:8px 10px;margin:0 0 10px">${esc(serverMsg || '该操作属于学生岗位业务，教师账号已被后端统一拦截。')}</p>
    <div style="background:#f6f8fb;border:1px solid #e3e8f0;border-radius:10px;padding:10px 12px;margin-bottom:10px">
      <div style="font-weight:600;margin-bottom:6px">如需课堂演示完整办理流程，请退出后改用对应岗位账号登录（密码均为 <code>Bank@123</code>）：</div>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:5px 16px;font-size:13px">
        ${acc('teller01', '综合柜员：存取款 / 转账 / 凭证 / 现金箱')}
        ${acc('loan01', '信贷岗：贷款申请 / 审批 / 放款 / 还款')}
        ${acc('chief01', '会计主管：授权 / 清算 / 日终')}
        ${acc('risk01', '风险岗：风险扫描 / 预警核查')}
        ${acc('stu2201001', '学生账号：实训任务 / 测验 / 作业提交')}
      </div>
    </div>
    <p class="small" style="margin:0;color:#6b7280">教师仍可正常使用：布置 / 发布任务、组卷与测验、班级与考勤、成绩调整、学情报告，以及带“教学 · ”前缀的贷款五级分类、拨备、计息、对账、清算、关账等课堂批量演示。</p>
  </div>`;
  openModal('教师账号为教学监控视角', body,
    '<button class="btn primary" data-close>我知道了</button>',
    (host) => { const m = host.querySelector('.modal'); if (m) m.classList.add('teacher-blocked-modal'); });
}

// 仅在教师“业务监控”类页面收敛学生单笔办理按钮；教学批量 / 状态筛选 / 只读查看一律豁免，避免误伤
const TEACHER_BIZ_HIDE_ROUTES = TEACHER_MONITOR_ROUTES;
const TEACHER_BIZ_SAFE_RE = /(批处理|批量|计提|拨备|计息|结息|利息|对账|清算|清分|锁定|结账|关账|开门|日终|发布|布置|考勤|补考|快照|教学|导出|刷新|查询|搜索|重置|返回|详情|查看|展开|收起|上一页|下一页|全网点|汇总|统计|报表|模板|下载|打印|筛选|全部|记录|已签发|已承兑|已贴现|待承兑|待贴现|已拒绝|已批准|已放款|已还款|已开户|已挂失|已冻结|已销户|待审批|待放款|待还款)/;
const TEACHER_BIZ_GENERIC_RE = /^(存款|取款|支取|转账|汇款|开户|开卡|还款|放款|批准|审批|拒绝|签发|承兑|贴现|付款|消费|签约|代发|领用|交接|激活|挂失|冻结|解冻|销户|销卡|入库|报名|复核|审核|核查|冲正|出售|止付|核销|缴回|作废)$/;
const TEACHER_BIZ_SPECIFIC_RE = /(申请贷款|贷款申请|新增贷款|发起贷款|审批通过|确认还款|还款登记|确认放款|发放贷款|批准申请|拒绝申请|签发票据|新增签发|承兑票据|确认承兑|申请贴现|确认贴现|票据付款|发起付款|新增付款|消费记账|新增消费|刷卡消费|代扣签约|新增签约|发起签约|代发工资|新增代发|发起代发|凭证领用|领用凭证|现金交接|交接确认|发起交接|新增交接|提交答卷|交卷|提交作业|开始任务|重做|重新作答|重新开始|卡片激活|激活卡片|凭证入库|入库登记|新建客户|新增客户|客户建档|支票核验|支票校验|开票申请|申请开票|受理结算|信用卡申请|申请信用卡|挂失止付|支票核销|缴回作废|凭证出售|支票出售)/;
function enhanceTeacherBizUi() {
  if (!isTeacher()) return;
  if (!TEACHER_BIZ_HIDE_ROUTES.includes(S.route)) return;
  if (S.route === 'voucherMgmt') return; // 凭证管理模块自带教师只读横幅与提交入口隐藏，避免全局规则误藏其业务浏览 Tab
  const view = $('#view');
  if (!view) return;
  view.querySelectorAll('button:not([data-t-hidden])').forEach((b) => {
    const txt = (b.textContent || '').replace(/\s+/g, '');
    if (!txt || txt.length > 12) return; // 只收敛短动作按钮，避开长文本 / 表格复杂控件
    if (TEACHER_BIZ_SAFE_RE.test(txt)) return; // 教学批量、状态筛选、通用安全词优先豁免
    if (TEACHER_BIZ_SPECIFIC_RE.test(txt) || TEACHER_BIZ_GENERIC_RE.test(txt)) {
      b.dataset.tHidden = '1';
      b.style.display = 'none';
    }
  });
}
let _teacherUiObserved = false;
function ensureTeacherUiObserver() {
  if (_teacherUiObserved) return;
  const view = $('#view');
  if (!view || typeof MutationObserver === 'undefined') return;
  _teacherUiObserved = true;
  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; try { enhanceTeacherBizUi(); } catch (e) { /* 忽略收敛异常 */ } });
  }).observe(view, { childList: true, subtree: true }); // 只听节点增删；自身改 style/dataset 不触发，避免循环
}

/* ---------------------------------------------------------------- 登录 */
function showLogin() {
  S.me = null; S.helperData = null;
  const th = document.getElementById('taskHelper');
  if (th) th.innerHTML = '';
  const bh = document.getElementById('bannerHost');
  if (bh) bh.innerHTML = '';
  $('#app').style.display = 'none';
  $('#login').style.display = 'grid';
}

async function doLogin(u, p, tenant) {
  const err = $('#loginErr');
  err.style.display = 'none';
  $('#loginBtn').disabled = true;
  try {
    const tn = tenant || ($('#tenantSel') ? $('#tenantSel').value : '');
    const res = await api('/login', { method: 'POST', body: { username: u, password: p, tenant: tn } });
    S.me = res.user;
    localStorage.removeItem('bp_pw_banner_off');
    await boot();
  } catch (e) {
    err.textContent = e.message;
    err.style.display = 'flex';
  } finally {
    $('#loginBtn').disabled = false;
  }
}

$('#loginForm').addEventListener('submit', (e) => {
  e.preventDefault();
  doLogin($('#username').value.trim(), $('#password').value);
});
document.querySelectorAll('.demo-accounts button').forEach((b) => {
  b.onclick = () => {
    $('#username').value = b.dataset.u;
    $('#password').value = b.dataset.p;
    doLogin(b.dataset.u, b.dataset.p);
  };
});

/* ---------------------------------------------------------------- 导航 */
const NAV = {
  // v2.1 信息架构：学生按“任务主线 → 柜面操作 → 账务查询 → 学习拓展”组织，常用项前置；
  // 所有路由 key 与权限过滤保持不变，仅调整分组/顺序/角色化标签，不删除任何功能。
  student: [
    { group: '我的实训', items: [
      ['dashboard', '首页工作台', '▦'], ['tasks', '实训任务中心', '✓'], ['scenarios', '情景实训', '🎭'],
      ['learn', '学习中心（16章）', '📚'], ['classroom', '班级测验与竞赛', '🎯'],
      ['practical', '尽调审查工作台', '📝'], ['help', '帮助与知识库', '?']] },
    {
      group: '柜面业务', items: [
        ['teller', '营业准备（签到领箱）', '◷'], ['customers', '客户管理', '☺'], ['accounts', '账户管理', '▤'],
        ['deposit', '现金存款', '＋'], ['withdraw', '现金取款', '－'], ['transfer', '账户转账', '⇄'],
        ['voucherMgmt', '凭证管理', '▧'], ['loans', '贷款业务', '¥'], ['trade', '票据与信用卡', '▣'],
        ['settle', '支付结算', '▤'], ['txns', '交易流水', '≡'],
      ]
    },
    { group: '账务与查询', items: [['dayend', '日终轧账', '◫'], ['accounting', '会计核算中心', '∑'],
      ['gl', '总账中心（查询）', '📚'], ['compliance', '合规与对账', '⚖'], ['ops', '运营内控', '⛨'],
      ['aging', '贷款逾期分层', '⏱'], ['risk', '风险预警中心', '⚠']] },
    { group: '学习与拓展', items: [['handbook', '学习手册（16章查阅）', '📖'],
      ['market', '上市银行分析', '◔'], ['panorama', '行业全景分析', '🏦']] },
  ],
  // v2.1 教师按“一堂课时间线”组织：今日课堂 → 教学组织 → 学情评价 → 业务监控(只读) → 数据资料。
  teacher: [
    { group: '今日课堂', items: [
      ['dashboard', '首页 · 开课向导', '▦'], ['teller', '开门与网点营业', '◷'],
      ['teacher', '布置任务与评分', '✓'], ['gradebook', '开课包与成绩册', '📊'], ['dayend', '日终与班后结账', '◫']] },
    { group: '教学组织', items: [
      ['classroom', '班级考勤·测验·竞赛', '🎯'], ['scenarios', '情景实训', '🎭'], ['practical', '尽调审查批阅', '📝'],
      ['qimport', '题库批量导入', '📥'], ['learn', '学习内容预览', '📚'], ['handbook', '学习手册（查阅）', '📖']] },
    { group: '学情评价', items: [['teach', '教学分析与报告', '🎓'], ['txns', '交易流水监控', '≡']] },
    { group: '业务监控（只读）', items: [
      ['loans', '贷款业务监控', '¥'], ['trade', '票据与信用卡', '▣'], ['settle', '支付结算监控', '▤'],
      ['voucherMgmt', '凭证管理', '▧'], ['compliance', '合规与对账', '⚖'], ['ops', '运营内控', '⛨'],
      ['aging', '贷款逾期分层', '⏱'], ['risk', '风险预警中心', '⚠']] },
    { group: '数据与资料', items: [
      ['market', '上市银行分析', '◔'], ['accounting', '会计报表', '∑'], ['reports', '报表中心', '📊'],
      ['gl', '总账中心', '📚'], ['panorama', '行业全景分析', '🏦'], ['help', '帮助与知识库', '?']] },
  ],
  admin: [
    { group: '工作台', items: [['dashboard', '首页工作台', '▦']] },
    { group: '系统管理', items: [['admin', '系统管理中心', '⚙'], ['tenants', '教学环境', '🏫'], ['audit', '审计日志', '☰']] },
    { group: '业务监控', items: [['loans', '贷款业务', '¥'], ['trade', '票据与信用卡', '▣'], ['settle', '支付结算', '▤'], ['compliance', '合规与对账', '⚖'], ['ops', '运营内控', '⛨']] },
    { group: '数据与分析', items: [['market', '上市银行分析', '◔'], ['txns', '交易流水', '≡'], ['accounting', '会计报表', '∑'], ['reports', '报表中心', '📊'], ['gl', '总账中心', '📚'], ['risk', '风险预警中心', '⚠'], ['aging', '贷款逾期分层', '⏱']] },
    { group: '其他', items: [['help', '帮助与知识库', '?']] },
  ],
};

function buildNav() {
  const scope = (S.me.scope || 'STUDENT').toLowerCase();
  const conf = NAV[scope] || NAV.student;
  let html = '';
  conf.forEach((g) => {
    html += `<div class="group">${esc(g.group)}</div>`;
    g.items.forEach(([k, label, icon]) => {
      if (k === 'audit' && !canPerm('audit.view')) return;
      if (k === 'loans' && !canPerm('loan.view')) return;
      if (k === 'compliance' && !canPerm('aml.view') && !canPerm('recon.view') && !canPerm('aml.report')) return;
      if (k === 'trade' && !canPerm('bill.view') && !canPerm('credit.view') && !canPerm('agent.view')) return;
      if (k === 'ops' && !canPerm('cash.handover') && !canPerm('voucher.query') && !canPerm('kyc.review') && !canPerm('auth.approve')) return;
      if (k === 'teach' && !canPerm('score') && !canPerm('teach.mode')) return;
      if (k === 'settle' && !canPerm('settle.view') && !canPerm('term.view') && !canPerm('debit.view')) return;
      if (k === 'classroom' && !canPerm('quiz.view') && !canPerm('contest.view') && !canPerm('attendance.view') && !canPerm('class.manage') && !canPerm('score')) return;
      if (k === 'reports' && !canPerm('report.view')) return;
      if (k === 'gl' && !canPerm('report.view')) return;
      if (k === 'risk' && !canPerm('risk.view')) return;
      if (k === 'aging' && !canPerm('loan.view')) return;
      if (k === 'voucherMgmt' && (S.me.scope || 'STUDENT').toUpperCase() !== 'TEACHER' && !canPerm('voucher.query') && !canPerm('account.view') && S.me.role !== 'ADMIN') return;
      if (k === 'tenants' && !canPerm('tenant.manage')) return;
      html += `<a data-route="${k}" class="${S.route === k ? 'active' : ''}"><span class="ico">${icon}</span>${esc(label)}</a>`;
    });
  });
  $('#nav').innerHTML = html;
  $('#nav').querySelectorAll('a').forEach((a) => { a.onclick = () => go(a.dataset.route); });
}

function canPerm(p) {
  if (!S.me) return false;
  if (S.me.permissions.includes('*')) return true;
  if (S.me.permissions.includes(p)) return true;
  const head = p.split('.')[0];
  return S.me.permissions.includes(head + '.*');
}

const ROUTE_TITLES = { dashboard: '首页工作台' };
Object.keys(NAV).forEach((k) => NAV[k].forEach((g) => g.items.forEach(([rk, rl]) => { if (!ROUTE_TITLES[rk]) ROUTE_TITLES[rk] = rl; })));
ROUTE_TITLES.classroom = '班级考勤与测验竞赛';
const routeTitle = (r) => ROUTE_TITLES[r] || '首页工作台';

function go(route) {
  if (!PAGES[route]) route = 'dashboard';
  S.route = route;
  const targetHash = '#' + route;
  if (location.hash !== targetHash) {
    try { history.pushState(null, '', targetHash); } catch (e) { location.hash = route; }
  }
  buildNav();
  $$('.sidebar').forEach((s) => s.classList.remove('open'));
  return render();
}

function onHashChanged() {
  const h = (location.hash || '').replace(/^#/, '').split('?')[0];
  if (!h || h === S.route) return;
  S.route = ROUTE_TITLES[h] ? h : 'dashboard';
  buildNav();
  render();
}
window.addEventListener('hashchange', onHashChanged);
window.addEventListener('popstate', onHashChanged);

function $$(sel) { return Array.from(document.querySelectorAll(sel)); }

/* ---------------------------------------------------------------- 壳 */
function updateShell() {
  const me = S.me;
  const day = { OPEN: '营业中', CLOSED: '未开门', CLOSED_DAYEND: '已结账' }[me.day_status] || me.day_status;
  $('#chipDay').innerHTML = `营业日 <b>${esc(me.business_date)}</b> · ${esc(day)}`;
  $('#chipBranch').textContent = me.branch_name || '总行';
  $('#avatar').textContent = (me.real_name || '?').slice(0, 1);
  $('#whoami').textContent = `${me.real_name}（${me.role_name}${me.teller_no ? ' ' + me.teller_no : ''}）`;
  $('#footOrg').textContent = me.branch_name || '总行';
  $('#footTeller').textContent = `柜员 ${me.teller_no || '—'}`;
  $('#footDate').textContent = `营业日 ${me.business_date} · ${day}`;
  if ($('#crumb')) $('#crumb').textContent = routeTitle(S.route);
}

function renderBanners() {
  const host = $('#bannerHost');
  if (!host) return;
  const items = [];
  if (S.me && S.me.must_change_pw && !localStorage.getItem('bp_pw_banner_off')) {
    items.push(`<div class="top-banner info" id="pwBanner">
      <span>💡 <b>首次登录提示：</b>默认密码仍可正常使用。为了不打断你的实训，系统不再弹窗强制改密；你可以随时修改，也可以先直接开始上课。</span>
      <span style="flex:1"></span>
      <button class="btn sm primary" id="bnPwYes">立即修改密码</button>
      <button class="btn sm" id="bnPwNo">暂不修改（本机不再提示）</button></div>`);
  }
  host.innerHTML = items.join('');
  if ($('#bnPwYes')) $('#bnPwYes').onclick = () => changePwdModal(false);
  if ($('#bnPwNo')) $('#bnPwNo').onclick = () => { localStorage.setItem('bp_pw_banner_off', '1'); renderBanners(); };
}

async function boot() {
  $('#login').style.display = 'none';
  $('#app').style.display = 'grid';
  const hash = (location.hash || '').replace('#', '').split('?')[0];
  S.route = (hash && ROUTE_TITLES[hash]) ? hash : 'dashboard';
  updateShell();
  buildNav();
  renderBanners();
  $('#btnLogout').onclick = async () => { try { await api('/logout', { method: 'POST', body: {} }); } catch (e) {} showLogin(); };
  $('#btnPwd').onclick = () => changePwdModal(false);
  await render();
}

function changePwdModal(forced) {
  openModal('修改登录密码', `
    <div class="alert warn small">${forced ? '这是演示账号的首次登录，建议立即修改默认密码；教学中也可先点“取消”稍后修改。' : '为保障账号安全，建议定期修改密码。'}</div>
    <div class="form-grid mt14">
      <div class="field full"><label>原密码</label><input id="pw0" type="password"></div>
      <div class="field full"><label>新密码（至少 8 位）</label><input id="pw1" type="password"></div>
      <div class="field full"><label>确认新密码</label><input id="pw2" type="password"></div>
    </div>`, `<button class="btn" data-close>取消</button><button class="btn primary" id="pwOk">确认修改</button>`,
  (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    $('#pwOk', host).onclick = async () => {
      if ($('#pw1', host).value !== $('#pw2', host).value) return toast('两次输入的新密码不一致', 'err');
      try {
        await api('/change-password', { method: 'POST', body: { old_password: $('#pw0', host).value, new_password: $('#pw1', host).value } });
        toast('密码修改成功');
        S.me.must_change_pw = false;
        close();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

/* ---------------------------------------------------------------- 路由渲染 */
const PAGES = {};

function closeAllModals() {
  const host = $('#modalHost');
  if (host && host.innerHTML.trim()) host.innerHTML = '';
}
let _shellSyncing = false;
async function syncShell() {
  // v2.1：静默拉取最新 /me 刷新顶栏，保证开门/签到/领箱/日终后顶栏与页内状态一致；不触发重渲染。
  if (_shellSyncing || !S.me) return;
  _shellSyncing = true;
  try { const me = await api('/me'); S.me = me; updateShell(); } catch (e) { /* 离线或未登录时忽略 */ } finally { _shellSyncing = false; }
}

async function render() {
  if (!PAGES[S.route]) S.route = 'dashboard';
  const fn = PAGES[S.route] || PAGES.dashboard;
  const view = $('#view');
  if ($('#crumb')) $('#crumb').textContent = routeTitle(S.route);
  if (S._renderedRoute !== S.route) {
    S._renderedRoute = S.route;
    closeAllModals(); // v2.1：路由真正变化时关闭全局弹窗，避免客户档案等跨页遮挡业务表单与回单
    const mw = $('#mainWrap');
    if (mw) mw.scrollTop = 0;
  }
  view.innerHTML = '<div class="loading">加载中…</div>';
  try {
    await fn(view);
  } catch (e) {
    view.innerHTML = `<div class="alert bad">页面加载失败：${esc(e.message)}</div>`;
  }
  if ($('#crumb')) $('#crumb').textContent = routeTitle(S.route);
  try { enhanceEmptyGuides(); } catch (e) { /* v2.2 引导增强异常不阻塞页面 */ }
  try { enhanceTeacherBizUi(); ensureTeacherUiObserver(); } catch (e) { /* v2.3 教师按钮收敛异常不阻塞页面 */ }
  renderBanners();
  scheduleHelperRefresh();
  syncShell();
}

/* ---------------------------------------------------------------- 首页 */
PAGES.dashboard = async (view) => {
  const [d, me] = await Promise.all([api('/dashboard'), api('/me')]);
  S.me = me; updateShell();
  const cards = d.cards.map((c, i) => `<div class="card stat ${i === 0 ? 'accent' : ''}">
      <div class="label">${esc(c.label)}</div>
      <div class="value">${typeof c.value === 'number' ? num(c.value) : esc(c.value)}<small>${esc(c.unit || '')}</small></div>
    </div>`).join('');

  if (me.role === 'TEACHER' || me.role === 'ADMIN') {
    const [bdDay, subB, allB] = await Promise.all([
      api('/classroom/day-board').catch(() => null),
      api('/tasks/board?status=SUBMITTED').catch(() => ({ items: [], summary: { submitted: 0 } })),
      api('/tasks/board').catch(() => ({ items: [], summary: {} })),
    ]);
    const isOpen = bdDay && bdDay.day_status === 'OPEN';
    const openBanner = bdDay ? (isOpen
      ? `<div class="alert ok flex" style="align-items:center;gap:10px"><div><b>网点营业中</b> · 营业日 ${esc(bdDay.business_date)} · 当前在班柜员 ${bdDay.checked_in_count} 人。学生可正常签到与办理业务。</div><span style="flex:1"></span><button class="btn sm" id="dashGoConsole">开课与签到实况</button></div>`
      : `<div class="alert warn flex" style="align-items:center;gap:10px;flex-wrap:wrap"><div><b>网点当前${bdDay.day_status === 'CLOSED_DAYEND' ? '已日终结账' : '未开门'}</b>，学生暂时无法签到！点击右侧按钮一键${bdDay.day_status === 'CLOSED_DAYEND' ? '开启下一营业日（自动顺延日期）' : '开启本营业日'}。</div><span style="flex:1"></span><button class="btn primary sm" id="dashQuickOpen">一键${bdDay.day_status === 'CLOSED_DAYEND' ? '开启下一营业日' : '开门'}</button></div>`) : '';
    const subRows = subB.items || [];
    view.innerHTML = `
      <div class="page-head"><div><h1>${esc(me.real_name)}，${greeting()}</h1>
        <div class="sub">${esc(me.role_name)} · ${esc(me.branch_name)} · 教师教学工作台（开课 → 布置 → 跟做监控 → 复核评分）</div></div>
        <span class="spacer"></span>
        <button class="btn primary" id="dashAssignBtn">＋ 布置课堂任务</button>
        <button class="btn" onclick="go('teacher')">全部进度与评分</button></div>
      ${openBanner}
      <div class="grid kpi-grid mt14">${cards}</div>
      <div class="grid cols-4 mt14">
        <div class="card stat accent clickable" id="quickCard1" style="cursor:pointer"><div class="label">第一步 · 开课</div><div class="value" style="font-size:20px">网点开门 / 次日推进</div><div class="small muted mt8">查看各柜员签到与现金箱实况 →</div></div>
        <div class="card stat clickable" id="quickCard2" style="cursor:pointer"><div class="label">第二步 · 布置</div><div class="value" style="font-size:20px">一键布置任务</div><div class="small muted mt8">按班级/学生勾选，支持课程章节模板 →</div></div>
        <div class="card stat ${subRows.length ? 'accent' : ''} clickable" id="quickCard3" style="cursor:pointer"><div class="label">第三步 · 复核</div><div class="value">${subRows.length}<small>份待复核</small></div><div class="small muted mt8">点击处理学生提交的作业 →</div></div>
        <div class="card stat"><div class="label">日终与报告</div><div class="value" style="font-size:18px"><button class="btn sm" id="dashDayendBtn">日终控制台</button> <button class="btn sm" onclick="go('teach')">分析报告</button></div><div class="small muted mt8">成绩 CSV 可在「任务布置与评分」导出</div></div>
      </div>
      <div class="grid cols-2 mt14">
        <div class="card"><div class="hd"><h3>待老师复核的作业</h3><span class="spacer"></span><button class="btn sm" id="dashSubMore">查看全部待复核</button></div><div class="bd tight">
          ${table([
            { title: '学生', render: (r) => `${esc(r.real_name)}<div class="small muted">${esc(r.role_name)}</div>` },
            { title: '任务', render: (r) => `${esc(r.code)} ${esc(r.task_name)}` },
            { title: '步骤', cls: 'num', render: (r) => `${r.done_steps}/${r.total_steps}` },
            { title: '自动分', cls: 'num', render: (r) => money(r.auto_score || 0, 1) },
            { title: '操作', cls: 'right', render: (r) => `<button class="btn sm primary" data-dreview="${r.assignment_id}">复核评分</button>` },
          ], subRows.slice(0, 8), { empty: '暂无待复核作业。学生完成步骤或主动提交后，会集中出现在这里。' })}
        </div></div>
        <div class="card"><div class="hd"><h3>学生任务动态</h3><span class="spacer"></span><span class="small muted">进行中 ${allB.summary.in_progress || 0} · 已评分 ${allB.summary.scored || 0}</span></div><div class="bd tight">
          ${table([
            { title: '学生', render: (r) => esc(r.real_name) },
            { title: '任务', render: (r) => `${esc(r.code)} ${esc(r.task_name)}` },
            { title: '状态', render: (r) => taskTag(r.status, r.status_name) },
            { title: '得分', cls: 'num', render: (r) => money(r.score == null ? r.auto_score : r.score, 1) },
          ], (allB.items || []).filter((x) => x.assignment_id).slice(0, 8), { empty: '还没有学生开始任务。点上方「＋ 布置课堂任务」一键布置给全班。' })}
        </div></div>
      </div>
      <div class="card mt14"><div class="hd"><h3>教学公告与课堂演示账号</h3></div><div class="bd">
        ${d.announcements.map((a) => `<div class="alert info small" style="margin-bottom:8px">${esc(a)}</div>`).join('')}
        <div class="small muted">跨岗位协作提示：E10 放款/E13 贷记卡审批可由会计主管账号 <b>chief01</b>（演示密码 Bank@123）配合完成；学生个人任务不会互相抢分。</div>
      </div></div>`;
    const bindQ = (id, fn) => { if ($(id)) $(id).onclick = fn; };
    bindQ('#dashAssignBtn', () => openAssignModal());
    bindQ('#quickCard2', () => openAssignModal());
    bindQ('#dashGoConsole', () => go('teller'));
    bindQ('#quickCard1', () => go('teller'));
    bindQ('#dashDayendBtn', () => go('dayend'));
    bindQ('#dashDayendBtn', () => go('dayend'));
    bindQ('#dashSubMore', () => { S.teacherFilter = { status: 'SUBMITTED' }; S.teacherTab = 'board'; go('teacher'); });
    bindQ('#quickCard3', () => { S.teacherFilter = { status: 'SUBMITTED' }; S.teacherTab = 'board'; go('teacher'); });
    if ($('#dashQuickOpen')) $('#dashQuickOpen').onclick = async () => {
      try {
        const r = await api('/day/open', { method: 'POST', body: {} });
        toast(`网点已开门，营业日：${r.business_date}${r.advanced_from ? '（已由 ' + r.advanced_from + ' 自动顺延）' : ''}`);
        render();
      } catch (e) { toast(e.message, 'err'); }
    };
    view.querySelectorAll('[data-dreview]').forEach((b) => { b.onclick = () => adjustModal(b.dataset.dreview, () => render()); });
    return;
  }

  // 学生首页：突出“我的实训任务”，显示完整中文岗位与进度，可直接点进任务工作台
  const myStatusLabel = (t) => (t.my_status ? STATUS_CN[t.my_status] || t.my_status : '未开始');
  let banner = '';
  if (d.day_status !== 'OPEN') {
    banner += `<div class="alert warn flex small" style="align-items:center;flex-wrap:wrap"><div>当前网点<b>未开门</b>。你仍可先浏览实训任务、学习业务指引或完成非现金类任务；需要签到和柜面现金交易时请等老师开门。</div><span style="flex:1"></span><button class="btn sm" onclick="go('tasks')">先看实训任务</button></div>`;
  }
  if (d.self_closed) {
    banner += `<div class="alert info flex small" style="align-items:center;flex-wrap:wrap"><div>你本人今日已完成<b>班后结账</b>（不影响其他同学营业）。如需继续办理柜面业务，请到「营业准备」重新签到开班。</div><span style="flex:1"></span><button class="btn sm primary" onclick="go('teller')">去重新签到</button></div>`;
  }
  const taskRows = d.tasks || [];
  view.innerHTML = `
    <div class="page-head"><div><h1>${esc(me.real_name)}，${greeting()}</h1>
      <div class="sub">${esc(me.role_name)}${roleCn(me.role) && roleCn(me.role) !== me.role_name ? '（' + esc(roleCn(me.role)) + '）' : ''} · ${esc(me.branch_name)} · 营业日 ${esc(me.business_date)}</div></div>
      <span class="spacer"></span>
      ${isStudentBiz(me) ? '<button class="btn" onclick="go(\'teller\')">营业准备签到</button><button class="btn primary" onclick="go(\'tasks\')">进入实训任务中心</button>' : ''}
    </div>
    ${banner}
    <div class="grid kpi-grid">${cards}</div>
    <div class="grid cols-2 mt14" style="grid-template-columns: 1.45fr 1fr">
      <div class="card"><div class="hd"><h3>${d.has_assigned_tasks ? '我的实训任务' : '岗位推荐任务（点击“开始”立即进入委托书）'}</h3><span class="spacer"></span>
        <button class="btn sm" onclick="go('tasks')">全部任务与课程章节 →</button></div><div class="bd tight">
        ${table([
          { title: '任务', render: (r) => `<b>${esc(r.code)}</b> ${esc(r.name)}<div class="small muted">${esc(r.chapter || r.course || '')}</div>` },
          { title: '岗位', render: (r) => `<span class="tag">${esc(r.role_name || roleCn(r.role))}</span>` },
          { title: '进度', render: (r) => `${r.done_steps || 0}/${r.step_count || 0}` },
          { title: '状态', render: (r) => taskTag(r.my_status || 'NOT_ASSIGNED', d.has_assigned_tasks ? myStatusLabel(r) : '未开始') },
          { title: '得分', cls: 'num', render: (r) => (r.my_status === 'SCORED' ? `<b>${money(r.my_score || 0, 1)}</b>` : money(r.auto_score || 0, 1)) },
          { title: '操作', cls: 'right', render: (r) => `<button class="btn sm primary" data-gotask="${r.id}">${r.my_status === 'SCORED' ? '查看' : (r.my_status ? '继续' : '开始')}</button>` },
        ], taskRows, { onRow: true, empty: '暂无适合当前岗位的任务' })}
      </div></div>
      <div class="card"><div class="hd"><h3>最近操作</h3></div><div class="bd tight">
        ${table([
          { title: '时间', render: (r) => esc((r.created_at || '').slice(5, 19)) },
          { title: '业务动作', key: 'action' },
          { title: '结果', render: (r) => (r.result === 'OK' ? tag('POSTED', '成功') : tag('FAILED', '拦截')) },
        ], d.recent_ops, { empty: '暂无操作记录' })}</div></div>
    </div>
    <div class="card mt14"><div class="hd"><h3>教学公告与边界说明</h3></div><div class="bd">
      ${d.announcements.map((a) => `<div class="alert info small" style="margin-bottom:8px">${esc(a)}</div>`).join('')}
      <div class="small muted">提示：右下角「跟做助手」会全程显示你当前聚焦任务的进度和下一步指引；同一时间只记一个任务，不会一笔操作勾好几个任务。</div>
    </div></div>`;
  view.querySelectorAll('[data-gotask]').forEach((b) => {
    b.onclick = (e) => { e.stopPropagation(); S.openTaskId = Number(b.dataset.gotask); go('tasks'); };
  });
  view.querySelectorAll('tr[data-row]').forEach((tr) => {
    const t = taskRows[Number(tr.dataset.row)];
    if (t) { tr.style.cursor = 'pointer'; tr.onclick = (e) => { if (e.target.tagName !== 'BUTTON') { S.openTaskId = t.id; go('tasks'); } }; }
  });
};

function greeting() {
  const h = new Date().getHours();
  return h < 11 ? '上午好' : h < 14 ? '中午好' : h < 18 ? '下午好' : '晚上好';
}

/* ---------------------------------------------------------------- 营业准备 */
PAGES.teller = async (view) => {
  if (S.me.role === 'TEACHER' || S.me.role === 'ADMIN') return renderTeacherDayConsole(view);
  const [day, vs, mv, dbd] = await Promise.all([
    api('/day'), api('/teller/vouchers'), api('/teller/cashbox/movements'),
    api('/classroom/day-board').catch(() => ({ self_closed: false })),
  ]);
  const canOpen = canPerm('day.open');
  const cb = day.cashbox;
  const isOpen = day.day_status === 'OPEN';
  const cbReady = !!(cb && cb.status === 'OPEN');
  // v2.1：签到即建立零余额 OPEN 箱（checked_in）；“领用现金”以真实调拨入箱流水 cash_taken 为准，
  // 不再把“箱已 OPEN”误当成“已领用现金”，修复 E01 现金箱步骤死锁与页面/助手指引矛盾。
  const cashTaken = !!day.cash_taken;
  const selfClosed = !!dbd.self_closed || (!cbReady && day.day_status === 'OPEN' && (day.cashbox_status === 'CLOSED' || (cb && cb.status === 'CLOSED')));
  const voucherTouched = (vs.items && vs.items.length > 0) ||
    (vs.stock || []).some((s) => (s.issued_cnt || 0) > 0 || (s.used_cnt || 0) > 0);
  const readyAll = isOpen && day.checked_in && cashTaken && voucherTouched;

  let nextHint = '';
  if (!isOpen) nextHint = '<div class="alert warn">网点尚未开门，签到与领用现金暂不可用。请老师到左侧「今日课堂 · 开课控制台」点击开门；老师开门后点击右上角「刷新营业状态」即可继续。等待期间可先到「学习中心」预习第 1 章。</div>';
  else if (!day.checked_in) nextHint = '<div class="alert info"><b>下一步：柜员签到。</b>请点下方卡片 ② 的「柜员签到」按钮（若刚做完班后结账，此处同样点它重新开班）。</div>';
  else if (!cashTaken) nextHint = '<div class="alert info"><b>下一步：领用现金（对应实训步骤“领用现金箱”，35 分）。</b>卡片 ③ 已预填 50,000 元领用金额，直接点「领用现金」完成尾箱出库；领用后再到右侧领用业务凭条。</div>';
  else if (!voucherTouched) nextHint = '<div class="alert info"><b>最后一步：领用业务凭条。</b>在右侧「凭证库存与领用（本网点）」点击「领用 10 张」领取存款/取款凭条；若某类显示“暂无库存”，改领其他种类或等待主管调拨。</div>';
  else nextHint = '<div class="alert ok flex" style="align-items:center"><b>✓ 营业准备全部就绪：</b>已签到、已领用现金、凭条已领用，可以开始办理柜面业务！<span style="flex:1"></span><button class="btn sm primary" onclick="go(\'tasks\')">进入实训任务中心 →</button></div>';

  view.innerHTML = `
    <div class="page-head"><div><h1>柜面中心 · 营业准备</h1>
      <div class="sub">网点开门（老师） → 柜员签到 → 领用现金（尾箱出库） → 领用凭证，四步完成后方可办理柜面交易</div></div>
      <span class="spacer"></span><button class="btn sm" id="btnRefreshDay">刷新营业状态</button></div>
    ${nextHint}
    <div class="steps">
      <div class="step ${isOpen ? 'done' : ''}"><span class="num">1</span>网点开门</div>
      <div class="step ${day.checked_in ? 'done' : ''}"><span class="num">2</span>柜员签到</div>
      <div class="step ${cashTaken ? 'done' : ''}"><span class="num">3</span>领用现金箱</div>
      <div class="step ${voucherTouched ? 'done' : ''}"><span class="num">4</span>领用凭证</div>
    </div>
    <div class="grid cols-3">
      <div class="card"><div class="hd"><h3>① 网点营业状态</h3></div><div class="bd">
        <dl class="kv"><dt>所属机构</dt><dd>${esc(day.institution.name)}（${esc(day.institution.code)}）</dd>
          <dt>营业日期</dt><dd>${esc(day.business_date)}</dd>
          <dt>状态</dt><dd>${tag(day.day_status, { OPEN: '营业中', CLOSED: '未开门', CLOSED_DAYEND: '已结账' }[day.day_status])}</dd></dl>
        ${canOpen ? `<button class="btn primary mt14" id="btnOpen" ${isOpen ? 'disabled' : ''}>执行网点开门</button>` : '<div class="small muted mt14">说明：网点开门统一由老师在开课控制台操作；未开门期间按钮已锁定。</div>'}
      </div></div>
      <div class="card" style="${isOpen && !day.checked_in ? 'border-color:#60a5fa;box-shadow:0 0 0 3px rgba(59,130,246,.12)' : ''}"><div class="hd"><h3>② 柜员签到</h3></div><div class="bd">
        <dl class="kv"><dt>柜员</dt><dd>${esc(S.me.real_name)} · ${esc(S.me.teller_no || '—')}</dd>
          <dt>岗位</dt><dd>${esc(S.me.role_name)}（${esc(roleCn(S.me.role))}）</dd>
          <dt>签到状态</dt><dd>${day.checked_in ? tag('OPEN', '已签到开班') : (cb && cb.status === 'CLOSED' ? tag('CLOSED', '已班后结账/未开班') : tag('CLOSED', '未签到'))}</dd></dl>
        <button class="btn primary mt14" id="btnCheckin" ${(!isOpen || day.checked_in) ? 'disabled' : ''}>${cb && cb.status === 'CLOSED' ? '重新签到开班' : '柜员签到'}</button>
        ${day.checked_in ? '<div class="small muted mt8">已完成签到；如需结束本人当日营业，请到「日终轧账」执行本人班后结账。</div>' : ''}
      </div></div>
      <div class="card" style="${isOpen && day.checked_in && !cashTaken ? 'border-color:#60a5fa;box-shadow:0 0 0 3px rgba(59,130,246,.12)' : ''}"><div class="hd"><h3>③ 现金箱（尾箱）</h3></div><div class="bd">
        <dl class="kv"><dt>现金箱余额</dt><dd style="font-size:18px;font-weight:700">${money(cb ? cb.balance : 0)} 元</dd>
          <dt>箱状态</dt><dd>${cb ? tag(cb.status === 'OPEN' ? 'OPEN' : 'CLOSED', cb.status === 'OPEN' ? (cashTaken ? '已领用现金·使用中' : '已签到开箱·待领用现金') : '已关闭') : '—（签到后建立）'}</dd></dl>
        <div class="inline mt14">
          <div class="field grow"><label>领用金额（元）</label><input id="cbAmt" type="number" min="0" step="100" value="${cashTaken ? 10000 : 50000}"></div>
          <button class="btn primary" id="btnTake" ${(!isOpen || !day.checked_in) ? 'disabled' : ''}>${cashTaken ? '追加领用' : '领用现金'}</button>
          <button class="btn" id="btnUp" ${(!isOpen || !cbReady) ? 'disabled' : ''}>上缴</button>
        </div>
        <div class="small muted mt8">签到后现金箱为零余额；点「领用现金」完成尾箱出库（对应实训步骤“领用现金箱”），领用后即可办理现金业务；每笔现金交易同步更新现金箱与账户余额。</div>
      </div></div>
    </div>
    <div class="grid cols-2 mt14">
      <div class="card"><div class="hd"><h3>现金箱流水</h3></div><div class="bd tight">
        ${table([
          { title: '时间', render: (r) => esc((r.created_at || '').slice(5, 19)) },
          { title: '方向', render: (r) => (r.direction === 'IN' ? '<span class="tag ok">收入</span>' : '<span class="tag warn">付出</span>') },
          { title: '金额', cls: 'num', render: (r) => money(r.amount) },
          { title: '余额', cls: 'num', render: (r) => money(r.balance_after) },
          { title: '摘要', key: 'reason' },
        ], mv.items, { empty: '今日暂无现金流水' })}</div></div>
      <div class="card"><div class="hd"><h3>凭证库存与领用（本网点）</h3><span class="spacer"></span>${readyAll ? '<span class="tag ok">已备齐</span>' : '<span class="small muted">签到后可领用</span>'}</div><div class="bd tight">
        ${table([
          { title: '凭证种类', render: (r) => `${esc(r.name)}<span class="muted small"> ${esc(r.prefix)}</span>` },
          { title: '在库', cls: 'num', key: 'stock_cnt' },
          { title: '已领用', cls: 'num', key: 'issued_cnt' },
          { title: '已使用', cls: 'num', key: 'used_cnt' },
          { title: '', cls: 'right', render: (r) => {
              const stock = r.stock_cnt || 0;
              const canTake = isOpen && day.checked_in && stock > 0;
              return `<button class="btn sm ${canTake ? 'primary' : ''}" data-take="${esc(r.code)}" ${canTake ? '' : 'disabled'} title="${stock <= 0 ? '本网点暂无该凭证库存，请改领其他种类或等待主管调拨' : '向本人领用 10 张'}">${stock <= 0 ? '暂无库存' : '领用 10 张'}</button>`;
            } },
        ], vs.stock)}</div></div>
    </div>
    <div class="card mt14"><div class="hd"><h3>我的已领用未用凭证（${vs.items.length} 张）</h3></div><div class="bd tight">
      ${table([
        { title: '凭证号', key: 'voucher_no' }, { title: '种类', key: 'type_name' },
      ], vs.items.slice(0, 20), { empty: '尚未领用凭证（办理现金存款需使用存款凭条；未领用时系统会自动从本网点库存分配一张）' })}</div></div>`;

  const refresh = () => render();
  $('#btnRefreshDay').onclick = refresh;
  if ($('#btnOpen')) $('#btnOpen').onclick = async () => {
    try { const r = await api('/day/open', { method: 'POST', body: {} }); toast('网点已开门：' + r.business_date); refresh(); }
    catch (e) { toast(e.message, 'err'); }
  };
  $('#btnCheckin').onclick = async () => {
    try { await api('/teller/checkin', { method: 'POST', body: {} }); toast('签到成功，请继续领用现金和凭条'); refresh(); }
    catch (e) { toast(e.message, 'err'); }
  };
  $('#btnTake').onclick = async () => {
    const amt = Number($('#cbAmt').value || 0);
    if (!(amt > 0)) return toast('请输入大于 0 的领用金额', 'err');
    try { await api('/teller/cashbox', { method: 'POST', body: { amount: amt, direction: 'IN' } }); toast('现金领用成功，“领用现金箱”步骤已完成'); refresh(); }
    catch (e) { toast(e.message, 'err'); }
  };
  $('#btnUp').onclick = async () => {
    try { await api('/teller/cashbox', { method: 'POST', body: { amount: $('#cbAmt').value, direction: 'OUT' } }); toast('现金上缴成功'); refresh(); }
    catch (e) { toast(e.message, 'err'); }
  };
  view.querySelectorAll('[data-take]').forEach((b) => {
    b.onclick = async () => {
      if (b.disabled) return;
      try { await api('/teller/vouchers/take', { method: 'POST', body: { type_code: b.dataset.take, qty: 10 } }); toast('凭证领用成功，可在下方“我的已领用未用凭证”查看'); refresh(); }
      catch (e) { toast(e.message, 'err'); }
    };
  });
};

async function renderTeacherDayConsole(view) {
  const [dbd, de] = await Promise.all([
    api('/classroom/day-board'),
    api('/dayend').catch(() => ({ journal_balanced: true, txn_count: 0 })),
  ]);
  const isOpen = dbd.day_status === 'OPEN';
  let nextD = dbd.business_date;
  try { nextD = new Date(Date.parse(dbd.business_date + 'T00:00:00') + 86400000).toISOString().slice(0, 10); } catch (e) {}
  view.innerHTML = `
    <div class="page-head"><div><h1>教师开课与网点营业控制台</h1>
      <div class="sub">统一管理网点营业日与下一营业日推进，实时查看学生签到、现金箱开班与班后结账情况</div></div>
      <span class="spacer"></span><button class="btn" id="tcRefresh">刷新实况</button>
      <button class="btn primary" onclick="openAssignModal()">＋ 布置课堂任务</button></div>
    <div class="alert ${isOpen ? 'ok' : 'warn'} flex" style="align-items:center;flex-wrap:wrap">
      <div><b>网点当前状态：${isOpen ? '营业中（可正常签到交易）' : (dbd.day_status === 'CLOSED_DAYEND' ? '已日终结账（点击开门将自动顺延到下一营业日）' : '未开门（学生签到暂不可用）')}</b> · 当前营业日 ${esc(dbd.business_date)}</div>
      <span style="flex:1"></span>
      <button class="btn ${isOpen ? '' : 'primary'}" id="btnTcOpen" ${isOpen ? 'disabled' : ''}>${dbd.day_status === 'CLOSED_DAYEND' ? '开启下一营业日（自动顺延）' : '一键网点开门'}</button>
      <button class="btn danger" id="btnTcClose" ${!isOpen ? 'disabled' : ''}>全网点日终结账</button>
    </div>
    <div class="grid cols-4 mt14">
      <div class="card stat accent"><div class="label">当前营业日</div><div class="value" style="font-size:20px">${esc(dbd.business_date)}</div></div>
      <div class="card stat"><div class="label">网点状态</div><div class="value" style="font-size:20px">${esc(isOpen ? '营业中' : '已关账/未开门')}</div></div>
      <div class="card stat"><div class="label">当前正常开班柜员</div><div class="value">${dbd.checked_in_count}<small>人</small></div></div>
      <div class="card stat"><div class="label">今日全行试算平衡</div><div class="value" style="font-size:20px">${de.journal_balanced !== false ? '平衡' : '不平衡'}</div></div>
    </div>
    <div class="grid cols-2 mt14" style="grid-template-columns: 1.6fr 1fr">
      <div class="card"><div class="hd"><h3>学生柜员签到与现金箱实况</h3><span class="spacer"></span><span class="small muted">共 ${dbd.tellers.length} 人今日有现金箱记录</span></div>
        <div class="bd tight">${table([
          { title: '柜员', render: (r) => `${esc(r.real_name)}<div class="small muted">${esc(r.username)} · ${esc(r.teller_no || '')}</div>` },
          { title: '岗位', render: (r) => esc(roleCn(r.role)) },
          { title: '现金箱余额', cls: 'num', render: (r) => money(r.balance) + ' 元' },
          { title: '状态', render: (r) => (r.shift_closed ? '<span class="tag">已本人班后结账</span>' : (r.cashbox_status === 'OPEN' ? '<span class="tag ok">已签到在班</span>' : '<span class="tag warn">现金箱关闭</span>')) },
        ], dbd.tellers, { empty: '本营业日还没有柜员签到。开门后通知学生到「营业准备」点击签到。' })}
      </div></div>
      <div class="card"><div class="hd"><h3>指定日期开门与说明</h3></div><div class="bd">
        <div class="field"><label>指定营业日期</label><input id="tcDate" type="date" value="${esc(nextD)}"></div>
        <button class="btn mt14" id="btnTcOpenDate">按指定日期开门</button>
        <hr class="sep">
        <div class="small" style="line-height:1.8">
          <b>真实课堂流程建议：</b><br>
          1. 上课开始：教师点「一键网点开门」；<br>
          2. 学生：在「营业准备」签到 → 领现金箱 → 领凭条；<br>
          3. 课堂中段：教师到「任务布置与评分」勾选 E01–E05 等一键布置；<br>
          4. 学生做完一笔后班后结账：在「日终轧账」执行<b>本人班后结账</b>，只关自己的现金箱，不影响其他同学；<br>
          5. 换天练习：教师在本页点「开启下一营业日」自动顺延日期。
        </div>
      </div></div>
    </div>`;
  $('#tcRefresh').onclick = () => render();
  $('#btnTcOpen').onclick = async () => {
    try {
      const r = await api('/day/open', { method: 'POST', body: {} });
      toast(`已开启营业日 ${r.business_date}${r.advanced_from ? '（从 ' + r.advanced_from + ' 自动顺延）' : ''}`, 'ok');
      try { const me = await api('/me'); S.me = me; updateShell(); } catch (e) {}
      render();
    } catch (e) { toast(e.message, 'err'); }
  };
  $('#btnTcOpenDate').onclick = async () => {
    try {
      const r = await api('/day/open', { method: 'POST', body: { business_date: $('#tcDate').value } });
      toast('已开启指定营业日：' + r.business_date);
      render();
    } catch (e) { toast(e.message, 'err'); }
  };
  $('#btnTcClose').onclick = () => {
    openModal('确认全网点日终结账', '<div class="alert warn">全网点日终结账会把本网点今日营业状态置为「已结账」，所有学生今天都不能再办理柜面交易，直到老师开启下一营业日。<br><br>若只是个别学生做完任务想下班，请让学生本人在「日终轧账」做「本人班后结账」，不要点这里的全网点结账。</div>',
      '<button class="btn" data-close>取消</button><button class="btn danger" id="tcCloseOk">确认全网点日终结账</button>', (host, close) => {
        host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
        $('#tcCloseOk', host).onclick = async () => {
          try { const r = await api('/dayend/close', { method: 'POST', body: {} }); close(); toast(r.message || '全网点日终结账完成'); render(); }
          catch (e) { toast(e.message, 'err'); }
        };
      });
  };
}

/* ---------------------------------------------------------------- 客户 */
PAGES.customers = async (view) => {
  const q = S._q || '';
  // v2.1：任务引导自动带入的预填查询 manual=0（不触发评分）；学生点“查询/回车”才 manual=1。
  const manual = S._qManual ? 1 : 0;
  S._qManual = false;
  const data = await api(`/customers?q=${encodeURIComponent(q)}&size=30&manual=${manual}`);
  view.innerHTML = `
    <div class="page-head"><div><h1>客户信息管理</h1><div class="sub">个人与企业客户建档、资料维护与风险标记；身份核验仅使用虚构教学数据</div></div>
      <span class="spacer"></span>
      <div class="inline"><input id="cq" placeholder="姓名 / 客户号 / 证件号 / 电话" value="${esc(q)}" style="width:240px">
      <button class="btn" id="csearch">查询</button>
      <button class="btn primary" id="cnew">＋ 新建客户</button></div></div>
    ${S.taskPrefill && S.taskPrefill.route === 'customers' ? `<div class="alert info small">📋 委托书指引：已按客户姓名「<b>${esc(S.taskPrefill.customer_name || S.taskPrefill.account_no || '')}</b>」筛选出客户，<b>请点击下方客户所在行</b>打开客户详情，即完成「查询客户与账户」步骤。</div>` : ''}
    <div class="card"><div class="hd"><h3>客户列表</h3><span class="spacer"></span><span class="muted small">共 ${data.total} 户</span></div>
      <div class="bd tight">${table([
    { title: '客户号', key: 'code' },
    { title: '客户名称', render: (r) => `${esc(r.name)} ${r.type === 'ENTERPRISE' ? '<span class="tag info">企业</span>' : ''}` },
    { title: '证件/信用代码', render: (r) => esc(r.cert_no || '—') },
    { title: '联系电话', key: 'phone' },
    { title: '风险等级', render: (r) => `<span class="tag ${r.risk_level === '高' ? 'bad' : r.risk_level === '中' ? 'warn' : 'ok'}">${esc(r.risk_level || '低')}</span>` },
    { title: '账户', cls: 'num', render: (r) => r.acc_count },
    { title: '状态', render: (r) => tag(r.status) },
  ], data.items, { onRow: true })}</div></div>`;
  $('#csearch').onclick = () => { S._q = $('#cq').value.trim(); S._qManual = true; render(); };
  $('#cq').onkeydown = (e) => { if (e.key === 'Enter') { S._q = $('#cq').value.trim(); S._qManual = true; render(); } };
  $('#cnew').onclick = () => customerForm();
  view.querySelectorAll('[data-row]').forEach((tr) => {
    const row = data.items[Number(tr.dataset.row)];
    tr.onclick = () => customerDetail(row.id);
  });
};

function customerForm() {
  openModal('新建客户', `
    <div class="form-grid">
      <div class="field"><label>客户类型 <span class="req">*</span></label>
        <select id="fType"><option value="PERSONAL">个人客户</option><option value="ENTERPRISE">企业客户</option></select></div>
      <div class="field"><label>客户名称 <span class="req">*</span></label><input id="fName" placeholder="虚构姓名或企业名称"></div>
      <div class="field"><label>证件类型</label><input id="fCertType" value="模拟居民身份证"></div>
      <div class="field"><label>证件号码</label><input id="fCert" placeholder="模拟证件号，不对应真实主体"></div>
      <div class="field"><label>出生日期</label><input id="fBirth" type="date"></div>
      <div class="field"><label>联系电话</label><input id="fPhone" placeholder="虚构号码"></div>
      <div class="field full"><label>联系地址</label><input id="fAddr" placeholder="虚构地址"></div>
      <div class="field"><label>职业 / 行业</label><input id="fOcc" placeholder="例如 教师 / 信息技术"></div>
      <div class="field"><label>客户等级</label><select id="fLevel"><option>普通</option><option>金卡</option><option>白金</option></select></div>
      <div class="field"><label>风险等级</label><select id="fRisk"><option>低</option><option>中</option><option>高</option></select></div>
      <div class="field"><label>法定代表人（企业）</label><input id="fLegal"></div>
      <div class="field"><label>注册资本（万元，企业）</label><input id="fCap" type="number"></div>
    </div>`, `<button class="btn" data-close>取消</button><button class="btn primary" id="fOk">保存客户</button>`,
  (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    $('#fOk', host).onclick = async () => {
      const payload = {
        type: $('#fType', host).value, name: $('#fName', host).value.trim(),
        cert_type: $('#fCertType', host).value, cert_no: $('#fCert', host).value,
        birth_date: $('#fBirth', host).value, phone: $('#fPhone', host).value, address: $('#fAddr', host).value,
        occupation: $('#fOcc', host).value, level: $('#fLevel', host).value, risk_level: $('#fRisk', host).value,
        legal_person: $('#fLegal', host).value, reg_capital: $('#fCap', host).value,
      };
      try { const r = await api('/customers', { method: 'POST', body: payload }); toast('客户创建成功：' + r.code); close(); render(); }
      catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function customerDetail(id) {
  const c = await api('/customers/' + id);
  const accRows = c.accounts.map((a) => ({
    ...a, balance: a.balance_fen / 100, type_name: ACC_TYPE[a.type] || a.type,
    status: a.status,
  }));
  openModal(`客户档案 · ${c.name}`, `
    <div class="grid cols-2">
      <dl class="kv">
        <dt>客户号</dt><dd>${esc(c.code)}</dd>
        <dt>客户类型</dt><dd>${c.type === 'PERSONAL' ? '个人客户' : '企业客户'}</dd>
        <dt>证件类型</dt><dd>${esc(c.cert_type || '—')}</dd>
        <dt>证件号码</dt><dd>${esc(c.cert_no || '—')}</dd>
        <dt>联系电话</dt><dd>${esc(c.phone || '—')}</dd>
        <dt>职业/行业</dt><dd>${esc(c.occupation || '—')}</dd>
        <dt>联系地址</dt><dd>${esc(c.address || '—')}</dd>
      </dl>
      <dl class="kv">
        <dt>客户等级</dt><dd>${esc(c.level || '—')}</dd>
        <dt>风险等级</dt><dd>${esc(c.risk_level || '—')}</dd>
        <dt>客户状态</dt><dd>${tag(c.status)}</dd>
        <dt>建档时间</dt><dd>${esc(c.created_at || '—')}</dd>
        ${c.type === 'ENTERPRISE' ? `<dt>法定代表人</dt><dd>${esc(c.legal_person || '—')}</dd><dt>注册资本</dt><dd>${c.reg_capital_fen ? money(c.reg_capital_fen / 10000) + ' 万元' : '—'}</dd>` : '<dt>出生日期</dt><dd>' + esc(c.birth_date || '—') + '</dd>'}
      </dl>
    </div>
    <hr class="sep">
    <div class="flex"><h3 style="font-size:14px">账户（${c.accounts.length}）</h3><span class="spacer" style="flex:1"></span>
      <button class="btn sm primary" id="dOpen">开立账户</button></div>
    <div class="mt8">${table([
    { title: '账号', key: 'account_no' }, { title: '类型', render: (r) => esc(ACC_TYPE[r.type] || r.type) },
    { title: '余额', cls: 'num', render: (r) => money(r.balance) }, { title: '状态', render: (r) => tag(r.status) },
    { title: '开户日', key: 'open_date' },
  ], accRows, { empty: '该客户暂无账户' })}</div>
    <hr class="sep">
    <div class="flex"><h3 style="font-size:14px">银行卡（${c.cards.length}）</h3></div>
    <div class="mt8">${table([
    { title: '卡号（教学模拟）', key: 'card_no' }, { title: '绑定账号', key: 'account_no' },
    { title: '状态', render: (r) => tag(r.status) },
  ], c.cards, { empty: '暂无银行卡' })}</div>`,
  `<button class="btn" data-close>关闭</button>
     <button class="btn" id="dStatus">变更客户状态</button><button class="btn primary" id="dOpen2">开立账户</button>`,
  (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    const open = () => openAccountForm(c.id, c.name, c.type);
    $('#dOpen', host).onclick = open;
    $('#dOpen2', host).onclick = () => { close(); open(); };
    $('#dStatus', host).onclick = () => {
      openModal('变更客户状态', `<div class="form-grid">
        <div class="field"><label>目标状态</label><select id="st"><option value="NORMAL">正常</option><option value="FROZEN">冻结</option><option value="BLACKLIST">黑名单（教学案例）</option><option value="CLOSED">销户</option></select></div>
        <div class="field"><label>变更原因 <span class="req">*</span></label><input id="rs" placeholder="必须填写原因"></div></div>`,
      `<button class="btn" data-close>取消</button><button class="btn primary" id="ok">确认</button>`, (h2, c2) => {
        h2.querySelectorAll('[data-close]').forEach((b) => b.onclick = c2);
        $('#ok', h2).onclick = async () => {
          try { await api(`/customers/${c.id}/status`, { method: 'POST', body: { status: $('#st', h2).value, reason: $('#rs', h2).value } }); toast('状态已变更'); c2(); close(); render(); }
          catch (e) { toast(e.message, 'err'); }
        };
      });
    };
  });
}

const ACC_TYPE = {
  DEMAND_TIME: '个人活期结算账户', FIXED_TIME: '个人定期存款账户', NOTICE_TIME: '个人通知存款账户',
  CORP_DEMAND: '企业基本存款账户', CORP_FIXED: '企业定期存款账户', CORP_SPECIAL: '企业专用账户', CORP_TEMP: '企业临时账户',
};

/* ---------------------------------------------------------------- 账户 */
PAGES.accounts = async (view) => {
  const q = S._aq || '';
  const data = await api(`/accounts?q=${encodeURIComponent(q)}&size=30`);
  view.innerHTML = `
    <div class="page-head"><div><h1>账户管理</h1><div class="sub">账户开立、状态管理、余额与明细查询；已销户账户不可交易</div></div>
      <span class="spacer"></span>
      <div class="inline"><input id="aq" placeholder="账号 / 客户名称" value="${esc(q)}" style="width:240px">
      <button class="btn" id="asearch">查询</button></div></div>
    <div class="grid cols-4">
      ${data.items.length ? '' : '<div class="card stat"><div class="label">提示</div><div class="small muted">未查询到账户，可先到客户管理中开户</div></div>'}
    </div>
    <div class="card"><div class="hd"><h3>账户列表</h3><span class="spacer"></span><span class="muted small">共 ${data.total} 个账户</span></div>
      <div class="bd tight">${table([
    { title: '账号', key: 'account_no' },
    { title: '户名', render: (r) => esc(r.customer_name) },
    { title: '账户类型', render: (r) => esc(ACC_TYPE[r.type] || r.type) },
    { title: '余额', cls: 'num', render: (r) => money(r.balance) },
    { title: '冻结', cls: 'num', render: (r) => money(r.frozen) },
    { title: '可用', cls: 'num', render: (r) => money(r.available) },
    { title: '状态', render: (r) => tag(r.status) },
    { title: '开户机构', key: 'branch_name' },
  ], data.items, { onRow: true })}</div></div>`;
  $('#asearch').onclick = () => { S._aq = $('#aq').value.trim(); render(); };
  view.querySelectorAll('[data-row]').forEach((tr) => {
    tr.onclick = () => accountDetail(data.items[Number(tr.dataset.row)].id);
  });
};

async function accountDetail(id) {
  const a = await api('/accounts/' + id);
  openModal(`账户详情 · ${a.account_no}`, `
    <div class="grid cols-2">
      <dl class="kv">
        <dt>账号</dt><dd>${esc(a.account_no)}</dd>
        <dt>户名</dt><dd>${esc(a.customer_name)}（${esc(a.customer_code)}）</dd>
        <dt>账户类型</dt><dd>${esc(ACC_TYPE[a.type] || a.type)}</dd>
        <dt>账户属性</dt><dd>${{ BASIC: '基本存款账户', GENERAL: '一般存款账户', SPECIAL: '专用存款账户', TEMPORARY: '临时存款账户', PERSONAL: '个人结算账户' }[a.account_class] || esc(a.account_class || '—')}${a.seal_no ? ' · 印鉴 ' + esc(a.seal_no) : ''}</dd>
        <dt>开户机构</dt><dd>${esc(a.branch_name)}</dd>
        <dt>开户日期</dt><dd>${esc(a.open_date || '—')}</dd>
      </dl>
      <dl class="kv">
        <dt>余额</dt><dd style="font-weight:700">${money(a.balance)} 元</dd>
        <dt>冻结金额</dt><dd>${money(a.frozen)} 元</dd>
        <dt>可用余额</dt><dd>${money(a.available)} 元</dd>
        <dt>年利率</dt><dd>${(a.interest_rate * 100).toFixed(2)}%（教学参数）</dd>
        <dt>状态</dt><dd>${tag(a.status)}</dd>
      </dl>
    </div>
    <hr class="sep">
    <div class="flex"><h3 style="font-size:14px">最近交易</h3></div>
    <div class="mt8">${table([
    { title: '交易号', key: 'txn_no' }, { title: '类型', render: (r) => TXN_TYPE[r.type] || r.type },
    { title: '金额', cls: 'num', render: (r) => money(r.amount) },
    { title: '日期', key: 'business_date' }, { title: '状态', render: (r) => tag(r.status) },
  ], a.txns, { empty: '暂无交易' })}</div>
    <hr class="sep">
    <div class="flex"><h3 style="font-size:14px">银行卡</h3><span class="spacer" style="flex:1"></span>
      <button class="btn sm" id="mkCard">申请借记卡</button></div>
    <div class="mt8">${table([
    { title: '卡号', key: 'card_no' }, { title: '状态', render: (r) => tag(r.status) },
    { title: '操作', cls: 'right', render: (r) => (r.status === 'LOST'
      ? `<button class="btn sm" data-card="${r.id}" data-act="unloss">解挂</button> <button class="btn sm" data-card="${r.id}" data-act="replace">换卡</button>`
      : r.status === 'NORMAL' ? `<button class="btn sm" data-card="${r.id}" data-act="loss">挂失</button> <button class="btn sm" data-card="${r.id}" data-act="pwd">改密</button>` : '') },
  ], a.cards, { empty: '暂无银行卡' })}</div>`,
  `<button class="btn" data-close>关闭</button>
     <button class="btn" id="aFreeze">${a.status === 'FROZEN' ? '解冻' : '冻结'}</button>
     <button class="btn" id="aStatus">账户状态管理</button>
     <button class="btn primary" id="aDep">办理存款</button><button class="btn" id="aWd">办理取款</button>`,
  (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    $('#aFreeze', host).onclick = async () => {
      const target = a.status === 'FROZEN' ? 'NORMAL' : 'FROZEN';
      try {
        await api(`/accounts/${a.id}/status`, { method: 'POST', body: { status: target, reason: target === 'FROZEN' ? '教学演示：风险管控冻结' : '教学演示：解除冻结' } });
        toast(target === 'FROZEN' ? '账户已冻结（止付）' : '账户已解冻'); close(); accountDetail(a.id);
      } catch (e) { toast(e.message, 'err'); }
    };
    $('#aStatus', host).onclick = () => {
      openModal('账户状态管理', `<div class="alert info small">状态变更必须记录原因，变更日志可在本页查看。</div>
        <div class="form-grid mt14"><div class="field"><label>目标状态</label>
        <select id="st"><option value="NORMAL">正常</option><option value="FROZEN">冻结</option><option value="CLOSED">销户</option></select></div>
        <div class="field"><label>原因 <span class="req">*</span></label><input id="rs" placeholder="例如：司法冻结（教学模拟）"></div></div>`,
      `<button class="btn" data-close>取消</button><button class="btn primary" id="ok">确认变更</button>`, (h2, c2) => {
        h2.querySelectorAll('[data-close]').forEach((b) => b.onclick = c2);
        $('#ok', h2).onclick = async () => {
          try { await api(`/accounts/${a.id}/status`, { method: 'POST', body: { status: $('#st', h2).value, reason: $('#rs', h2).value } }); toast('账户状态已变更'); c2(); close(); render(); }
          catch (e) { toast(e.message, 'err'); }
        };
      });
    };
    $('#aDep', host).onclick = () => { close(); S.pickAccount = a; go('deposit'); };
    $('#aWd', host).onclick = () => { close(); S.pickAccount = a; go('withdraw'); };
    $('#mkCard', host).onclick = async () => {
      try { const r = await api('/cards/apply', { method: 'POST', body: { account_id: a.id } }); toast(r.tip, 'ok'); close(); accountDetail(a.id); }
      catch (e) { toast(e.message, 'err'); }
    };
    host.querySelectorAll('[data-card]').forEach((b) => {
      b.onclick = async () => {
        try {
          if (b.dataset.act === 'pwd') {
            openModal('修改卡片交易密码', '<div class="alert info small">需先验证原 6 位交易密码；连续输错 3 次将锁定交易密码，锁定后须主管授权重置。</div><div class="form-grid mt14"><div class="field full"><label>原交易密码</label><input id="op0" type="password" inputmode="numeric" maxlength="6" autocomplete="off"></div><div class="field full"><label>新交易密码（6 位非弱密码数字）</label><input id="np" type="password" inputmode="numeric" maxlength="6" autocomplete="off"></div><div class="field full"><label>确认新密码</label><input id="np2" type="password" inputmode="numeric" maxlength="6" autocomplete="off"></div></div>',
              '<button class="btn" data-close>取消</button><button class="btn primary" id="ok">确认</button>', (h2, c2) => {
                h2.querySelectorAll('[data-close]').forEach((x) => x.onclick = c2);
                $('#ok', h2).onclick = async () => {
                  try { await api(`/cards/${b.dataset.card}/pwd`, { method: 'POST', body: { old_password: $('#op0', h2).value, new_password: $('#np', h2).value, confirm_password: $('#np2', h2).value } }); toast('密码已修改'); c2(); close(); accountDetail(a.id); }
                  catch (e) { toast(e.message, 'err'); }
                };
              });
            return;
          }
          await api(`/cards/${b.dataset.card}/${b.dataset.act}`, { method: 'POST', body: {} });
          toast('操作成功'); close(); accountDetail(a.id);
        } catch (e) { toast(e.message, 'err'); }
      };
    });
  });
}

function openAccountForm(customerId, customerName, ctype) {
  const isCorp = ctype === 'ENTERPRISE';
  openModal('开立账户', `
    <dl class="kv"><dt>客户</dt><dd>${esc(customerName)}</dd></dl>
    <div class="form-grid mt14">
      <div class="field"><label>账户类型 <span class="req">*</span></label>
        <select id="oType">${isCorp
      ? '<option value="CORP_DEMAND">企业基本存款账户</option><option value="CORP_FIXED">企业定期存款账户</option>'
      : '<option value="DEMAND_TIME">个人活期结算账户</option><option value="FIXED_TIME">个人定期存款账户</option>'}</select></div>
      <div class="field"><label>账户属性（对公）</label>
        <select id="oClass" ${isCorp ? '' : 'disabled'}>
          <option value="BASIC">基本存款账户（可现金收付，唯一）</option>
          <option value="GENERAL" selected>一般存款账户</option>
          <option value="SPECIAL">专用存款账户</option>
          <option value="TEMPORARY">临时存款账户</option>
        </select></div>
      <div class="field"><label>预留印鉴号（基本户必填）</label><input id="oSeal" placeholder="如 JY-62000001"></div>
      <div class="field"><label>开户存入金额（元）</label><input id="oAmt" type="number" min="0" step="100" value="1000"></div>
      <div class="field"><label>定期期限</label><select id="oTerm"><option value="">不适用</option><option value="3">3 个月</option><option value="6">6 个月</option><option value="12">12 个月</option><option value="24">24 个月</option><option value="36">36 个月</option></select></div>
      <div class="field"><label>备注</label><input id="oMemo" placeholder="教学模拟开户"></div>
    </div>
    <div class="alert info small mt14">开户需在营业中、柜员已签到并领用现金箱；同一客户只能有一个基本存款账户，现金收付仅限基本户，一般户/专用户/临时户只能转账结算。</div>`,
  `<button class="btn" data-close>取消</button><button class="btn primary" id="ok">确认开户</button>`, (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    $('#ok', host).onclick = async () => {
      try {
        const r = await api('/accounts/open', {
          method: 'POST', body: {
            customer_id: customerId, type: $('#oType', host).value, amount: $('#oAmt', host).value,
            term_months: $('#oTerm', host).value || null,
            account_class: isCorp ? $('#oClass', host).value : null, seal_no: $('#oSeal', host).value,
          }
        });
        toast(r.opened_notice || '开户成功'); close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

/* ---------------------------------------------------------------- 账户选择器 */
async function accountPicker(container, onPick, preset, autoQuery) {
  container.innerHTML = `
    <div class="inline">
      <input id="pk" placeholder="输入账号或户名查询" style="width:260px" value="${preset ? esc(preset.account_no) : ''}">
      <button class="btn" id="pkBtn">查询账户</button>
    </div>
    <div id="pkRes" class="mt8"></div>`;
  const res = $('#pkRes', container);
  const pickById = async (id) => {
    const a = await api('/accounts/' + id);
    S.pickAccount = a;
    res.innerHTML = `<div class="alert ok small">✓ 已选择账户：${esc(a.account_no)} · ${esc(a.customer_name)} · 可用余额 ${money(a.available)} 元</div>`;
    if (onPick) onPick(a);
    return a;
  };
  const load = async (pickFirst) => {
    const q = $('#pk', container).value.trim();
    if (!q) return toast('请输入账号或户名', 'warn');
    const d = await api(`/accounts?q=${encodeURIComponent(q)}&size=8`);
    if (!d.items.length) { res.innerHTML = '<div class="alert warn small">未找到账户（请确认输入完整账号或户名）</div>'; return; }
    res.innerHTML = `<div class="card"><div class="bd tight">${table([
      { title: '账号', key: 'account_no' }, { title: '户名', key: 'customer_name' },
      { title: '类型', render: (r) => esc(ACC_TYPE[r.type] || r.type) },
      { title: '可用余额', cls: 'num', render: (r) => money(r.available) },
      { title: '状态', render: (r) => tag(r.status) },
      { title: '', cls: 'right', render: (r) => `<button class="btn sm primary" data-pick="${r.id}">选择</button>` },
    ], d.items)}</div></div>`;
    res.querySelectorAll('[data-pick]').forEach((b) => { b.onclick = () => pickById(b.dataset.pick); });
    if (pickFirst && d.items[0]) await pickById(d.items[0].id);
  };
  $('#pkBtn', container).onclick = () => load(false);
  $('#pk', container).onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); load(false); } };
  if (autoQuery) {
    $('#pk', container).value = autoQuery;
    try { await load(true); } catch (e) { toast(e.message, 'err'); }
  } else if (preset) {
    S.pickAccount = preset;
    res.innerHTML = `<div class="alert ok small">已选择账户：${esc(preset.account_no)} · ${esc(preset.customer_name)} · 可用余额 ${money(preset.available)} 元</div>`;
    if (onPick) onPick(preset);
  }
}

function prefillBanner(routeKey) {
  const p = S.taskPrefill;
  if (!p || p.route !== routeKey) return '';
  return `<div class="alert info small" style="margin-bottom:12px">📋 <b>实训委托书预填（${esc(p.taskCode || '')} ${esc(p.taskName || '')}）：</b>
    已为你填好示例账号与金额 <b>${p.amount ? money(p.amount) + ' 元' : ''}</b>（来源账号不足时可在上方换选其他账号）。请核对无误后亲自点击提交，回单会保留在页面下方不会消失。
    <button class="btn sm" style="margin-left:10px" id="pfClear">清除预填提示</button></div>`;
}

function bindPrefillBanner() {
  if ($('#pfClear')) $('#pfClear').onclick = () => { S.taskPrefill = null; render(); };
}

function afterTxnGuideHtml(r, title) {
  const t = S.openTaskId;
  return `<div class="alert ok small flex" style="align-items:center;margin-bottom:10px">
    <div>✓ ${esc(title)}成功（交易号 ${esc(r.txn_no)}），下方回单与会计分录已为你保留，可直接核对凭证号。</div>
    <span style="flex:1"></span>
    <button class="btn sm primary" id="txnBackTask">返回任务中心查看勾选进度 →</button></div>`;
}

function bindAfterTxnGuide() {
  if ($('#txnBackTask')) $('#txnBackTask').onclick = () => go('tasks');
}

/* ---------------------------------------------------------------- 存款 */
PAGES.deposit = async (view) => {
  const p = (S.taskPrefill && S.taskPrefill.route === 'deposit') ? S.taskPrefill : null;
  view.innerHTML = `
    <div class="page-head"><div><h1>现金存款</h1><div class="sub">受理 → 核验 → 录入 → 提交 → 入账 → 凭证，每步均由服务端校验</div></div></div>
    ${prefillBanner('deposit')}
    <div class="steps"><div class="step done"><span class="num">1</span>受理</div><div class="step"><span class="num">2</span>核验账户</div>
      <div class="step"><span class="num">3</span>录入金额</div><div class="step"><span class="num">4</span>提交入账</div><div class="step"><span class="num">5</span>生成凭证</div></div>
    <div class="grid cols-2">
      <div class="card"><div class="hd"><h3>① 选择账户</h3></div><div class="bd" id="picker"></div></div>
      <div class="card"><div class="hd"><h3>② 录入存款信息</h3></div><div class="bd">
        <div class="field"><label>存款金额（元） <span class="req">*</span></label><input id="amt" type="number" min="0.01" step="100" placeholder="0.00" value="${p && p.amount ? esc(p.amount) : ''}"></div>
        <div class="field mt14"><label>摘要 / 备注</label><input id="memo" placeholder="现金存款" value="${p && p.memo ? esc(p.memo) : ''}"></div>
        <div class="alert info small mt14">会计处理：借 库存现金（资产增加） / 贷 吸收存款（负债增加）。需先签到并领用现金箱；任务要求单笔达标金额时请不要随意改小金额。</div>
        <button class="btn primary mt14" id="submit" style="width:100%">提交存款交易</button>
      </div></div>
    </div>
    <div id="result" class="mt14"></div>`;
  bindPrefillBanner();
  await accountPicker($('#picker'), null, p ? null : (S.pickAccount && S.pickAccount.id ? S.pickAccount : null), p ? p.account_no : '');
  $('#submit').onclick = async () => {
    const a = S.pickAccount;
    if (!a) return toast('请先选择账户', 'warn');
    const btn = $('#submit'); btn.disabled = true;
    try {
      const r = await api('/txn/deposit', {
        method: 'POST', body: {
          account_id: a.id, amount: $('#amt').value, memo: $('#memo').value,
          idem_key: 'DEP-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8)
        }
      });
      toast('存款成功：' + r.txn_no);
      // 修复：不再整页 render()，回单完整保留在页面下方
      $('#result').innerHTML = afterTxnGuideHtml(r, '存款') + receiptHtml(r, '存款业务回单');
      bindAfterTxnGuide();
      $('#result').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    } catch (e) { toast(e.message, 'err'); }
    finally { btn.disabled = false; }
  };
};

function receiptHtml(t, title) {
  const e = t.entry;
  return `<div class="grid cols-2">
    <div class="card"><div class="hd"><h3>${esc(title)}</h3><span class="spacer"></span>${tag(t.status)}</div><div class="bd">
      <div class="receipt">
        <h4>星河模拟银行（教学模拟）</h4>
        <div class="row"><span>交易编号</span><b>${esc(t.txn_no)}</b></div>
        <div class="row"><span>交易类型</span><b>${esc(TXN_TYPE[t.type] || t.type)}</b></div>
        <div class="row"><span>账号</span><b>${esc(t.account_no || '—')}</b></div>
        <div class="row"><span>户名</span><b>${esc(t.customer_name || '—')}</b></div>
        ${t.counter_account_no ? `<div class="row"><span>对方账号</span><b>${esc(t.counter_account_no)}</b></div>` : ''}
        <div class="row"><span>金额</span><b style="font-size:16px">${money(t.amount)} 元</b></div>
        ${t.fee ? `<div class="row"><span>手续费</span><b>${money(t.fee)} 元</b></div>` : ''}
        <div class="row"><span>营业日期</span><b>${esc(t.business_date)}</b></div>
        <div class="row"><span>柜员</span><b>${esc(t.teller_name || '—')} · ${esc(t.branch_name || '')}</b></div>
        <div class="row"><span>凭证号</span><b>${esc((t.vouchers && t.vouchers[0] && t.vouchers[0].voucher_no) || '—')}</b></div>
      </div></div></div>
    <div class="card"><div class="hd"><h3>自动会计分录 ${e ? esc(e.voucher_no) : ''}</h3></div><div class="bd">
      ${e ? table([
      { title: '科目', render: (r) => `${esc(r.subject_code)} ${esc(r.subject_name)}` },
      { title: '方向', render: (r) => `<span class="tag ${r.direction === 'DEBIT' ? 'info' : 'warn'}">${r.direction === 'DEBIT' ? '借' : '贷'}</span>` },
      { title: '金额', cls: 'num', render: (r) => money(r.amount) },
    ], e.lines) : '<div class="empty">无分录</div>'}
      <div class="small muted mt8">借贷平衡校验通过后才会入账；已入账凭证不可删除，只能由会计主管冲正。</div>
    </div></div></div>`;
}

const TXN_TYPE = {
  DEPOSIT: '现金存款', WITHDRAW: '现金取款', TRANSFER: '账户转账', FEE: '手续费', LOAN_DISBURSE: '贷款发放',
  LOAN_REPAY: '贷款还款', INTEREST: '利息结息', REVERSE: '冲正',
};

/* ---------------------------------------------------------------- 取款 */
PAGES.withdraw = async (view) => {
  const p = (S.taskPrefill && S.taskPrefill.route === 'withdraw') ? S.taskPrefill : null;
  view.innerHTML = `
    <div class="page-head"><div><h1>现金取款</h1><div class="sub">身份核验 → 余额检查 → 现金付出；余额或现金箱不足将被拦截并计入差错</div></div></div>
    ${prefillBanner('withdraw')}
    <div class="grid cols-2">
      <div class="card"><div class="hd"><h3>① 选择账户</h3></div><div class="bd" id="picker"></div></div>
      <div class="card"><div class="hd"><h3>② 录入取款信息</h3></div><div class="bd">
        <div class="field"><label>取款金额（元） <span class="req">*</span></label><input id="amt" type="number" min="0.01" step="100" value="${p && p.amount ? esc(p.amount) : ''}"></div>
        <div class="field mt14"><label>摘要 / 备注</label><input id="memo" placeholder="现金取款" value="${p && p.memo ? esc(p.memo) : ''}"></div>
        <div class="alert warn small mt14">大额取款（≥ 50,000 元）为教学预警场景；取款账户须有足够余额且现金箱处于开启状态。</div>
        <button class="btn primary mt14" id="submit" style="width:100%">提交取款交易</button>
      </div></div>
    </div><div id="result" class="mt14"></div>`;
  bindPrefillBanner();
  await accountPicker($('#picker'), null, p ? null : (S.pickAccount && S.pickAccount.id ? S.pickAccount : null), p ? p.account_no : '');
  $('#submit').onclick = async () => {
    const a = S.pickAccount;
    if (!a) return toast('请先选择账户', 'warn');
    const btn = $('#submit'); btn.disabled = true;
    try {
      const r = await api('/txn/withdraw', {
        method: 'POST', body: {
          account_id: a.id, amount: $('#amt').value, memo: $('#memo').value,
          idem_key: 'WD-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8)
        }
      });
      toast('取款成功：' + r.txn_no);
      $('#result').innerHTML = afterTxnGuideHtml(r, '取款') + receiptHtml(r, '取款业务回单');
      bindAfterTxnGuide();
      $('#result').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    } catch (e) { toast(e.message, 'err'); }
    finally { btn.disabled = false; }
  };
};

/* ---------------------------------------------------------------- 转账 */
PAGES.transfer = async (view) => {
  const p = (S.taskPrefill && S.taskPrefill.route === 'transfer') ? S.taskPrefill : null;
  view.innerHTML = `
    <div class="page-head"><div><h1>账户转账</h1><div class="sub">同行/跨网点转账，转出转入双方余额同步变化；跨网点按参数收取手续费</div></div></div>
    ${prefillBanner('transfer')}
    <div class="grid cols-2">
      <div class="card"><div class="hd"><h3>① 转出账户</h3></div><div class="bd" id="picker"></div></div>
      <div class="card"><div class="hd"><h3>② 转账信息</h3></div><div class="bd">
        <div class="field"><label>转入账号 <span class="req">*</span></label><input id="toacc" placeholder="例如 621000000000100001" value="${p && p.to_account_no ? esc(p.to_account_no) : ''}"></div>
        <div class="field mt14"><label>转账金额（元） <span class="req">*</span></label><input id="amt" type="number" min="0.01" step="100" value="${p && p.amount ? esc(p.amount) : ''}"></div>
        <div class="field mt14"><label>摘要</label><input id="memo" placeholder="货款 / 学费 / 家用" value="${p && p.memo ? esc(p.memo) : ''}"></div>
        <div class="alert info small mt14">会计处理：借 吸收存款-转出 / 贷 吸收存款-转入；转出账户须有足够余额（含手续费）。</div>
        <button class="btn primary mt14" id="submit" style="width:100%">提交转账</button>
      </div></div>
    </div><div id="result" class="mt14"></div>`;
  bindPrefillBanner();
  await accountPicker($('#picker'), null, p ? null : (S.pickAccount && S.pickAccount.id ? S.pickAccount : null), p ? p.account_no : '');
  $('#submit').onclick = async () => {
    const a = S.pickAccount;
    if (!a) return toast('请先选择转出账户', 'warn');
    if (!$('#toacc').value.trim()) return toast('请输入转入账号', 'warn');
    const btn = $('#submit'); btn.disabled = true;
    try {
      const r = await api('/txn/transfer', {
        method: 'POST', body: {
          from_account_id: a.id, to_account_no: $('#toacc').value.trim(), amount: $('#amt').value,
          memo: $('#memo').value, idem_key: 'TF-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8)
        }
      });
      toast('转账成功：' + r.txn_no);
      $('#result').innerHTML = afterTxnGuideHtml(r, '转账') + receiptHtml(r, '转账业务回单');
      bindAfterTxnGuide();
      $('#result').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    } catch (e) { toast(e.message, 'err'); }
    finally { btn.disabled = false; }
  };
};

/* ---------------------------------------------------------------- 流水 */
PAGES.txns = async (view) => {
  const f = S._tf || { q: '', type: '', date_from: '', date_to: '' };
  const qs = new URLSearchParams({ ...f, size: 30 }).toString();
  const d = await api('/txn?' + qs);
  view.innerHTML = `
    <div class="page-head"><div><h1>交易流水</h1><div class="sub">每笔交易记录操作人、角色、机构、交易号、状态与关联凭证，流水不可删除</div></div></div>
    <div class="card"><div class="bd">
      <div class="inline">
        <div class="field"><label>关键字</label><input id="fq" placeholder="交易号 / 账号 / 户名" value="${esc(f.q)}"></div>
        <div class="field"><label>交易类型</label><select id="ft"><option value="">全部</option>
          ${Object.keys(TXN_TYPE).map((k) => `<option value="${k}" ${f.type === k ? 'selected' : ''}>${TXN_TYPE[k]}</option>`).join('')}</select></div>
        <div class="field"><label>起始日期</label><input id="fd1" type="date" value="${esc(f.date_from)}"></div>
        <div class="field"><label>截止日期</label><input id="fd2" type="date" value="${esc(f.date_to)}"></div>
        <button class="btn primary" id="fs">查询</button>
        <button class="btn" id="fr">重置</button>
      </div></div></div>
    <div class="card mt14"><div class="hd"><h3>流水列表</h3><span class="spacer"></span><span class="muted small">共 ${d.total} 笔</span></div>
      <div class="bd tight">${table([
    { title: '交易号', key: 'txn_no' },
    { title: '类型', render: (r) => esc(TXN_TYPE[r.type] || r.type) },
    { title: '账号', render: (r) => esc(r.account_no || '—') },
    { title: '户名', render: (r) => esc(r.customer_name || '—') },
    { title: '金额', cls: 'num', render: (r) => money(r.amount) },
    { title: '手续费', cls: 'num', render: (r) => money(r.fee) },
    { title: '营业日', key: 'business_date' },
    { title: '柜员', render: (r) => esc(r.teller_name || '—') },
    { title: '状态', render: (r) => tag(r.status) },
  ], d.items, { onRow: true, empty: '没有符合条件的交易' })}</div></div>`;
  const apply = () => {
    S._tf = { q: $('#fq').value.trim(), type: $('#ft').value, date_from: $('#fd1').value, date_to: $('#fd2').value };
    render();
  };
  $('#fs').onclick = apply;
  $('#fr').onclick = () => { S._tf = { q: '', type: '', date_from: '', date_to: '' }; render(); };
  view.querySelectorAll('[data-row]').forEach((tr) => {
    tr.onclick = () => txnDetail(d.items[Number(tr.dataset.row)].id);
  });
};

async function txnDetail(id) {
  const t = await api('/txn/' + id);
  const canRev = canPerm('journal.reverse');
  openModal(`交易详情 · ${t.txn_no}`, `
    <div class="grid cols-2">
      <dl class="kv">
        <dt>交易编号</dt><dd>${esc(t.txn_no)}</dd>
        <dt>交易类型</dt><dd>${esc(TXN_TYPE[t.type] || t.type)}</dd>
        <dt>账号</dt><dd>${esc(t.account_no || '—')}</dd>
        <dt>户名</dt><dd>${esc(t.customer_name || '—')}</dd>
        <dt>金额</dt><dd style="font-weight:700">${money(t.amount)} 元</dd>
        <dt>状态</dt><dd>${tag(t.status)}</dd>
      </dl>
      <dl class="kv">
        <dt>营业日期</dt><dd>${esc(t.business_date)}</dd>
        <dt>创建时间</dt><dd>${esc(t.created_at)}</dd>
        <dt>柜员</dt><dd>${esc(t.teller_name || '—')}</dd>
        <dt>机构</dt><dd>${esc(t.branch_name || '—')}</dd>
        <dt>凭证</dt><dd>${t.vouchers.length ? t.vouchers.map((v) => esc(v.voucher_no)).join('、') : '—'}</dd>
        <dt>备注</dt><dd>${esc(t.memo || '—')}</dd>
      </dl>
    </div>
    <hr class="sep"><h3 style="font-size:14px">会计分录 ${t.entry ? esc(t.entry.voucher_no) : ''}</h3>
    <div class="mt8">${t.entry ? table([
      { title: '科目', render: (r) => `${esc(r.subject_code)} ${esc(r.subject_name)}` },
      { title: '方向', render: (r) => (r.direction === 'DEBIT' ? '<span class="tag info">借</span>' : '<span class="tag warn">贷</span>') },
      { title: '金额', cls: 'num', render: (r) => money(r.amount) },
    ], t.entry.lines) : '<div class="empty">该交易无分录</div>'}</div>`,
  `<button class="btn" data-close>关闭</button>${canRev && t.status === 'POSTED' ? '<button class="btn danger" id="rev">冲正该交易</button>' : ''}`,
  (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    if ($('#rev', host)) {
      $('#rev', host).onclick = () => {
        openModal('交易冲正（高风险）', `<div class="alert bad small">冲正将生成反向会计分录并恢复账户余额，操作永久留痕，必须填写原因。</div>
          <div class="field mt14"><label>冲正原因 <span class="req">*</span></label><textarea id="rs" placeholder="不少于 3 个字，例如：操作失误，金额录入错误"></textarea></div>`,
        '<button class="btn" data-close>取消</button><button class="btn danger" id="ok">确认冲正</button>', (h2, c2) => {
          h2.querySelectorAll('[data-close]').forEach((b) => b.onclick = c2);
          $('#ok', h2).onclick = async () => {
            try { const r = await api(`/txn/${t.id}/reverse`, { method: 'POST', body: { reason: $('#rs', h2).value } }); toast('已冲正，冲正凭证 ' + r.reverse_entry); c2(); close(); render(); }
            catch (e) { toast(e.message, 'err'); }
          };
        });
      };
    }
  });
}

/* ---------------------------------------------------------------- 会计 */
PAGES.accounting = async (view) => {
  const tab = S._atab || 'journal';
  view.innerHTML = `
    <div class="page-head"><div><h1>会计核算中心</h1><div class="sub">业务流水 → 会计分录 → 总账/明细账 → 试算平衡 → 报表，全链路可追溯</div></div></div>
    <div class="tabs">
      <button data-t="journal" class="${tab === 'journal' ? 'active' : ''}">记账凭证</button>
      <button data-t="trial" class="${tab === 'trial' ? 'active' : ''}">科目余额与试算平衡</button>
      <button data-t="bs" class="${tab === 'bs' ? 'active' : ''}">资产负债表</button>
      <button data-t="is" class="${tab === 'is' ? 'active' : ''}">利润表</button>
      <button data-t="ledger" class="${tab === 'ledger' ? 'active' : ''}">明细账</button>
    </div>
    <div id="atab"></div>`;
  view.querySelectorAll('[data-t]').forEach((b) => { b.onclick = () => { S._atab = b.dataset.t; render(); }; });
  const host = $('#atab');
  host.innerHTML = '<div class="loading">加载中…</div>';
  if (tab === 'journal') {
    const d = await api('/journal?size=30');
    host.innerHTML = `<div class="card"><div class="hd"><h3>记账凭证</h3><span class="spacer"></span><span class="muted small">共 ${d.total} 张</span></div>
      <div class="bd tight">${table([
      { title: '凭证号', key: 'voucher_no' }, { title: '日期', key: 'business_date' },
      { title: '摘要', key: 'summary' }, { title: '金额', cls: 'num', render: (r) => money(r.amount) },
      { title: '状态', render: (r) => tag(r.status) },
      { title: '分录', cls: 'right', render: (r) => `<button class="btn sm" data-e="${r.id}">查看</button>` },
    ], d.items)}</div></div>`;
    host.querySelectorAll('[data-e]').forEach((b) => { b.onclick = async () => {
      const e = await api('/journal/' + b.dataset.e);
      openModal('记账凭证 ' + e.voucher_no, `<dl class="kv"><dt>日期</dt><dd>${esc(e.business_date)}</dd><dt>摘要</dt><dd>${esc(e.summary)}</dd>
        <dt>金额</dt><dd>${money(e.amount)} 元</dd><dt>状态</dt><dd>${tag(e.status)}</dd></dl>
        <div class="mt14">${table([
        { title: '科目', render: (r) => `${esc(r.subject_code)} ${esc(r.subject_name)}` },
        { title: '方向', render: (r) => (r.direction === 'DEBIT' ? '借' : '贷') },
        { title: '金额', cls: 'num', render: (r) => money(r.amount) },
      ], e.lines)}</div>`, '<button class="btn" data-close>关闭</button>');
    }; });
  } else if (tab === 'trial') {
    const d = await api('/trial-balance');
    host.innerHTML = `<div class="alert ${d.balanced ? 'ok' : 'bad'}">借方合计 ${money(d.total_debit)} 元 / 贷方合计 ${money(d.total_credit)} 元
      ${d.balanced ? '，试算平衡' : '，差额 ' + money(d.diff) + ' 元，账务异常'}</div>
      <div class="card mt14"><div class="bd tight">${table([
      { title: '科目编码', key: 'subject_code' }, { title: '科目名称', key: 'subject_name' },
      { title: '类别', render: (r) => ({ ASSET: '资产', LIABILITY: '负债', EQUITY: '权益', INCOME: '收入', EXPENSE: '费用', OFF_BALANCE: '表外' }[r.category] || r.category) },
      { title: '借方发生', cls: 'num', render: (r) => money(r.debit) },
      { title: '贷方发生', cls: 'num', render: (r) => money(r.credit) },
      { title: '余额', cls: 'num', render: (r) => money(r.balance) }, { title: '方向', key: 'side' },
    ], d.items, { empty: '暂无记账数据' })}</div></div>`;
  } else if (tab === 'bs') {
    const d = await api('/balance-sheet');
    host.innerHTML = `<div class="grid cols-2">
      <div class="card"><div class="hd"><h3>资产</h3></div><div class="bd"><div class="money-in">${money(d.assets)} 元</div>
        <div class="small muted">库存现金、存放央行、贷款净额等资产类科目余额合计</div></div></div>
      <div class="card"><div class="hd"><h3>负债与所有者权益</h3></div><div class="bd"><div class="money-in">${money(d.liab_equity)} 元</div>
        <div class="small muted">负债 ${money(d.liabilities)} 元 ｜ 权益（含本期利润）${money(d.equity)} 元</div></div></div></div>
      <div class="alert ${d.balanced ? 'ok' : 'warn'} mt14">${d.balanced ? '资产 = 负债 + 所有者权益，账务平衡。' : '资产与负债权益合计存在差异，请检查是否有未过账凭证。'} ${esc(d.note)}</div>`;
  } else if (tab === 'is') {
    const d = await api('/income-statement');
    host.innerHTML = `<div class="grid cols-3">
      <div class="card stat"><div class="label">营业收入类合计</div><div class="value">${money(d.income)}<small>元</small></div></div>
      <div class="card stat"><div class="label">支出类合计</div><div class="value">${money(d.expense)}<small>元</small></div></div>
      <div class="card stat accent"><div class="label">本期利润（简化）</div><div class="value">${money(d.profit)}<small>元</small></div></div></div>
      <div class="card mt14"><div class="hd"><h3>明细</h3></div><div class="bd tight">${table([
      { title: '项目', key: 'item' }, { title: '金额', cls: 'num', render: (r) => money(r.amount) },
    ], d.detail, { empty: '本期无收入费用发生额' })}</div></div>
      <div class="small muted mt8">${esc(d.note)}</div>`;
  } else {
    const subs = await api('/subjects');
    host.innerHTML = `<div class="card"><div class="bd"><div class="inline">
      <div class="field"><label>选择科目</label><select id="sub">${subs.items.filter((s) => s.is_leaf).map((s) => `<option value="${s.code}">${s.code} ${s.name}</option>`).join('')}</select></div>
      <button class="btn primary" id="loadLedger">查看明细账</button></div></div></div><div id="ledger" class="mt14"></div>`;
    const load = async () => {
      const d = await api('/ledger?subject=' + $('#sub').value);
      $('#ledger').innerHTML = `<div class="card"><div class="hd"><h3>${esc($('#sub').selectedOptions[0].text)}</h3><span class="spacer"></span>
        <span class="muted small">期末余额 ${money(d.ending)} 元</span></div><div class="bd tight">${table([
        { title: '日期', key: 'date' }, { title: '凭证号', key: 'voucher_no' }, { title: '摘要', key: 'summary' },
        { title: '方向', render: (r) => (r.direction === 'DEBIT' ? '借' : '贷') },
        { title: '金额', cls: 'num', render: (r) => money(r.amount) },
        { title: '余额', cls: 'num', render: (r) => money(r.balance) },
      ], d.items, { empty: '该科目暂无发生额' })}</div></div>`;
    };
    $('#loadLedger').onclick = load;
    load();
  }
};

/* ---------------------------------------------------------------- 日终（v1.6：本人班后结账 vs 全网点日终分离） */
PAGES.dayend = async (view) => {
  const d = await api('/dayend');
  const isBranch = !!d.can_branch_close;
  const dayOpen = d.day_status === 'OPEN';
  const cbOpen = d.cashbox_status === 'OPEN';
  let banner = '';
  if (!isBranch) {
    if (d.self_closed) {
      banner = `<div class="alert info flex" style="align-items:center;flex-wrap:wrap"><div><b>本人已完成今日班后结账</b>（现金箱已关闭），全网点其他同事不受影响。如需继续练习柜面业务，可点击下方「重新签到开班」。</div><span style="flex:1"></span><button class="btn primary sm" id="btnReopenShift">重新签到开班</button></div>`;
    } else {
      banner = `<div class="alert info small">💡 学生端执行的是<b>「本人班后结账」</b>：只关闭你自己的现金箱并结束本人当日柜面营业，<b>不会关闭整个网点的营业日，也不会影响其他同学做题</b>。</div>`;
    }
  } else {
    banner = `<div class="alert warn small">⚠️ 教师/管理端执行的是<b>「全网点日终结账」</b>：会停止本网点全部学生当日柜面交易。若只是让个别学生下班，请让学生在本人页面做班后结账。查看学生个人状态请点 <a style="text-decoration:underline;cursor:pointer" onclick="go('teller')">开课与网点营业控制台</a>。</div>`;
  }
  view.innerHTML = `
    <div class="page-head"><div><h1>${isBranch ? '全网点日终结账与轧账监控' : '柜员班后结账与日终盘点'}</h1>
      <div class="sub">现金盘点 → 长短款登记 → 凭证核对 → 试算平衡 → ${isBranch ? '全网点结账' : '本人班后结账'}</div></div>
      <span class="spacer"></span><button class="btn sm" onclick="go('teller')">${isBranch ? '开课控制台' : '返回营业准备'}</button></div>
    ${banner}
    <div class="grid cols-4">
      <div class="card stat"><div class="label">营业日</div><div class="value" style="font-size:18px">${esc(d.business_date)}</div></div>
      <div class="card stat"><div class="label">${isBranch ? '本日交易笔数' : '本人今日交易笔数'}</div><div class="value">${d.txn_count}<small>笔</small></div></div>
      <div class="card stat"><div class="label">现金箱应存</div><div class="value">${money(d.cashbox_balance)}<small>元</small></div></div>
      <div class="card stat"><div class="label">试算平衡</div><div class="value" style="font-size:18px">${d.journal_balanced ? '平衡' : '不平衡'}</div></div>
    </div>
    <div class="grid cols-2 mt14">
      <div class="card"><div class="hd"><h3>① 现金盘点</h3></div><div class="bd">
        <div class="field"><label>实点现金（元） <span class="req">*</span></label><input id="cnt" type="number" step="0.01" value="${d.cashbox_balance}" ${(!dayOpen || !cbOpen) ? 'disabled' : ''}></div>
        <div class="small muted mt8">系统应存 ${money(d.cashbox_balance)} 元；账实不符将登记长短款并留痕。盘点结果提交后本页保持显示。</div>
        <button class="btn primary mt14" id="btnCount" ${(!dayOpen || !cbOpen) ? 'disabled' : ''}>提交盘点结果</button>
        ${(!dayOpen || !cbOpen) ? `<div class="small muted mt8">${!dayOpen ? '网点未开门或已关账，暂不可盘点。' : '需先在营业准备签到并领用现金箱才能盘点（已完成班后结账请先重新签到）。'}</div>` : ''}
        <div id="cntRes" class="mt14"></div>
      </div></div>
      <div class="card"><div class="hd"><h3>② ${isBranch ? '全网点结账检查' : '本人班后结账检查'}</h3></div><div class="bd">
        <dl class="kv">
          <dt>我的现金箱状态</dt><dd>${d.cashbox_status || '—（教师无个人现金箱）'}</dd>
          <dt>本人已领用未使用凭证</dt><dd>${d.vouchers_issued_unused} 张</dd>
          <dt>本人今日已用凭证</dt><dd>${d.vouchers_used} 张</dd>
          <dt>借贷合计</dt><dd>${money(d.total_debit)} 元（差 ${money(d.journal_diff)} 元）</dd>
        </dl>
        <button class="btn ${isBranch ? 'danger' : 'primary'} mt14" id="btnClose" ${(isBranch ? !dayOpen : (!dayOpen || !cbOpen || d.self_closed)) ? 'disabled' : ''}>${isBranch ? '执行全网点日终结账' : '执行本人班后结账（不影响他人）'}</button>
        <div class="small muted mt8">${isBranch ? '结账后全网点当日停止柜面业务，需教师开启下一营业日（自动顺延日期）。' : '本人结账后仅限制你本人今日继续做现金交易；如需继续练习可随时重新签到开班。'}</div>
      </div></div>
    </div><div id="closeRes" class="mt14"></div>`;

  if ($('#btnReopenShift')) $('#btnReopenShift').onclick = async () => {
    try { await api('/teller/checkin', { method: 'POST', body: {} }); toast('已重新签到开班，可继续办理业务'); render(); }
    catch (e) { toast(e.message, 'err'); }
  };
  $('#btnCount').onclick = async () => {
    const btn = $('#btnCount');
    btn.disabled = true;
    try {
      const r = await api('/dayend/count', { method: 'POST', body: { counted: $('#cnt').value } });
      $('#cntRes').innerHTML = `<div class="alert ${r.matched ? 'ok' : 'warn'}">✓ 盘点完成：系统 ${money(r.system)} 元 / 实点 ${money(r.counted)} 元 / 差额 ${money(r.diff)} 元 ${r.matched ? '，<b>账实相符</b>' : '，已登记长短款'}</div>`;
      toast(r.matched ? '盘点相符，CASH_COUNT 步骤已记录' : '已登记长短款', r.matched ? 'ok' : 'warn');
    } catch (e) { toast(e.message, 'err'); }
    finally { btn.disabled = false; }
  };
  $('#btnClose').onclick = async () => {
    if (!await confirmDanger({ title: '确认日终结账', okText: '确认结账', icon: '🔒',
      text: '结账后今日柜面交易将被冻结：学生本人“班后结账”仅影响本人；若当前为全网点结账，则本网点所有学生今天都不能再办理业务，直到老师开启下一营业日。',
      tip: '请确认现金箱、重要空白凭证与账务已核对平衡；未完成轧账前不要提前结账。' })) return;
    const btn = $('#btnClose');
    btn.disabled = true;
    try {
      const r = await api('/dayend/close', { method: 'POST', body: {} });
      toast(isBranch ? '全网点日终结账完成' : '本人班后结账完成（其他同学不受影响）');
      await render();
      if ($('#closeRes')) $('#closeRes').innerHTML = `<div class="alert ok">✓ ${esc(r.message || '结账完成')}（营业日 ${esc(r.business_date)}，今日交易 ${r.txn_count} 笔）</div>`;
    } catch (e) { toast(e.message, 'err'); btn.disabled = false; }
  };
};

/* ---------------------------------------------------------------- 任务（v1.6：左列表右详情主从工作台 + 课程筛选 + 委托书预填 + 跟做直达） */
function taskStatusOf(t) {
  if (!t.my_status) return 'NOT_ASSIGNED';
  return t.my_status;
}

PAGES.tasks = async (view) => {
  S.taskFilter = S.taskFilter || { pill: 'ALL', course: '', q: '' };
  const d = await api('/tasks');
  S.taskListCache = d.items;
  const courses = Array.from(new Set(d.items.map((t) => t.course).filter(Boolean)));

  view.innerHTML = `
    <div class="page-head"><div><h1>实训任务中心</h1>
      <div class="sub">左侧选择任务（仅预览不自动开始）→ 右侧查看委托书与步骤指引 → 点「去办理」自动定位页面并预填参数</div></div>
      <span class="spacer"></span><button class="btn sm" onclick="go('teller')">营业准备 / 签到</button>
      <button class="btn sm primary" id="tkGotoFocus">继续当前跟做任务</button></div>
    <div class="task-shell">
      <div class="card task-list-card">
        <div class="bd" style="padding:10px 12px;border-bottom:1px solid var(--line)">
          <div class="pill-filter" id="tkPills">
            ${[['ALL', '全部'], ['IN_PROGRESS', '进行中'], ['ASSIGNED', '老师布置'], ['SUBMITTED', '待复核'], ['SCORED', '已评分'], ['MYROLE', '本岗位']]
              .map(([k, l]) => `<button class="${S.taskFilter.pill === k ? 'on' : ''}" data-pill="${k}">${l}</button>`).join('')}
          </div>
          <div class="inline mt8" style="gap:6px">
            <select id="tkCourse" style="flex:1;min-width:0;font-size:12px">
              <option value="">全部课程/模块</option>
              ${courses.map((c) => `<option value="${esc(c)}" ${S.taskFilter.course === c ? 'selected' : ''}>${esc(c)}</option>`).join('')}
            </select>
            <input id="tkQ" placeholder="搜索编号/名称" value="${esc(S.taskFilter.q || '')}" style="width:116px;font-size:12px">
          </div>
        </div>
        <div class="task-list-scroll" id="tkListScroll"></div>
      </div>
      <div id="taskDetailHost" class="task-detail-sticky"><div class="loading">正在加载任务详情…</div></div>
    </div>`;

  const filterItems = () => {
    const f = S.taskFilter;
    return S.taskListCache.filter((t) => {
      if (f.pill === 'IN_PROGRESS' && !(t.my_status === 'IN_PROGRESS' || t.my_status === 'PENDING')) return false;
      if (f.pill === 'ASSIGNED' && !(t.assignment_id && t.assign_source === 'TEACHER')) return false;
      if (f.pill === 'SUBMITTED' && t.my_status !== 'SUBMITTED') return false;
      if (f.pill === 'SCORED' && t.my_status !== 'SCORED') return false;
      if (f.pill === 'MYROLE' && !(t.role === S.me.role || t.role === 'ALL')) return false;
      if (f.course && t.course !== f.course) return false;
      if (f.q && !((t.code || '').toLowerCase().includes(f.q.toLowerCase()) || (t.name || '').includes(f.q))) return false;
      return true;
    });
  };

  const paintList = () => {
    const list = filterItems();
    if (!list.length) {
      $('#tkListScroll').innerHTML = '<div class="empty small">当前筛选条件下没有任务。可点击上方「全部」或切换其他课程。</div>';
      $('#taskDetailHost').innerHTML = '<div class="card"><div class="empty">请切换左侧筛选条件选择任务</div></div>';
      return;
    }
    if (!list.some((t) => t.id === S.openTaskId)) S.openTaskId = list[0].id;
    $('#tkListScroll').innerHTML = list.map((t) => {
      const st = taskStatusOf(t);
      return `<div class="task-item ${t.id === S.openTaskId ? 'active' : ''}" data-tpick="${t.id}">
        <div class="flex" style="align-items:center;justify-content:space-between;gap:6px">
          <b style="font-size:13px">${esc(t.code)} ${esc(t.name)}</b>
          ${taskTag(st, t.my_status ? null : (t.assign_source === 'TEACHER' ? '已布置' : '未开始'))}
        </div>
        <div class="flex small muted mt8" style="align-items:center;justify-content:space-between">
          <span>${esc(t.chapter || t.course || '')} · ${esc(t.role_name || roleCn(t.role))}</span>
          <span style="white-space:nowrap">进度 ${t.done_steps || 0}/${t.step_count || 0}${t.my_status === 'SCORED' ? ' · ' + money(t.my_score || 0, 0) + '分' : ''}</span>
        </div></div>`;
    }).join('');
    view.querySelectorAll('[data-tpick]').forEach((el) => {
      el.onclick = () => {
        S.openTaskId = Number(el.dataset.tpick);
        S._openedExplicitTask = true;
        view.querySelectorAll('.task-item').forEach((x) => x.classList.toggle('active', Number(x.dataset.tpick) === S.openTaskId));
        renderTaskDetailInto($('#taskDetailHost'), S.openTaskId);
      };
    });
    renderTaskDetailInto($('#taskDetailHost'), S.openTaskId);
  };

  // 供详情页内提交/重做等动作局部刷新左侧进度而不滚屏、不清空详情
  S.refreshTasksWorkspace = async () => {
    const nd = await api('/tasks');
    S.taskListCache = nd.items;
    paintList();
  };

  view.querySelectorAll('[data-pill]').forEach((b) => {
    b.onclick = () => { S.taskFilter.pill = b.dataset.pill; view.querySelectorAll('#tkPills button').forEach((x) => x.classList.toggle('on', x === b)); paintList(); };
  });
  $('#tkCourse').onchange = () => { S.taskFilter.course = $('#tkCourse').value; paintList(); };
  let qTimer = null;
  $('#tkQ').oninput = () => { clearTimeout(qTimer); qTimer = setTimeout(() => { S.taskFilter.q = $('#tkQ').value.trim(); paintList(); }, 200); };
  $('#tkGotoFocus').onclick = async () => {
    try {
      const r = await api('/my/active-task');
      if (r.item && r.item.task_id) { S.openTaskId = r.item.task_id; paintList(); }
      else toast('当前没有正在跟做的任务，请先在右侧选择一个任务点击开始', 'warn');
    } catch (e) { toast(e.message, 'err'); }
  };
  paintList();
};

async function taskPrepareCached(taskId) {
  S._prepCache = S._prepCache || {};
  if (!S._prepCache[taskId]) S._prepCache[taskId] = api('/tasks/' + taskId + '/prepare').catch(() => ({ accounts: [], suggest_amount: 1000 }));
  return S._prepCache[taskId];
}

async function renderTaskDetailInto(host, taskId) {
  if (!host) return;
  const t = (S.taskListCache || []).find((x) => x.id === Number(taskId));
  if (!t) { host.innerHTML = '<div class="card"><div class="empty">请选择左侧一个实训任务</div></div>'; return; }
  let info = null;
  try {
    const [prep, full] = await Promise.all([
      taskPrepareCached(t.id),
      t.assignment_id ? api('/assignments/' + t.assignment_id) : Promise.resolve(null),
    ]);
    info = { prep, full };
  } catch (e) {
    host.innerHTML = `<div class="card"><div class="alert bad">加载任务详情失败：${esc(e.message)}</div></div>`;
    return;
  }
  if (S.openTaskId !== Number(taskId) || !document.body.contains(host)) return;

  const full = info.full;
  const steps = full ? full.steps : JSON.parse(t.steps || '[]').map((s) => ({ code: s.code, title: s.title, weight: s.weight, done: (t.done_codes || []).includes(s.code), hint: s.hint || '按业务页面操作指引完成该步骤', route: s.route || 'tasks', vm: s.vm, biz: s.biz, warn: false, note: '' }));
  const st = full ? full.status : (t.my_status || 'NOT_STARTED');
  const doneCnt = steps.filter((s) => s.done).length;
  const nextIdx = steps.findIndex((s) => !s.done);
  const curStepIdx = nextIdx >= 0 ? nextIdx : steps.length - 1;
  const accs = info.prep.accounts || [];
  const defAcc = accs[0] || null;
  const amtDefault = info.prep.suggest_amount || 1000;

  const stepsHtml = steps.map((s, i) => `
    <div class="vstep ${s.done ? 'done' : (i === curStepIdx && st !== 'SCORED' ? 'cur' : '')}">
      <div class="vn">${s.done ? '✓' : i + 1}</div>
      <div style="flex:1;min-width:0">
        <div class="flex" style="align-items:center;justify-content:space-between;gap:8px">
          <b>${esc(s.title)}</b>
          <span class="small muted" style="white-space:nowrap">${s.weight} 分</span>
        </div>
        ${s.hint ? `<div class="small muted mt8" style="line-height:1.6">${esc(s.hint)}</div>` : ''}
        ${s.warn && !s.done ? `<div class="small mt8" style="color:#b45309">⚠ ${esc(s.note)}</div>` : ''}
        ${!s.done && st !== 'SCORED' ? `<div class="mt8"><button class="btn sm ${i === curStepIdx ? 'primary' : ''}" data-gostep="${i}">去办理这一步 →</button></div>` : ''}
      </div>
    </div>`).join('');

  const showPrepBox = !!(accs.length && steps.some((s) => ['deposit', 'withdraw', 'transfer', 'customers', 'voucherMgmt'].includes(s.route || '')));
  let footer = '';
  if (st === 'SCORED') {
    footer = `<div class="flex" style="flex-wrap:wrap;gap:8px;align-items:center">
      <span class="tag ok">老师已评分：${money(full.score != null ? full.score : full.auto_score, 1)} 分</span>
      <button class="btn primary sm" id="dtReport">查看 / 打印实训报告</button>
      <button class="btn sm" id="dtRetry">重新挑战（重做）</button></div>`;
  } else if (st === 'SUBMITTED') {
    footer = `<div class="alert info small">已提交老师复核（提交时间：${esc(full.submitted_at || full.finished_at || '')}）。老师复核后此处会更新为最终成绩与评语。</div>
      <div class="flex" style="flex-wrap:wrap;gap:8px">
      <button class="btn sm primary" id="dtResume">继续补做（撤回待提交状态）</button>
      <button class="btn sm" id="dtReport">查看当前实训报告</button>
      <button class="btn sm" id="dtRetry">全部重做</button></div>`;
  } else if (!t.assignment_id || st === 'PENDING') {
    footer = `<div class="flex" style="flex-wrap:wrap;gap:8px">
      <button class="btn primary" id="dtStartGo">开始任务并去第一步办理 →</button>
      <button class="btn" id="dtStart">仅开始任务（留在本页查看指引）</button></div>`;
  } else {
    footer = `<div class="flex" style="flex-wrap:wrap;gap:8px;align-items:center">
      ${nextIdx >= 0 ? `<button class="btn primary" id="dtDoNext">去办理下一步：${esc(steps[nextIdx].title)} →</button>` : ''}
      <button class="btn ${nextIdx < 0 ? 'primary' : ''}" id="dtSubmit">提交给老师复核</button>
      <button class="btn" id="dtRefresh">刷新进度</button>
      <button class="btn sm" id="dtReport">实训报告</button>
      <button class="btn sm" id="dtRetry">重做</button></div>`;
  }

  host.innerHTML = `<div class="card">
    <div class="hd" style="align-items:flex-start">
      <div><h3 style="font-size:16px">${esc(t.code)} ${esc(t.name)}</h3>
        <div class="small muted mt8">${esc(t.chapter || t.course || '')} · 目标岗位：<b>${esc(t.role_name || roleCn(t.role))}</b></div></div>
      <span class="spacer" style="flex:1"></span>
      ${taskTag(st === 'NOT_STARTED' ? 'NOT_ASSIGNED' : st, st === 'NOT_STARTED' ? '未开始' : null)}
      <span class="badge-num" style="margin-left:8px">${money(full ? (full.auto_score || 0) : (t.auto_score || 0), 1)} 分</span>
    </div>
    <div class="bd">
      ${full && full.assign_note ? `<div class="alert info small">👨‍🏫 <b>老师布置要求：</b>${esc(full.assign_note)}</div>` : ''}
      <div class="alert info small" style="line-height:1.6"><b>实训目标与业务背景：</b>${esc(t.objective || '')}</div>
      ${showPrepBox ? `<div class="card" style="background:#f8fafc;margin:12px 0;padding:10px 12px;border-style:dashed">
        <div class="flex small" style="flex-wrap:wrap;gap:10px;align-items:center">
          <b>委托书示例参数</b>
          <label>练习账号 <select id="prefAccSel" style="max-width:320px">
            ${accs.map((a) => `<option value="${esc(a.account_no)}">${esc(a.account_no)}（${esc(a.customer_name)}，余额 ${money(a.balance, 0)}）</option>`).join('')}
          </select></label>
          <label>建议金额 <input id="prefAmt" type="number" step="100" min="100" value="${amtDefault}" style="width:100px"> 元</label>
          <span class="muted">（点「去办理这一步」时自动带入对应页面，仍需你核对后亲自提交）</span>
        </div></div>` : ''}
      <div class="flex small" style="justify-content:space-between;margin:12px 0 8px">
        <span><b>操作步骤与评分点</b>（已完成 ${doneCnt} / ${steps.length} 步）</span>
        <span class="small muted">${st === 'IN_PROGRESS' ? '聚焦进行中：只有本任务会记录新步骤' : ''}</span></div>
      <div class="pbar mb8"><i style="width:${steps.length ? Math.round(doneCnt * 100 / steps.length) : 0}%"></i></div>
      <div class="mt8">${stepsHtml}</div>
      ${full && full.teacher_comment ? `<div class="alert ok small">教师评语：${esc(full.teacher_comment)}</div>` : ''}
      <hr class="sep">
      ${footer}
    </div></div>`;

  host.querySelectorAll('[data-gostep]').forEach((b) => {
    b.onclick = () => {
      const s = steps[Number(b.dataset.gostep)];
      goGuidedForStep(t.id, t.code, t.name, s);
    };
  });
  const doStart = async (andGo) => {
    const r = await api('/tasks/' + t.id + '/start', { method: 'POST', body: {} });
    t.assignment_id = r.assignment_id; t.my_status = r.status;
    S.openTaskId = t.id;
    if (S.refreshTasksWorkspace) await S.refreshTasksWorkspace();
    if (andGo && steps[curStepIdx]) {
      goGuidedForStep(t.id, t.code, t.name, steps[curStepIdx]);
    } else {
      toast('任务已开始并成为你的当前跟做任务');
    }
  };
  if ($('#dtStart')) $('#dtStart').onclick = () => doStart(false).catch((e) => toast(e.message, 'err'));
  if ($('#dtStartGo')) $('#dtStartGo').onclick = () => doStart(true).catch((e) => toast(e.message, 'err'));
  if ($('#dtDoNext')) $('#dtDoNext').onclick = () => goGuidedForStep(t.id, t.code, t.name, steps[nextIdx]).catch((e) => toast(e.message, 'err'));
  if ($('#dtRefresh')) $('#dtRefresh').onclick = async () => {
    await refreshHelper();
    if (S.refreshTasksWorkspace) await S.refreshTasksWorkspace();
    toast('进度已刷新');
  };
  if ($('#dtResume')) $('#dtResume').onclick = async () => {
    try {
      await api('/tasks/' + t.id + '/start', { method: 'POST', body: {} });
      toast('已撤回为进行中，可继续补做');
      if (S.refreshTasksWorkspace) await S.refreshTasksWorkspace();
    } catch (e) { toast(e.message, 'err'); }
  };
  if ($('#dtSubmit')) $('#dtSubmit').onclick = () => {
    const aid = full ? full.assignment_id : t.assignment_id;
    openModal('提交给老师复核', `
      <div class="alert ${doneCnt < steps.length ? 'warn' : 'info'} small">
        本次将提交任务 <b>${esc(t.code)} ${esc(t.name)}</b> 给老师评分。<br>
        当前已完成步骤：<b>${doneCnt} / ${steps.length}</b>，自动得分：<b>${full ? full.auto_score : 0} 分</b>。<br>
        ${doneCnt < steps.length ? '<br>提示：还有步骤未完成，老师会结合已完成步骤与你的业务规范给出复核分。若还想自己先补完，请点「取消」继续练习。' : '全部步骤已完成，提交后等待老师最终复核确认即可。'}
      </div>`,
      '<button class="btn" data-close>取消，继续练习</button><button class="btn primary" id="cfSub">确认提交给老师</button>', (mhost, close) => {
        mhost.querySelectorAll('[data-close]').forEach((x) => x.onclick = close);
        $('#cfSub', mhost).onclick = async () => {
          try {
            const r = await api('/assignments/' + aid + '/submit', { method: 'POST', body: {} });
            close(); toast('已提交老师复核');
            await refreshHelper();
            if (S.refreshTasksWorkspace) await S.refreshTasksWorkspace();
          } catch (e) { toast(e.message, 'err'); }
        };
      });
  };
  if ($('#dtReport')) $('#dtReport').onclick = () => reportModal(full.assignment_id);
  if ($('#dtRetry')) $('#dtRetry').onclick = () => {
    const aid = full ? full.assignment_id : t.assignment_id;
    confirmRetryAssignment(aid, async () => {
      await refreshHelper();
      if (S.refreshTasksWorkspace) await S.refreshTasksWorkspace();
    });
  };
}

function confirmRetryAssignment(aid, onDone) {
  openModal('确认重新挑战该任务', '<div class="alert warn">重新挑战会清空本任务已有的步骤勾选和成绩（<b>不影响你已经入账的真实业务流水</b>），重新从第 1 步开始记录。确认重新开始吗？</div>',
    '<button class="btn" data-close>取消</button><button class="btn primary" id="rtOk">确认清空并重新开始</button>', (host, close) => {
      host.querySelectorAll('[data-close]').forEach((x) => x.onclick = close);
      $('#rtOk', host).onclick = async () => {
        try {
          await api('/assignments/' + aid + '/retry', { method: 'POST', body: {} });
          close(); toast('已重置进度，任务已重新开始');
          if (onDone) await onDone(); else render();
        } catch (e) { toast(e.message, 'err'); }
      };
    });
}

// 兼容外部直接调用 openTask（改为切到任务中心对应项，而非在底部弹出）
async function openTask(id) {
  S.openTaskId = Number(id);
  S._openedExplicitTask = true;
  if (S.route !== 'tasks') await go('tasks');
  else if (S.refreshTasksWorkspace) await S.refreshTasksWorkspace();
}

async function goGuidedForStep(taskId, taskCode, taskName, step) {
  try {
    await startGuidedStep(taskId, taskCode, taskName, step);
  } catch (e) { toast(e.message, 'err'); }
}

async function startGuidedStep(taskId, taskCode, taskName, step) {
  // 1. 先确保任务开始并设为唯一聚焦任务（后端会保持旧进度，SCORED 任务不会静默清分）
  const stRes = await api('/tasks/' + taskId + '/start', { method: 'POST', body: {} });
  if (stRes.need_retry) { toast('该任务老师已评分；如需重做请点「重新挑战」。', 'warn'); return; }
  S.openTaskId = taskId;
  S.taskPrefillTask = taskCode;
  const prep = await taskPrepareCached(taskId);
  const accs = prep.accounts || [];
  // 若详情面板有委托书选择框，优先取学生选好的账号与金额
  const selEl = $('#prefAccSel');
  const amtEl = $('#prefAmt');
  let accNo = (selEl && selEl.value) || (accs[0] && accs[0].account_no) || '';
  let amount = (amtEl && amtEl.value) || prep.suggest_amount || 1000;
  let found = accs.find((a) => a.account_no === accNo) || accs[0] || null;
  let toAcc = (accs.find((a) => a.account_no !== (found && found.account_no)) || {}).account_no || '';

  const route = step.route || 'tasks';
  const routeBiz = { deposit: 'DEPOSIT', withdraw: 'WITHDRAW', transfer: 'TRANSFER' }[route];
  S.taskPrefill = {
    taskId, taskCode, taskName, stepCode: step.code, route,
    account_no: accNo, customer_name: found ? found.customer_name : '',
    to_account_no: toAcc, amount: amount, biz: step.biz || routeBiz || '', memo: taskName,
  };
  S.pickAccount = null;

  if (route === 'voucherMgmt') {
    if (typeof VM !== 'undefined') {
      const vm = step.vm || {};
      VM.group = vm.group || 'chq';
      VM.action = vm.action || 'SELL';
      if (vm.ledgerTab) VM.ledgerTab = vm.ledgerTab;
      if (step.code === 'CARD_PWD_SAFE') { VM.action = 'PWD'; VM.pwdMode = 'PWD_CHANGE'; }
      if (step.code === 'CARD_PWD_RESET') { VM.action = 'PWD'; VM.pwdMode = 'PWD_RESET'; }
      VM.prefillVoucherNo = '';
      if (accNo) {
        try { await vmLoadAccount({ account_no: String(accNo) }); } catch (e) { console.warn('prefill vmLoadAccount', e); }
      }
      if (step.code === 'CHQ_STOP_PAY') VM.ledgerTab = 'stock';
    }
    await go('voucherMgmt');
    setTimeout(() => {
      if (step.code === 'CHQ_VERIFY') {
        const s0 = document.querySelector('[data-k="verify_reason"]');
        if (s0) { s0.value = 'ACCOUNT_CLOSE'; s0.style.borderColor = '#f59e0b'; }
      }
    }, 180);
    toast('已为你打开对应业务页并载入练习账号，请核对后提交');
    return;
  }
  if (route === 'customers') {
    S._q = found ? found.customer_name : '';
    S._qManual = false; // v2.1：引导只自动筛选展示，不代替学生主动查询给分
    await go('customers');
    toast('已按委托书客户姓名筛选；请点击「查询」或点击客户所在行打开详情，完成「查询客户与账户」');
    return;
  }
  if (route === 'trade') {
    if (step.code.startsWith('CARD_CREDIT')) S.wantTradeTab = 'credit';
    else if (step.code === 'AGENT_PAYROLL') S.wantTradeTab = 'agent';
    else S.wantTradeTab = 'bill';
    await go('trade');
    return;
  }
  if (route === 'compliance') { await go('compliance'); return; }
  await go(route);
  if (route === 'deposit' || route === 'withdraw' || route === 'transfer') {
    toast('已带入委托书账号与金额，核对无误后点击提交');
  } else if (route === 'teller') {
    toast('已到达营业准备页，请按当前高亮步骤签到或领用');
  }
}

/* ---------------------------------------------------------------- 教师：进度看板 + 任务库可视化布置与建任务 */
PAGES.teacher = async (view) => {
  S.teacherTab = S.teacherTab || 'board';
  const tabsHtml = `<div class="flex mt14" style="gap:8px">
    <button class="btn ${S.teacherTab === 'board' ? 'primary' : ''}" data-ttab="board">学生进度与评分看板</button>
    <button class="btn ${S.teacherTab === 'library' ? 'primary' : ''}" data-ttab="library">任务库与可视化建任务</button></div>`;
  view.innerHTML = `
    <div class="page-head"><div><h1>任务布置与评分</h1>
      <div class="sub">一键布置课堂任务 → 实时查看全员进度（含未开始学生）→ 集中复核提交 → 评语与调分留痕</div></div>
      <span class="spacer"></span>
      <a class="btn" href="/api/export/scores.csv">导出班级成绩 CSV</a>
      <button class="btn primary" id="tQuickAssign">＋ 布置任务给学生</button></div>
    ${tabsHtml}<div id="tTabBody" class="mt14"><div class="loading">加载中…</div></div>`;
  view.querySelectorAll('[data-ttab]').forEach((b) => {
    b.onclick = () => { S.teacherTab = b.dataset.ttab; render(); };
  });
  $('#tQuickAssign').onclick = () => openAssignModal();
  if (S.teacherTab === 'library') await renderTeacherLibrary($('#tTabBody'));
  else await renderTeacherBoard($('#tTabBody'));
};

async function renderTeacherBoard(host) {
  S.teacherFilter = S.teacherFilter || { status: '', task_id: '', role: '', only_teacher: false, q: '' };
  const f = S.teacherFilter;
  const [tasks, cat] = await Promise.all([api('/tasks'), api('/tasks/catalog')]);
  S._taskCatalog = cat;

  host.innerHTML = `
    <div class="grid cols-4 mb8" id="tbStatCards"></div>
    <div class="card"><div class="bd" style="padding:12px">
      <div class="flex small" style="flex-wrap:wrap;gap:10px;align-items:center">
        <label>状态 <select id="bfStatus">
          <option value="" ${f.status === '' ? 'selected' : ''}>全部已开始/已布置</option>
          <option value="SUBMITTED" ${f.status === 'SUBMITTED' ? 'selected' : ''}>只看待老师复核</option>
          <option value="IN_PROGRESS" ${f.status === 'IN_PROGRESS' ? 'selected' : ''}>进行中</option>
          <option value="SCORED" ${f.status === 'SCORED' ? 'selected' : ''}>已评分</option>
          <option value="NOT_ASSIGNED" ${f.status === 'NOT_ASSIGNED' ? 'selected' : ''}>未开始（含待开始）</option>
        </select></label>
        <label>任务 <select id="bfTask"><option value="">全部任务</option>
          ${tasks.items.map((t) => `<option value="${t.id}" ${String(f.task_id) === String(t.id) ? 'selected' : ''}>${esc(t.code)} ${esc(t.name)}</option>`).join('')}
        </select></label>
        <label>岗位 <select id="bfRole"><option value="">全部岗位</option>
          ${cat.roles.map((r) => `<option value="${esc(r.code)}" ${f.role === r.code ? 'selected' : ''}>${esc(r.name)}</option>`).join('')}
        </select></label>
        <label style="cursor:pointer"><input type="checkbox" id="bfOnlyT" ${f.only_teacher ? 'checked' : ''}> 只看老师布置</label>
        <input id="bfQ" placeholder="学生姓名/账号" value="${esc(f.q || '')}" style="width:140px">
        <button class="btn sm" id="bfReset">重置筛选</button>
      </div></div></div>
    <div class="card mt14"><div class="hd"><h3>学生实训进度明细</h3><span class="spacer"></span><span class="small muted" id="bfCount"></span></div>
      <div class="bd tight" id="tbRows"><div class="loading">加载看板数据…</div></div></div>`;

  const qs = () => {
    const p = new URLSearchParams();
    if (f.status) p.set('status', f.status);
    if (f.task_id) p.set('task_id', f.task_id);
    if (f.role) p.set('role', f.role);
    if (f.only_teacher) p.set('only_teacher', '1');
    if (f.q) p.set('q', f.q);
    return p.toString();
  };

  const load = async () => {
    const b = await api('/tasks/board?' + qs());
    const s0 = b.summary || {};
    $('#tbStatCards').innerHTML = [
      ['IN_PROGRESS', '进行中任务', s0.in_progress || 0, ''],
      ['SUBMITTED', '待老师复核（点击筛选）', s0.submitted || 0, 'accent'],
      ['SCORED', '已复核评分', s0.scored || 0, ''],
      ['ALL', '本页当前显示记录', s0.total_rows || 0, ''],
    ].map(([k, label, val, cls]) => `<div class="card stat ${cls} ${k !== 'ALL' ? 'clickable' : ''}" ${k !== 'ALL' ? `data-stat-f="${k}" style="cursor:pointer"` : ''}><div class="label">${label}</div><div class="value">${val}<small>份</small></div></div>`).join('');
    host.querySelectorAll('[data-stat-f]').forEach((el) => {
      el.onclick = () => { f.status = el.dataset.statF; $('#bfStatus').value = f.status; load(); };
    });
    $('#bfCount').textContent = `显示 ${b.items.length} 条 · 学生共 ${s0.student_count || 0} 人`;
    $('#tbRows').innerHTML = table([
      { title: '学生 / 岗位', render: (r) => `<b>${esc(r.real_name)}</b><div class="small muted">${esc(r.role_name)}（${esc(r.username)}）</div>` },
      { title: '实训任务', render: (r) => `<b>${esc(r.code)}</b> ${esc(r.task_name)}<div class="small muted">${esc(r.chapter || r.course || '')} · ${r.source === 'TEACHER' ? '老师布置' : '自主练习'}</div>` },
      { title: '步骤进度', render: (r) => `<span class="small">${r.done_steps}/${r.total_steps}</span>` },
      { title: '状态', render: (r) => taskTag(r.status, r.status_name) },
      { title: '自动分', cls: 'num', render: (r) => money(r.auto_score || 0, 1) },
      { title: '调整', cls: 'num', render: (r) => (r.manual_adjust ? money(r.manual_adjust, 1) : '0') },
      { title: '总分', cls: 'num', render: (r) => `<b>${r.score == null ? money(r.auto_score || 0, 1) : money(r.score, 1)}</b>` },
      { title: '操作', cls: 'right', render: (r) => (r.assignment_id
        ? `<div style="white-space:nowrap"><button class="btn sm primary" data-adj="${r.assignment_id}">${r.status === 'SUBMITTED' ? '复核评分' : '评分/调分'}</button> <button class="btn sm" data-rep="${r.assignment_id}">报告</button> <button class="btn sm" data-reset="${r.assignment_id}" title="重置让学生重做">重置</button></div>`
        : `<button class="btn sm primary" data-give-task="${r.task_id}" data-give-stu="${r.student_id}">布置给该生</button>`) },
    ], b.items, { empty: '当前筛选下暂无记录。点右上角「＋ 布置任务给学生」可把课程任务一键布置到班级或全体学生。' });

    host.querySelectorAll('[data-adj]').forEach((b) => { b.onclick = () => adjustModal(b.dataset.adj, load); });
    host.querySelectorAll('[data-rep]').forEach((b) => { b.onclick = () => reportModal(b.dataset.rep); });
    host.querySelectorAll('[data-reset]').forEach((b) => { b.onclick = () => confirmRetryAssignment(b.dataset.reset, load); });
    host.querySelectorAll('[data-give-task]').forEach((b) => {
      b.onclick = () => openAssignModal([Number(b.dataset.giveTask)], [Number(b.dataset.giveStu)], load);
    });
  };

  $('#bfStatus').onchange = () => { f.status = $('#bfStatus').value; load(); };
  $('#bfTask').onchange = () => { f.task_id = $('#bfTask').value; load(); };
  $('#bfRole').onchange = () => { f.role = $('#bfRole').value; load(); };
  $('#bfOnlyT').onchange = () => { f.only_teacher = $('#bfOnlyT').checked; load(); };
  let tq = null;
  $('#bfQ').oninput = () => { clearTimeout(tq); tq = setTimeout(() => { f.q = $('#bfQ').value.trim(); load(); }, 250); };
  $('#bfReset').onclick = () => { S.teacherFilter = { status: '', task_id: '', role: '', only_teacher: false, q: '' }; render(); };
  await load();
}

async function renderTeacherLibrary(host) {
  const [tasks, cat] = await Promise.all([api('/tasks'), api('/tasks/catalog')]);
  S._taskCatalog = cat;
  S._libChecked = S._libChecked || new Set();

  host.innerHTML = `
    <div class="card"><div class="hd"><h3>课程任务库（${tasks.items.length} 个）</h3><span class="spacer"></span>
      <button class="btn sm" id="libSelE">选中全部内置课程任务</button>
      <button class="btn sm" id="libClearChk">清空勾选</button>
      <button class="btn primary sm" id="libAssignSel">布置已选任务（<span id="libSelN">0</span>）</button>
      <button class="btn primary" id="newTask">＋ 新建可视化任务</button></div>
      <div class="bd tight">
      ${table([
        { title: '<input type="checkbox" id="libAllChk">', render: (t) => `<input type="checkbox" data-libchk="${t.id}" ${S._libChecked.has(t.id) ? 'checked' : ''}>` },
        { title: '编号 / 任务名称', render: (t) => `<b>${esc(t.code)}</b> ${esc(t.name)}${t.builtin ? '' : ' <span class="tag info">自定义</span>'}<div class="small muted">${esc(t.chapter || '')}</div>` },
        { title: '课程', key: 'course' },
        { title: '岗位', render: (t) => esc(t.role_name || roleCn(t.role)) },
        { title: '步骤', cls: 'num', render: (t) => (t.step_count || 0) + ' 步' },
        { title: '已布置记录', cls: 'num', key: 'assigned' },
        { title: '发布状态', render: (t) => tag(t.published ? 'POSTED' : 'CLOSED', t.published ? '已发布' : '已下架') },
        { title: '操作', cls: 'right', render: (t) => `<div style="white-space:nowrap">
          <button class="btn sm primary" data-libassign="${t.id}">布置</button>
          <button class="btn sm" data-libedit="${t.id}">编辑${t.builtin ? '(另存)' : ''}</button>
          <button class="btn sm" data-libpub="${t.id}" data-pub="${t.published ? 0 : 1}">${t.published ? '下架' : '上架'}</button></div>` },
      ], tasks.items)}
      </div></div>`;

  const updN = () => { $('#libSelN').textContent = S._libChecked.size; };
  updN();
  host.querySelectorAll('[data-libchk]').forEach((c) => {
    c.onchange = () => { const id = Number(c.dataset.libchk); if (c.checked) S._libChecked.add(id); else S._libChecked.delete(id); updN(); };
  });
  $('#libAllChk').onchange = (e) => { tasks.items.forEach((t) => { if (e.target.checked) S._libChecked.add(t.id); else S._libChecked.delete(t.id); }); renderTeacherLibrary(host); };
  $('#libClearChk').onclick = () => { S._libChecked.clear(); renderTeacherLibrary(host); };
  $('#libSelE').onclick = () => { tasks.items.filter((t) => t.code && t.code.startsWith('E')).forEach((t) => S._libChecked.add(t.id)); renderTeacherLibrary(host); };
  $('#libAssignSel').onclick = () => {
    if (!S._libChecked.size) return toast('请先勾选要布置的任务（可点「选中全部内置课程任务」）', 'warn');
    openAssignModal(Array.from(S._libChecked));
  };
  $('#newTask').onclick = () => taskForm(null, cat);
  host.querySelectorAll('[data-libassign]').forEach((b) => { b.onclick = () => openAssignModal([Number(b.dataset.libassign)]); });
  host.querySelectorAll('[data-libedit]').forEach((b) => {
    b.onclick = () => { const t = tasks.items.find((x) => x.id === Number(b.dataset.libedit)); taskForm(t, cat); };
  });
  host.querySelectorAll('[data-libpub]').forEach((b) => {
    b.onclick = async () => {
      try {
        await api('/tasks/' + b.dataset.libpub + '/publish', { method: 'POST', body: { published: b.dataset.pub === '1' } });
        toast(b.dataset.pub === '1' ? '任务已上架（学生可见）' : '任务已下架（学生不再可见，历史成绩保留）');
        renderTeacherLibrary(host);
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function openAssignModal(preTaskIds, preStudentIds, onDone) {
  const cat = S._taskCatalog || await api('/tasks/catalog');
  S._taskCatalog = cat;
  const tasks = (await api('/tasks')).items;
  const checkedTasks = new Set(preTaskIds || []);
  const checkedStus = new Set(preStudentIds || []);
  let mode = preStudentIds ? 'students' : 'all_branch';
  const preCls = cat.classes && cat.classes[0] ? cat.classes[0].id : null;

  openModal('布置课堂任务给学生', `
    <div class="grid cols-2" style="gap:14px">
      <div>
        <div class="flex small" style="margin-bottom:6px"><b>① 勾选任务（已选 <span id="asTaskN">0</span> 个）</b><span style="flex:1"></span>
          <button class="btn sm" id="asPickE">选 E01–E18</button><button class="btn sm" id="asClearT">清空</button></div>
        <div style="max-height:290px;overflow-y:auto;border:1px solid var(--line);border-radius:8px;padding:6px" id="asTaskList">
          ${tasks.map((t) => `<label style="display:flex;gap:8px;padding:5px 6px;border-bottom:1px solid #f1f5f9;font-size:13px;cursor:pointer">
            <input type="checkbox" value="${t.id}" data-as-task ${checkedTasks.has(t.id) ? 'checked' : ''}>
            <span><b>${esc(t.code)}</b> ${esc(t.name)} <span class="muted small">（${esc(t.role_name || roleCn(t.role))}）</span></span></label>`).join('')}
        </div>
      </div>
      <div>
        <b class="small">② 选择接收学生</b>
        <div style="margin-top:8px" class="small">
          <label style="display:block;margin-bottom:6px;cursor:pointer"><input type="radio" name="asMode" value="all_branch" ${mode === 'all_branch' ? 'checked' : ''}> <b>本网点全部学生（推荐，含所有演示岗位账号）</b></label>
          <label style="display:block;margin-bottom:6px;cursor:pointer"><input type="radio" name="asMode" value="class" ${mode === 'class' ? 'checked' : ''}> 按班级：<select id="asClass" style="margin-left:4px">
            ${(cat.classes || []).map((c) => `<option value="${c.id}" ${c.id === preCls ? 'selected' : ''}>${esc(c.name)}（在册 ${c.student_count} 人）</option>`).join('')}</select></label>
          <label style="display:block;margin-bottom:6px;cursor:pointer"><input type="radio" name="asMode" value="students" ${mode === 'students' ? 'checked' : ''}> 手动勾选指定学生</label>
        </div>
        <div style="max-height:150px;overflow-y:auto;border:1px solid var(--line);border-radius:8px;padding:4px 6px;margin-top:6px">
          ${(cat.students || []).map((s) => `<label style="display:inline-flex;gap:4px;padding:3px 6px;font-size:12px;cursor:pointer"><input type="checkbox" value="${s.id}" data-as-stu ${checkedStus.has(s.id) ? 'checked' : ''}> ${esc(s.real_name)}<span class="muted">(${esc(roleCn(s.role))})</span></label>`).join('')}
        </div>
        <div class="field mt14"><label>课堂留言 / 完成要求（可选）</label>
          <input id="asNote" placeholder="例如：第 3 节课当堂完成，先做查询再存款，注意凭条核销"></div>
      </div>
    </div>`,
    '<button class="btn" data-close>取消</button><button class="btn primary" id="asOk">确认布置</button>', (host, close) => {
      $('#modalHost .modal').style.width = '900px';
      host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
      const upd = () => { $('#asTaskN', host).textContent = host.querySelectorAll('[data-as-task]:checked').length; };
      host.querySelectorAll('[data-as-task]').forEach((c) => c.onchange = upd);
      upd();
      $('#asPickE', host).onclick = () => { host.querySelectorAll('[data-as-task]').forEach((c) => { const t = tasks.find((x) => x.id === Number(c.value)); if (t && /^E\d+/.test(t.code)) c.checked = true; }); upd(); };
      $('#asClearT', host).onclick = () => { host.querySelectorAll('[data-as-task]').forEach((c) => { c.checked = false; }); upd(); };
      host.querySelectorAll('input[name="asMode"]').forEach((r) => r.onchange = () => { mode = host.querySelector('input[name="asMode"]:checked').value; });
      $('#asOk', host).onclick = async () => {
        const tids = Array.from(host.querySelectorAll('[data-as-task]:checked')).map((c) => Number(c.value));
        const sids = Array.from(host.querySelectorAll('[data-as-stu]:checked')).map((c) => Number(c.value));
        if (!tids.length) return toast('请至少勾选 1 个任务', 'warn');
        if (mode === 'students' && !sids.length) return toast('请至少勾选 1 名学生', 'warn');
        const body = { task_ids: tids, note: $('#asNote', host).value.trim() };
        if (mode === 'all_branch') body.all_branch = true;
        else if (mode === 'class') body.class_id = Number($('#asClass', host).value);
        else body.student_ids = sids;
        try {
          const r = await api('/tasks/assign', { method: 'POST', body });
          close();
          toast(`布置完成：覆盖 ${r.student_count} 名学生 × ${r.task_count} 个任务（新建 ${r.created} 条，原有进度保留 ${r.kept} 条）`, 'ok');
          S.teacherTab = 'board';
          if (S.route !== 'teacher') go('teacher');
          else if (onDone) onDone(); else render();
        } catch (e) { toast(e.message, 'err'); }
      };
    });
}

async function adjustModal(id, onDone) {
  let r;
  try { r = await api('/reports/' + id); } catch (e) { toast(e.message, 'err'); return; }
  const doneList = r.steps.filter((s) => s.done).map((s) => s.title).join('、') || '无';
  const missList = r.steps.filter((s) => !s.done).map((s) => s.title).join('、');
  openModal(`复核评分 · ${r.student} · ${r.task_code}`, `
    <div class="alert info small">
      任务：<b>${esc(r.task_name)}</b> ｜ 当前状态：${esc(r.status_name || r.status)} ｜ 自动分：<b>${money(r.auto_score || 0, 1)}</b> 分<br>
      已完成步骤：${esc(doneList)}${missList ? `<br><span style="color:#b45309">未完成步骤：${esc(missList)}</span>` : ''}
    </div>
    <div class="field mt14"><label>加减分调整（总分 = 自动分 + 调整，范围 0–100 分）</label>
      <input id="adj" type="number" step="1" value="${r.manual_adjust || 0}"></div>
    <div class="flex mt8 small" style="gap:6px;flex-wrap:wrap;align-items:center">
      <span class="muted">快捷给分：</span>
      <button class="btn sm" data-quick="0">按自动分</button>
      <button class="btn sm" data-quick="5">加 5 分鼓励</button>
      <button class="btn sm" data-quick="10">加 10 分</button>
      <button class="btn sm primary" id="adjFull">给满分 100</button>
      <span style="flex:1"></span><b id="adjPreview" style="font-size:15px;color:#1d4ed8"></b></div>
    <div class="field mt14"><label>教师评语（写入学生任务页与实训报告）</label>
      <textarea id="cmt" placeholder="例如：存款金额与凭证使用准确；建议下次先完成客户身份核验再提交业务">${esc(r.teacher_comment || '')}</textarea></div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="ok">保存评分（置为已评分）</button>', (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    const auto = r.auto_score || 0;
    const prev = () => { const a = Number($('#adj', host).value || 0); $('#adjPreview', host).textContent = '预计总分：' + Math.max(0, Math.min(100, auto + a)).toFixed(1) + ' 分'; };
    $('#adj', host).oninput = prev; prev();
    host.querySelectorAll('[data-quick]').forEach((b) => { b.onclick = () => { $('#adj', host).value = b.dataset.quick; prev(); }; });
    $('#adjFull', host).onclick = () => { $('#adj', host).value = (100 - auto).toFixed(1); prev(); };
    $('#ok', host).onclick = async () => {
      try {
        await api('/score/adjust', { method: 'POST', body: { assignment_id: Number(id), adjust: $('#adj', host).value, comment: $('#cmt', host).value } });
        toast('评分已保存并记入成绩历史'); close();
        if (onDone) onDone(); else render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function reportModal(id) {
  const r = await api('/reports/' + id);
  openModal(`实训报告 · ${r.student} · ${r.task_name}`, `<div id="reportPrintArea">
    <div class="flex small muted" style="justify-content:space-between;margin-bottom:8px">
      <span>星河模拟银行 · 实训报告（教学模拟数据）</span><span>${esc(r.status_name || r.status)}</span></div>
    <dl class="kv"><dt>学生</dt><dd>${esc(r.student)}（${esc(r.username)} · ${esc(r.role)}）</dd>
      <dt>课程 / 任务</dt><dd>${esc(r.course || '')} ${esc(r.chapter || '')} — ${esc(r.task_code)} ${esc(r.task_name)}</dd>
      <dt>实验目的</dt><dd>${esc(r.objective || '')}</dd>
      <dt>起止时间</dt><dd>开始 ${esc(r.started_at || '—')} ｜ 提交 ${esc(r.submitted_at || '—')} ｜ 复核 ${esc(r.reviewed_at || '未复核')}</dd>
      <dt>得分</dt><dd><b style="font-size:16px">${r.score == null ? money(r.auto_score || 0, 1) : money(r.score, 1)}</b> 分（自动 ${money(r.auto_score || 0, 1)} + 调整 ${r.manual_adjust || 0}）</dd>
      <dt>教师评语</dt><dd>${esc(r.teacher_comment || '—')}</dd></dl>
    <hr class="sep"><h3 style="font-size:14px">操作步骤完成与评分说明</h3><div class="mt8">${table([
      { title: '步骤', key: 'title' }, { title: '权重', cls: 'num', key: 'weight' },
      { title: '完成', render: (s) => (s.done ? tag('POSTED', '已完成') : tag('CLOSED', '未完成')) },
      { title: '说明', render: (s) => `<span class="small">${esc(s.note || s.detail || (s.done ? '已完成' : '未完成'))}</span>` },
    ], r.steps)}</div>
    <hr class="sep"><h3 style="font-size:14px">本任务相关业务交易记录（已按任务与时间窗口过滤，共 ${r.transactions.length} 笔）</h3><div class="mt8">${table([
      { title: '交易号', key: 'txn_no' }, { title: '类型', render: (t) => TXN_TYPE[t.type] || t.type },
      { title: '金额', cls: 'num', render: (t) => money(t.amount) }, { title: '日期', key: 'business_date' },
    ], r.transactions, { empty: '本任务范围内暂无资金交易记录（纯查询或凭证台账类步骤可查看上方步骤记录）' })}</div>
    ${r.score_reviews && r.score_reviews.length ? `<hr class="sep"><h3 style="font-size:14px">教师评分历史留痕</h3><div class="mt8">${table([
      { title: '时间', key: 'created_at' }, { title: '评分人', key: 'reviewer_name' },
      { title: '调整', cls: 'num', render: (x) => money(x.adjust || 0, 1) }, { title: '总分', cls: 'num', render: (x) => money(x.new_score, 1) },
      { title: '评语', key: 'comment' },
    ], r.score_reviews)}</div>` : ''}
    ${r.errors && r.errors.length ? `<hr class="sep"><div class="alert bad small">操作差错记录 ${r.errors.length} 条：${r.errors.map((e) => esc(e.step_code + ' ' + (e.detail || ''))).join('；')}</div>` : ''}
    ${r.warnings && r.warnings.length ? `<div class="alert warn small">未达标金额/参数尝试提示（不扣分）：${r.warnings.map((e) => esc(e.detail || '')).join('；')}</div>` : ''}
    <div class="small muted mt14">报告生成时间：${esc(r.generated_at)} · 教学模拟数据</div></div>`,
  '<button class="btn" data-close>关闭</button><button class="btn primary" id="rptPrintBtn">打印 / 另存 PDF（仅报告）</button>', (host) => {
    $('#rptPrintBtn', host).onclick = () => {
      document.body.classList.add('printing-report');
      const clean = () => document.body.classList.remove('printing-report');
      window.addEventListener('afterprint', clean, { once: true });
      window.print();
      setTimeout(clean, 1500);
    };
  });
}

async function taskForm(existing, catArg) {
  const cat = catArg || S._taskCatalog || await api('/tasks/catalog');
  S._taskCatalog = cat;
  const isEdit = !!(existing && !existing.builtin);
  const isCopy = !!(existing && existing.builtin);
  let initSteps = [];
  if (existing && existing.steps) {
    try { initSteps = typeof existing.steps === 'string' ? JSON.parse(existing.steps) : existing.steps; } catch (e) { initSteps = []; }
  }
  if (!initSteps.length) initSteps = [{ code: 'DEPOSIT', title: '办理现金存款', weight: 60 }, { code: 'VOUCHER_USE', title: '使用存款凭条', weight: 40 }];
  const defCode = isCopy ? (existing.code + 'X' + String(Math.floor(Math.random() * 90) + 10)) : (isEdit ? existing.code : '');

  openModal(isEdit ? `编辑任务 · ${existing.code}` : (isCopy ? `基于内置任务 ${existing.code} 另存副本` : '新建可视化实训任务'), `
    <div class="form-grid">
      <div class="field"><label>任务编号 <span class="req">*</span></label><input id="tc" value="${esc(defCode)}" ${isEdit ? 'disabled' : ''} placeholder="例如 E19"></div>
      <div class="field"><label>任务名称 <span class="req">*</span></label><input id="tn" value="${esc(existing ? existing.name : '')}" placeholder="例如 活期存款规范操作"></div>
      <div class="field"><label>所属课程</label><input id="tcourse" list="courseDL" value="${esc(existing ? existing.course : '商业银行柜面业务实训')}">
        <datalist id="courseDL"><option value="商业银行柜面业务实训"></option><option value="银行卡与凭证实训"></option><option value="信贷与票据实训"></option><option value="风险合规与反洗钱实训"></option><option value="上市银行财务分析"></option></datalist></div>
      <div class="field"><label>章节</label><input id="tchap" value="${esc(existing && existing.chapter ? existing.chapter : '')}" placeholder="例如 第 3 章 · 现金存取款"></div>
      <div class="field"><label>目标岗位（中文选择）</label><select id="trole">${cat.roles.map((r) => `<option value="${esc(r.code)}" ${existing && existing.role === r.code ? 'selected' : ''}>${esc(r.name)}</option>`).join('')}</select></div>
      <div class="field"><label>任务目标说明</label><input id="tobj" value="${esc(existing ? (existing.objective || '') : '')}" placeholder="一句话描述学生要完成的业务目标"></div>
    </div>
    ${isCopy ? '<div class="alert info small mt8">内置模板受保护，保存后将另存为你自己的自定义副本（不会改动系统内置任务）。</div>' : ''}
    <hr class="sep">
    <div class="flex small" style="align-items:center;margin-bottom:8px">
      <b>评分步骤（直接从业务动作下拉框选择，无需手写代码/JSON）</b><span style="flex:1"></span>
      <button class="btn sm" id="stEven">权重均分</button>
      <button class="btn sm primary" id="stAdd">＋ 添加业务动作</button>
    </div>
    <div class="small muted mb8">当前权重合计：<b id="stSum">0</b>（保存时系统自动按比例折算为 100 分）</div>
    <div id="stRows"></div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="ok">保存并发布任务</button>', (host, close) => {
    $('#modalHost .modal').style.width = '880px';
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    const byCode = {};
    cat.steps.forEach((s) => { byCode[s.code] = s; });

    const addRow = (item) => {
      const wrap = document.createElement('div');
      wrap.className = 'st-row';
      wrap.innerHTML = `
        <select class="st-code">${cat.steps.map((s) => `<option value="${esc(s.code)}" ${item.code === s.code ? 'selected' : ''}>${esc(s.name)}（${esc(s.code)}）</option>`).join('')}</select>
        <input class="st-title" placeholder="步骤显示名称" value="${esc(item.title || '')}">
        <input class="st-w" type="number" min="1" step="1" value="${esc(item.weight || 20)}" title="权重">
        <button class="btn sm st-del" title="删除该步骤">×</button>`;
      $('#stRows', host).appendChild(wrap);
      wrap.querySelector('.st-code').onchange = (e) => {
        const m = byCode[e.target.value];
        if (m) wrap.querySelector('.st-title').value = m.name;
      };
      wrap.querySelector('.st-del').onclick = () => {
        if ($('#stRows', host).children.length <= 1) return toast('至少保留 1 个评分步骤', 'warn');
        wrap.remove(); calcSum();
      };
      wrap.querySelector('.st-w').oninput = calcSum;
      calcSum();
    };
    const calcSum = () => {
      let sum = 0;
      host.querySelectorAll('.st-w').forEach((el) => { sum += Number(el.value || 0); });
      $('#stSum', host).textContent = sum;
    };
    initSteps.forEach(addRow);
    $('#stAdd', host).onclick = () => addRow({ code: cat.steps[0].code, title: cat.steps[0].name, weight: 10 });
    $('#stEven', host).onclick = () => {
      const ws = Array.from(host.querySelectorAll('.st-w'));
      if (!ws.length) return;
      const base = Math.floor(100 / ws.length);
      ws.forEach((w, i) => { w.value = i === ws.length - 1 ? (100 - base * (ws.length - 1)) : base; });
      calcSum();
    };

    $('#ok', host).onclick = async () => {
      const steps = Array.from(host.querySelectorAll('#stRows .st-row')).map((row) => ({
        code: row.querySelector('.st-code').value,
        title: row.querySelector('.st-title').value.trim() || (byCode[row.querySelector('.st-code').value] || {}).name,
        weight: Number(row.querySelector('.st-w').value || 0),
      }));
      const body = {
        code: $('#tc', host).value.trim().toUpperCase(), name: $('#tn', host).value.trim(),
        course: $('#tcourse', host).value.trim(), chapter: $('#tchap', host).value.trim(),
        role: $('#trole', host).value, objective: $('#tobj', host).value.trim(), steps, published: true,
      };
      try {
        const r = isEdit
          ? await api('/tasks/' + existing.id + '/update', { method: 'POST', body })
          : await api('/tasks', { method: 'POST', body });
        close();
        toast(isEdit ? '任务已保存' : ('任务已发布' + (r.code ? '：' + r.code : '')), 'ok');
        S.teacherTab = 'library';
        if (S.route !== 'teacher') go('teacher'); else render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

/* ---------------------------------------------------------------- 全局跟做助手（v1.6） */
function scheduleHelperRefresh(delay = 400) {
  if (!isStudentBiz()) return;
  if (S._helperTimer) clearTimeout(S._helperTimer);
  S._helperTimer = setTimeout(() => { refreshHelper(); }, delay);
}

async function refreshHelper() {
  const host = document.getElementById('taskHelper') || (() => {
    const d = document.createElement('div'); d.id = 'taskHelper'; document.body.appendChild(d); return d;
  })();
  if (!S.me || !isStudentBiz()) { host.innerHTML = ''; S.helperData = null; return; }
  if (S._helperFetching) return;
  S._helperFetching = true;
  try {
    const r = await api('/my/active-task');
    const item = r.item;
    if (item && S._helperPrev && S._helperPrev.assignment_id === item.assignment_id) {
      if (item.done_count > S._helperPrev.done_count) {
        const lastDone = item.steps.filter((s) => s.done).slice(-1)[0];
        toast('✓ 步骤已完成：' + (lastDone ? lastDone.title : '') + (item.done_count < item.step_count ? '（跟做助手已为你更新下一步）' : ''), 'ok');
        setTimeout(() => { const b = document.querySelector('#taskHelper .th-box'); if (b) { b.classList.remove('th-pulse'); void b.offsetWidth; b.classList.add('th-pulse'); } }, 60);
      }
      if (item.status === 'SUBMITTED' && S._helperPrev.status !== 'SUBMITTED' && item.done_count === item.step_count) {
        setTimeout(() => toast('🎉 全部步骤完成，系统已自动提交并等待老师复核评分。若发现操作有误，可在任务详情点「继续补做（撤回待提交状态）」撤回修改，或点「全部重做」。', 'ok'), 500);
      }
    }
    S._helperPrev = item ? { assignment_id: item.assignment_id, done_count: item.done_count, status: item.status } : null;
    S.helperData = item;
    paintHelper();
  } catch (e) {
    // 静默处理，跟做助手不应打断主业务
  } finally { S._helperFetching = false; }
}

function paintHelper() {
  const host = document.getElementById('taskHelper');
  if (!host) return;
  const item = S.helperData;
  if (!item || !isStudentBiz()) { host.innerHTML = ''; return; }
  // 任务中心页默认收成右下角胶囊，避免遮挡右侧详情；点击可展开
  const wantCompact = (S.route === 'tasks' && !S.helperExpandedOnTasks) || (S.route !== 'tasks' && S.helperCollapsed);
  if (wantCompact) {
    host.innerHTML = `<div style="text-align:right"><span class="th-pill" id="thPill">📋 跟做：${esc(item.task_code)} ${item.done_count}/${item.step_count}${item.status === 'SUBMITTED' ? ' · 待复核' : ' ▸'}</span></div>`;
    $('#thPill').onclick = () => { S.helperCollapsed = false; S.helperExpandedOnTasks = true; paintHelper(); };
    return;
  }
  const pct = item.step_count ? Math.round(item.done_count * 100 / item.step_count) : 0;
  const ns = item.next_step;
  host.innerHTML = `<div class="th-box">
    <div class="th-head"><span style="cursor:pointer;flex:1" id="thTitleClick">📋 当前跟做：${esc(item.task_code)} · ${item.done_count}/${item.step_count} 步</span>
      <span id="thMin" style="cursor:pointer;padding:0 4px;font-size:16px" title="收起助手">—</span></div>
    <div class="bd" style="padding:11px 12px">
      <div class="flex small" style="align-items:center;justify-content:space-between">
        <b style="font-size:13px">${esc(item.task_name)}</b>${taskTag(item.status, item.status === 'IN_PROGRESS' ? '进行中' : null)}</div>
      <div class="pbar mt8"><i style="width:${pct}%"></i></div>
      ${item.status === 'IN_PROGRESS' && ns ? `
        <div class="small mt8" style="line-height:1.55"><b>下一步：${esc(ns.title)}</b>（${ns.weight} 分）</div>
        <div class="small muted mt8" style="line-height:1.5">${esc((ns.hint || '').slice(0, 78))}${(ns.hint || '').length > 78 ? '…' : ''}</div>
        <button class="btn primary sm mt8" id="thGo" style="width:100%">按委托书去办理这一步 →</button>` : ''}
      ${item.status === 'SUBMITTED' ? `
        <div class="alert ok small mt8" style="margin-bottom:8px">✓ 当前进度已提交，等待老师复核。你也可以点下方查看报告。</div>
        <div class="flex" style="gap:6px"><button class="btn sm primary" id="thRep" style="flex:1">实训报告</button><button class="btn sm" id="thHome" style="flex:1">任务中心</button></div>` : ''}
      ${item.status === 'IN_PROGRESS' && !ns ? '<div class="small muted mt8">准备进入下一步…</div>' : ''}
    </div></div>`;
  $('#thMin').onclick = () => { S.helperCollapsed = true; S.helperExpandedOnTasks = false; paintHelper(); };
  $('#thTitleClick').onclick = () => { S.openTaskId = item.task_id; S._openedExplicitTask = true; go('tasks'); };
  if ($('#thGo')) $('#thGo').onclick = () => {
    const s = item.next_step;
    if (s) goGuidedForStep(item.task_id, item.task_code, item.task_name, s);
  };
  if ($('#thRep')) $('#thRep').onclick = () => reportModal(item.assignment_id);
  if ($('#thHome')) $('#thHome').onclick = () => { S.openTaskId = item.task_id; S._openedExplicitTask = true; go('tasks'); };
}

// 导出 CSV 等 <a href="/api/..."> 直连下载也会触发服务端 mark_step，点击后延时刷新助手与进度
document.addEventListener('click', (e) => {
  const a = e.target && e.target.closest ? e.target.closest('a[href^="/api/"]') : null;
  if (a && isStudentBiz()) setTimeout(() => { refreshHelper(); if (S.route === 'tasks' && S.refreshTasksWorkspace) S.refreshTasksWorkspace(); }, 1300);
});

/* ---------------------------------------------------------------- 上市银行 */
PAGES.market = async (view) => {
  const st = S._mk || { year: 2025, metric: 'roa', category: '', order: 'desc', bank: '' };
  const [metrics, years, banks] = await Promise.all([api('/market/metrics'), api('/market/years'), api('/market/banks')]);
  const yearOpts = years.items.map((y) => `<option ${st.year == y ? 'selected' : ''}>${y}</option>`).join('');
  const metricOpts = metrics.items.map((m) => `<option value="${m.code}" ${st.metric === m.code ? 'selected' : ''}>${m.cn_name}（${m.unit}）</option>`).join('');
  const bankOpts = banks.items.map((b) => `<option value="${b.code}" ${st.bank === b.code ? 'selected' : ''}>${b.name}</option>`).join('');
  view.innerHTML = `
    <div class="page-head"><div><h1>上市商业银行数据分析</h1>
      <div class="sub">42 家 A 股上市银行 2007—2025 年面板数据 · 数据来源：中国证监会、上市公司年报（用户提供）</div></div>
      <span class="spacer"></span><a class="btn" id="exp" href="/api/market/export.csv?metric=${st.metric}&year=${st.year}">导出当前排名 CSV</a></div>
    <div class="card"><div class="bd"><div class="inline">
      <div class="field"><label>年份</label><select id="my">${yearOpts}</select></div>
      <div class="field"><label>指标</label><select id="mm" style="min-width:200px">${metricOpts}</select></div>
      <div class="field"><label>银行类别</label><select id="mc">
        <option value="">全部</option><option ${st.category === '国有大型商业银行' ? 'selected' : ''}>国有大型商业银行</option>
        <option ${st.category === '全国性股份制银行' ? 'selected' : ''}>全国性股份制银行</option>
        <option ${st.category === '城市商业银行' ? 'selected' : ''}>城市商业银行</option>
        <option ${st.category === '农村商业银行' ? 'selected' : ''}>农村商业银行</option></select></div>
      <div class="field"><label>排序</label><select id="mo"><option value="desc" ${st.order === 'desc' ? 'selected' : ''}>从高到低</option><option value="asc" ${st.order === 'asc' ? 'selected' : ''}>从低到高</option></select></div>
      <button class="btn primary" id="mrun">生成分析</button>
    </div></div></div>
    <div id="mbody" class="mt14"><div class="loading">正在计算…</div></div>
    <div class="grid cols-2 mt14">
      <div class="card"><div class="hd"><h3>单家银行趋势</h3><span class="spacer"></span>
        <select id="mbank" style="width:190px">${bankOpts}</select></div><div class="bd"><div id="trend" class="chart"></div></div></div>
      <div class="card"><div class="hd"><h3>盈利能力与风险（${st.year}）</h3></div><div class="bd"><div id="scatter" class="chart"></div>
        <div class="legend mt8"><span><i style="background:#1d4ed8"></i>国有大型</span><span><i style="background:#0ea5e9"></i>股份制</span>
          <span><i style="background:#f59e0b"></i>城商行</span><span><i style="background:#16a34a"></i>农商行</span></div></div></div>
    </div>
    <div class="card mt14"><div class="hd"><h3>数据导入与缺失值</h3><span class="spacer"></span>
      ${canPerm('market.import') ? '<input id="impPath" placeholder="本机 xlsx 绝对路径" style="width:320px;margin-right:8px"><button class="btn primary" id="impBtn">导入面板数据</button>' : ''}</div>
      <div class="bd tight" id="batches"><div class="loading">加载中…</div></div></div>`;

  const run = async () => {
    st.year = Number($('#my').value); st.metric = $('#mm').value; st.category = $('#mc').value; st.order = $('#mo').value;
    S._mk = st;
    const [rank, cmp, stats, b] = await Promise.all([
      api(`/market/rank?metric=${st.metric}&year=${st.year}&category=${encodeURIComponent(st.category)}&order=${st.order}`),
      api(`/market/compare?metric=${st.metric}&year=${st.year}`),
      api(`/market/stats?metric=${st.metric}&year=${st.year}`),
      api(`/market/banks`),
    ]);
    const item = rank.metric;
    const rows = rank.items;
    const top = rows.slice(0, 15);
    $('#mbody').innerHTML = `
      <div class="grid cols-4">
        <div class="card stat accent"><div class="label">${esc(item.cn_name)} 样本</div><div class="value">${rank.sample}<small>家</small></div></div>
        <div class="card stat"><div class="label">均值</div><div class="value">${num(stats.mean, 3)}<small>${esc(item.unit)}</small></div></div>
        <div class="card stat"><div class="label">中位数</div><div class="value">${num(stats.median, 3)}<small>${esc(item.unit)}</small></div></div>
        <div class="card stat"><div class="label">缺失（NA）</div><div class="value">${rank.missing}<small>条</small></div></div>
      </div>
      <div class="grid cols-2 mt14">
        <div class="card"><div class="hd"><h3>${st.year} 年 ${esc(item.cn_name)} 排名（前 15）</h3></div><div class="bd"><div id="bar" class="chart"></div></div></div>
        <div class="card"><div class="hd"><h3>分类均值</h3></div><div class="bd"><div id="cmp" class="chart"></div>
          <div class="small muted mt8">说明：均值仅基于该类别有数据的银行计算；缺失值不计入分母。</div></div></div>
      </div>
      <div class="card mt14"><div class="hd"><h3>完整排名（${rank.sample}/${rank.banks_total} 家有数据）</h3></div>
        <div class="bd tight">${table([
      { title: '名次', cls: 'num', key: 'rank' }, { title: '代码', key: 'code' }, { title: '证券简称', key: 'name' },
      { title: '类别', key: 'category' }, { title: '省份', key: 'province' },
      { title: item.cn_name + '(' + item.unit + ')', cls: 'num', render: (r) => num(r.value, 3) },
    ], rows)}

      </div></div>`;
    barChart($('#bar'), top.map((r) => ({ label: r.name, value: r.value })), item.unit);
    barChart($('#cmp'), cmp.items.map((c) => ({ label: c.category.replace('商业银行', '银行').replace('全国性股份制银行', '股份制'), value: c.avg })), item.unit, '#0ea5e9');
    S._cmp = cmp;
    loadTrend();
    loadScatter();
  };

  const loadTrend = async () => {
    const bank = $('#mbank').value;
    const t = await api(`/market/trend?bank=${bank}&metric=${st.metric}`);
    lineChart($('#trend'), t.series, t.metric.unit || '', t.bank.name + ' · ' + t.metric.cn_name);
  };
  const loadScatter = async () => {
    const sc = await api(`/market/scatter?year=${st.year}&x=roa&y=npl_ratio`);
    scatterChart($('#scatter'), sc.points, sc.x.cn_name, sc.y.cn_name);
  };

  $('#mrun').onclick = run;
  $('#mbank').onchange = loadTrend;
  $('#mm').onchange = run; $('#my').onchange = run; $('#mc').onchange = run; $('#mo').onchange = run;
  if ($('#impBtn')) {
    $('#impBtn').onclick = async () => {
      const path = $('#impPath').value.trim();
      if (!path) return toast('请填写 xlsx 文件绝对路径', 'warn');
      try {
        const r = await api('/market/import', { method: 'POST', body: { path } });
        toast(`导入完成：${r.rows_total} 行，${r.banks} 家银行，缺失 ${r.missing_cells} 个单元格`);
        loadBatches();
      } catch (e) { toast(e.message, 'err'); }
    };
  }
  async function loadBatches() {
    const b = await api('/market/batches');
    const cov = await api('/market/coverage');
    $('#batches').innerHTML = `
      ${table([
      { title: '批次', cls: 'num', key: 'id' }, { title: '文件名', key: 'file_name' }, { title: '工作表', key: 'sheet' },
      { title: '数据行', cls: 'num', key: 'rows_total' }, { title: '导入成功', cls: 'num', key: 'rows_ok' },
      { title: '拒绝', cls: 'num', key: 'rows_rejected' }, { title: '缺失单元格', cls: 'num', key: 'missing_cells' },
      { title: '版本', key: 'version' }, { title: '导入时间', key: 'imported_at' },
    ], b.items, { empty: '尚未导入数据' })}
      <div class="bd"><div class="flex"><b>覆盖情况</b><span class="small muted">缺失值一律保留为 NA，未按 0 处理</span></div>
      <div class="mt8">${table([
      { title: '银行类别', key: 'category' }, { title: '银行数', cls: 'num', key: 'banks' },
      { title: '指标条数', cls: 'num', key: 'rows_' }, { title: '缺失条数', cls: 'num', key: 'missing' },
      { title: '年份范围', render: (r) => `${r.miny}—${r.maxy}` },
    ], cov.items)}</div></div>`;
  }
  run();
  loadBatches();
};

/* ---------------------------------------------------------------- 简易 SVG 图表 */
function barChart(el, data, unit, color = '#1d4ed8') {
  if (!el) return;
  if (!data || !data.length) { el.innerHTML = '<div class="empty">无数据</div>'; return; }
  const W = 520, H = 260, padL = 84, padR = 46, padT = 10, padB = 22;
  const max = Math.max(...data.map((d) => Math.abs(d.value))) || 1;
  const bh = Math.min(18, (H - padT - padB) / data.length - 4);
  const gap = (H - padT - padB) / data.length;
  let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="100%">`;
  data.forEach((d, i) => {
    const y = padT + i * gap;
    const w = (Math.abs(d.value) / max) * (W - padL - padR);
    svg += `<text x="${padL - 8}" y="${y + bh / 2 + 4}" text-anchor="end">${esc(d.label)}</text>`;
    svg += `<rect x="${padL}" y="${y}" width="${Math.max(2, w)}" height="${bh}" rx="3" fill="${color}" opacity="${0.55 + 0.45 * (1 - i / data.length)}"></rect>`;
    svg += `<text x="${padL + w + 6}" y="${y + bh / 2 + 4}">${num(d.value, 2)}</text>`;
  });
  svg += `<text x="${W - padR + 4}" y="${H - 4}" text-anchor="end" fill="#94a3b8">${esc(unit || '')}</text></svg>`;
  el.innerHTML = svg;
}

function lineChart(el, series, unit, title) {
  if (!el) return;
  const pts = (series || []).filter((s) => s.value != null);
  if (pts.length < 2) { el.innerHTML = '<div class="empty">数据不足（至少 2 个年份有值），缺失年份按 NA 跳过</div>'; return; }
  const W = 520, H = 260, padL = 48, padR = 16, padT = 18, padB = 28;
  const xs = pts.map((p) => p.year), ys = pts.map((p) => p.value);
  const xmin = Math.min(...xs), xmax = Math.max(...xs);
  const ymin = Math.min(...ys), ymax = Math.max(...ys);
  const spanY = (ymax - ymin) || 1;
  const X = (x) => padL + ((x - xmin) / ((xmax - xmin) || 1)) * (W - padL - padR);
  const Y = (y) => H - padB - ((y - ymin) / spanY) * (H - padT - padB);
  let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="100%">`;
  for (let i = 0; i <= 3; i++) {
    const y = padT + i * (H - padT - padB) / 3;
    svg += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#eef2f7"></line>`;
    svg += `<text x="${padL - 6}" y="${y + 4}" text-anchor="end">${num(ymax - i * spanY / 3, 2)}</text>`;
  }
  const path = pts.map((p, i) => `${i ? 'L' : 'M'}${X(p.year).toFixed(1)},${Y(p.value).toFixed(1)}`).join(' ');
  svg += `<path d="${path}" fill="none" stroke="#1d4ed8" stroke-width="2"></path>`;
  pts.forEach((p) => { svg += `<circle cx="${X(p.year)}" cy="${Y(p.value)}" r="3" fill="#1d4ed8"></circle>`; });
  [xs[0], xs[xs.length - 1]].forEach((x) => { svg += `<text x="${X(x)}" y="${H - 8}" text-anchor="middle">${x}</text>`; });
  svg += `<text x="${W - padR}" y="${padT - 4}" text-anchor="end" fill="#94a3b8">${esc(unit)}</text></svg>`;
  el.innerHTML = svg;
}

function scatterChart(el, points, xLabel, yLabel) {
  if (!el) return;
  if (!points || !points.length) { el.innerHTML = '<div class="empty">无数据</div>'; return; }
  const W = 520, H = 260, padL = 52, padR = 20, padT = 16, padB = 34;
  const xs = points.map((p) => p.x), ys = points.map((p) => p.y);
  const xmin = Math.min(...xs), xmax = Math.max(...xs), ymin = Math.min(...ys), ymax = Math.max(...ys);
  const X = (x) => padL + ((x - xmin) / ((xmax - xmin) || 1)) * (W - padL - padR);
  const Y = (y) => H - padB - ((y - ymin) / ((ymax - ymin) || 1)) * (H - padT - padB);
  const color = { '国有大型商业银行': '#1d4ed8', '全国性股份制银行': '#0ea5e9', '城市商业银行': '#f59e0b', '农村商业银行': '#16a34a' };
  let svg = `<svg viewBox="0 0 ${W} ${H}" width="100%" height="100%">`;
  for (let i = 0; i <= 3; i++) {
    const y = padT + i * (H - padT - padB) / 3;
    svg += `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#eef2f7"></line>`;
    svg += `<text x="${padL - 6}" y="${y + 4}" text-anchor="end">${num(ymax - i * (ymax - ymin) / 3, 2)}</text>`;
  }
  points.forEach((p) => {
    svg += `<circle cx="${X(p.x)}" cy="${Y(p.y)}" r="4.5" fill="${color[p.category] || '#64748b'}" opacity=".85">
      <title>${esc(p.name)}：${esc(xLabel)} ${num(p.x, 3)}，${esc(yLabel)} ${num(p.y, 3)}</title></circle>`;
  });
  svg += `<text x="${W - padR}" y="${H - 6}" text-anchor="end" fill="#94a3b8">${esc(xLabel)} →</text>`;
  svg += `<text x="${padL}" y="${padT - 2}" fill="#94a3b8">↑ ${esc(yLabel)}</text></svg>`;
  el.innerHTML = svg;
}

/* ---------------------------------------------------------------- 系统管理 */
PAGES.admin = async (view) => {
  const tab = S._adm || 'org';
  const [insts, users, params] = await Promise.all([api('/org/institutions'), api('/admin/users'), api('/admin/params')]);
  view.innerHTML = `
    <div class="page-head"><div><h1>系统管理中心</h1><div class="sub">总行—分行—支行三级组织、用户与岗位、业务参数版本管理</div></div></div>
    <div class="tabs"><button data-t="org" class="${tab === 'org' ? 'active' : ''}">机构</button>
      <button data-t="user" class="${tab === 'user' ? 'active' : ''}">用户与岗位</button>
      <button data-t="param" class="${tab === 'param' ? 'active' : ''}">业务参数</button></div>
    <div class="card"><div class="bd tight">
      ${tab === 'org' ? table([
      { title: '机构编码', key: 'code' }, { title: '机构名称', key: 'name' }, { title: '类型', key: 'type' },
      { title: '上级', render: (r) => esc((insts.items.find((x) => x.id === r.parent_id) || {}).name || '—') },
      { title: '地区', key: 'region' }, { title: '状态', render: (r) => tag(r.status === 'OPEN' ? 'OPEN' : 'CLOSED', r.status === 'OPEN' ? '营业' : '停业') },
    ], insts.items) : tab === 'user' ? table([
      { title: '账号', key: 'username' }, { title: '姓名', key: 'real_name' }, { title: '岗位', key: 'role' },
      { title: '柜员号', key: 'teller_no' }, { title: '机构', key: 'branch_name' },
      { title: '状态', render: (r) => tag(r.status) },
      { title: '操作', cls: 'right', render: (r) => `<button class="btn sm" data-user="${r.id}" data-st="${r.status === 'ENABLED' ? 'DISABLED' : 'ENABLED'}">${r.status === 'ENABLED' ? '停用' : '启用'}</button>` },
    ], users.items) : table([
      { title: '参数键', key: 'key' }, { title: '参数值', render: (r) => `<input value="${esc(r.value)}" data-pk="${esc(r.key)}" style="width:120px">` },
      { title: '说明', key: 'description' }, { title: '版本', cls: 'num', key: 'version' }, { title: '更新时间', key: 'updated_at' },
    ], params.items)}
    </div></div>
    <div class="alert info small mt14">参数修改立即生效并记录审计日志；利率、手续费均为教学参数，不代表银行实际挂牌水平。</div>`;
  view.querySelectorAll('[data-t]').forEach((b) => { b.onclick = () => { S._adm = b.dataset.t; render(); }; });
  view.querySelectorAll('[data-user]').forEach((b) => {
    b.onclick = async () => {
      const act = /DIS|STOP|INACTIVE|LOCK/i.test(b.dataset.st || '') ? '停用' : '启用';
      if (!await confirmDanger({ title: `确认${act}该账号`, okText: `确认${act}`, text: `${act}后该账号${act === '停用' ? '将无法登录系统，已有教学记录仍保留' : '可恢复正常登录'}。` })) return;
      try { await api(`/admin/users/${b.dataset.user}/status`, { method: 'POST', body: { status: b.dataset.st } }); toast('已更新'); render(); } catch (e) { toast(e.message, 'err'); }
    };
  });
  view.querySelectorAll('[data-pk]').forEach((inp) => {
    inp.onchange = async () => {
      try { await api('/admin/params', { method: 'POST', body: { key: inp.dataset.pk, value: inp.value } }); toast('参数已更新'); }
      catch (e) { toast(e.message, 'err'); }
    };
  });
};

PAGES.audit = async (view) => {
  const d = await api('/audit');
  view.innerHTML = `<div class="page-head"><div><h1>审计日志</h1><div class="sub">登录、业务、冲正、参数与权限变更全量留痕</div></div></div>
    <div class="card"><div class="bd tight">${table([
    { title: '时间', key: 'created_at' }, { title: '账号', key: 'username' }, { title: '角色', key: 'role' },
    { title: '动作', key: 'action' }, { title: '对象', key: 'target' }, { title: '详情', key: 'detail' },
    { title: 'IP', key: 'ip' },
  ], d.items)}</div></div>`;
};

/* ---------------------------------------------------------------- 帮助 */
PAGES.help = async (view) => {
  const d = await api('/help');
  view.innerHTML = `<div class="page-head"><div><h1>帮助与知识库</h1><div class="sub">业务流程、会计处理、评分规则与教学边界说明</div></div></div>
    ${d.sections.map((s) => `<div class="card mt14"><div class="hd"><h3>${esc(s.title)}</h3></div>
      <div class="bd" style="line-height:1.9">${esc(s.body)}</div></div>`).join('')}
    <div class="card mt14"><div class="hd"><h3>术语、状态与教学口径速查（v2.2）</h3></div><div class="bd glossary">
      <h4>一、表外科目与重要空白凭证</h4>
      <ul>
        <li><code>9011 重要空白凭证</code>：表外科目，只登记支票、存单、银行卡等凭证的份数（收入 / 付出 / 结存），不进入表内借贷总账；凭证出售、作废、缴回都会登记。</li>
        <li><code>9013</code>：银行承兑汇票等表外业务的登记科目。</li>
        <li>“表外”指不在资产负债表内核算，不等于“不重要”：凭证实物与或有负债仍需账实相符、双人管理。</li>
      </ul>
      <h4>二、营业准备、日终与 COB</h4>
      <ul>
        <li><b>签到 / 领箱</b>：柜员上班先签到，再领用现金箱与重要空白凭证（对应 E01）。</li>
        <li><b>轧账</b>：核对本人现金、凭证、交易笔数与系统记录是否一致（对应 E07）。</li>
        <li><b>日终结账</b>：冻结当日柜面交易；学生可做“本人班后结账”，教师可做“全网点结账”并开启下一营业日。</li>
        <li><b>COB（日终批量）</b>：系统批量完成逾期更新、五级分类、结息、拨备计提等处理。</li>
        <li><b>冲正</b>：对已记账的错误交易做反向分录更正，必须填写原因并写入审计日志，不能直接删除记录。</li>
      </ul>
      <h4>三、信贷与风险</h4>
      <ul>
        <li><b>四眼原则</b>：贷款申请、审批、放款由不同岗位 / 人员完成（客户经理 → 主管 / 风险 → 综合柜员），不能一人全流程包办（E09 / E10 / E20）。</li>
        <li><b>五级分类</b>：正常、关注、次级、可疑、损失；后三类合称为不良贷款。</li>
        <li><b>拨备</b>：按贷款风险分类与比例预估可能损失而计提的风险准备金，计入当期损益。</li>
        <li><b>逾期分层</b>：按逾期天数分档统计（未逾期、1–90、91–180、181–360、360 天以上）。</li>
        <li><b>KYC</b>：了解你的客户；开户与大额业务须完成身份识别与尽职调查（E02 / E22）。</li>
      </ul>
      <h4>四、支付结算、票据与授权</h4>
      <ul>
        <li><b>票据交换 / 清算</b>：多家银行间代收代付票据集中交换，应收应付差额通过“1011 清算资金往来”等科目清算。</li>
        <li><b>退票</b>：因付款人账户余额不足、印鉴不符等原因，交换票据被退回。</li>
        <li><b>支票出售闭环</b>：出售时计收工本费并登记表外付出；取消出售需双人授权、退费并退回库存（E15）。</li>
        <li><b>授权</b>：5 万元以上大额现金、凭证作废、取消出售等业务需会计主管双人授权。</li>
      </ul>
      <h4>五、角色与教学口径</h4>
      <ul>
        <li>学生岗位：普通 / 综合柜员、会计、会计主管、客户经理、风险经理、支行行长；教师负责布置任务、组卷、评分、开课包与教学监控。</li>
        <li>教师在“业务监控”类页面为只读监控视角，批处理按钮仅用于课堂教学演示；学生办理类操作请使用学生 / 主管岗位账号。</li>
        <li>本平台全部客户、账号、卡号、金额与机构均为虚构教学数据，不接入真实银行系统。</li>
      </ul>
    </div></div>`;
};

/* ---------------------------------------------------------------- 贷款业务（v1.1） */
PAGES.loans = async (view) => {
  const [pf, list] = await Promise.all([api('/loans/portfolio'), api('/loans?size=50')]);
  const canApply = canPerm('loan.apply') && !isTeacher(); // v2.2 教师为只读监控视角，不办理学生贷款申请
  const canProv = canPerm('loan.provision');
  const canCob = canPerm('loan.classify') || canPerm('loan.provision');
  view.innerHTML = `
    <div class="page-head"><div><h1>贷款业务</h1>
      <div class="sub">申请 → 审批（四眼原则）→ 放款 → 还款计划 → 还款 → 逾期五级分类 → 拨备计提</div></div>
      <div class="flex">
        ${canApply ? '<button class="btn primary" id="btnApply">＋ 新建贷款申请</button>' : ''}
        ${canCob ? `<button class="btn" id="btnCob">${isTeacher() ? '教学 · ' : ''}逾期批处理</button>` : ''}
        ${canProv ? `<button class="btn" id="btnProv">${isTeacher() ? '教学 · ' : ''}计提拨备</button>` : ''}
        <a class="btn" href="/api/loans/export.csv" target="_blank">导出贷款台账</a>
      </div></div>
    ${(!canApply && String(S.me.scope || 'STUDENT').toUpperCase() === 'STUDENT') ? `
    <div class="alert info mt14" style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
      <div style="flex:1;min-width:300px">💡 <b>贷款业务办理指引：</b>你当前岗位没有“新建贷款申请”权限。完整流程为：实训任务 <b>E09 贷款申请与四眼审批</b>（由客户经理 loan01 发起调查、主管/风险岗位审批）→ <b>E10 贷款放款与还款</b>（由综合柜员办理放款与还款）。可先到任务中心按 E09/E10 步骤办理，或在学习中心复习信贷章节。</div>
      <button class="btn sm primary" onclick="go('tasks')">去实训任务</button>
      <button class="btn sm" onclick="go('learn')">去学习中心</button>
    </div>` : ''}
    <div class="grid cols-4 mt14">
      <div class="card stat"><div class="label">在贷笔数</div><div class="value">${pf.active_count}<small>笔</small></div></div>
      <div class="card stat"><div class="label">贷款余额</div><div class="value">${money(pf.outstanding)}<small>元</small></div></div>
      <div class="card stat"><div class="label">逾期笔数</div><div class="value">${pf.overdue_count}<small>笔</small></div></div>
      <div class="card stat accent"><div class="label">累计放款</div><div class="value">${money(pf.total_principal)}<small>元</small></div></div>
    </div>
    <div class="grid cols-2 mt14">
      <div class="card"><div class="hd"><h3>五级分类分布</h3></div><div class="bd tight">${table([
        { title: '分类', render: (r) => `${esc(r.label)}` },
        { title: '笔数', cls: 'num', key: 'count' },
        { title: '余额(元)', cls: 'num', render: (r) => money(r.balance) },
        { title: '已提拨备(元)', cls: 'num', render: (r) => money(r.provision) },
      ], pf.items, { empty: '暂无在贷贷款' })}</div></div>
      <div class="card"><div class="hd"><h3>贷款台账</h3><span class="spacer"></span>
        <input id="loanQ" placeholder="搜索贷款号 / 客户 / 用途" style="width:220px"></div>
        <div class="bd tight" id="loanList">${loanTable(list.items)}</div></div>
    </div>
    <div id="loanDetail" class="mt14"></div>`;
  const bindRows = () => {
    view.querySelectorAll('[data-loan]').forEach((tr) => { tr.onclick = () => openLoan(tr.dataset.loan); });
  };
  bindRows();
  const btnA = $('#btnApply');
  if (btnA) btnA.onclick = () => loanApplyModal();
  const btnC = $('#btnCob');
  if (btnC) btnC.onclick = async () => {
    try {
      if (!await confirmDanger({ title: '逾期批量分类（COB）', okText: '执行批处理', icon: '🌙', text: '将重新计算逾期天数，并对全部贷款进行五级分类批量调整，结果写入台账并影响全班演示数据。', tip: isTeacher() ? '教师视角：此按钮仅用于课堂教学演示批处理。' : '该操作通常由风险 / 综合岗位在日终前后执行。' })) return;
      const r = await api('/loans/cob', { method: 'POST', body: {} });
      toast(`逾期批处理完成：更新 ${r.changed.length} 笔`);
      render();
    } catch (e) { toast(e.message, 'err'); }
  };
  const btnP = $('#btnProv');
  if (btnP) btnP.onclick = async () => {
    try {
      if (!await confirmDanger({ title: '计提贷款损失拨备', okText: '确认计提', icon: '📒', text: '将按五级分类对应的计提比例批量计算拨备差额，并生成相关会计分录。', tip: isTeacher() ? '教师视角：此按钮仅用于课堂教学演示。' : '建议在五级分类完成后执行，结果会影响利润与资产负债表。' })) return;
      const r = await api('/loans/provision', { method: 'POST', body: {} });
      toast(`拨备计提完成，差额 ${money(r.total_delta)} 元`);
      render();
    } catch (e) { toast(e.message, 'err'); }
  };
  let timer = null;
  $('#loanQ').oninput = (e) => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const d = await api('/loans?size=50&q=' + encodeURIComponent(e.target.value));
      $('#loanList').innerHTML = loanTable(d.items);
      bindRows();
    }, 300);
  };
};

function loanTable(items) {
  return table([
    { title: '贷款编号', key: 'loan_no' },
    { title: '客户', key: 'customer_name' },
    { title: '产品', key: 'product_name' },
    { title: '金额(元)', cls: 'num', render: (r) => money(r.principal) },
    { title: '余额(元)', cls: 'num', render: (r) => money(r.balance) },
    { title: '状态', render: (r) => tag(r.status, r.status_label) },
    { title: '分类', render: (r) => esc(r.classification_label || '') },
    { title: '逾期(天)', cls: 'num', render: (r) => (r.overdue_days || 0) },
  ], items, { empty: '暂无贷款记录', onRow: true }).replace(/<tr class="clickable" data-row="(\d+)">/g,
    (m, i) => `<tr class="clickable" data-loan="${items[i].id}">`);
}

async function openLoan(lid) {
  const d = await api('/loans/' + lid);
  const next = d.schedules.find((s) => s.status !== 'PAID');
  const acts = [];
  if (d.status === 'APPLIED' && canPerm('loan.approve')) {
    acts.push('<button class="btn primary" id="okApprove">审批通过</button>');
    acts.push('<button class="btn danger" id="okReject">拒绝</button>');
  }
  if (d.status === 'APPROVED' && canPerm('loan.issue')) acts.push('<button class="btn primary" id="okIssue">确认放款</button>');
  if ((d.status === 'ACTIVE' || d.status === 'OVERDUE') && canPerm('loan.repay') && next) {
    acts.push(`<button class="btn primary" id="okRepay">归还第 ${next.period} 期（本息 ${money(next.principal + next.interest)} 元）</button>`);
  }
  openModal(`贷款 ${d.loan_no}`, `
    <div class="grid cols-3">
      <div class="card stat"><div class="label">贷款金额</div><div class="value">${money(d.principal)}<small>元</small></div></div>
      <div class="card stat"><div class="label">贷款余额</div><div class="value">${money(d.balance)}<small>元</small></div></div>
      <div class="card stat"><div class="label">状态 / 分类</div><div class="value" style="font-size:16px">${esc(d.status_label)} / ${esc(d.classification_label)}</div></div>
    </div>
    <dl class="kv mt14">
      <dt>客户</dt><dd>${esc(d.customer_name || '')}（${esc(d.customer_code || '')}）</dd>
      <dt>产品</dt><dd>${esc(d.product_name || '')} ｜ 年利率 ${(d.rate * 100).toFixed(2)}% ｜ ${d.term_months} 期 ｜ ${esc(METHOD_LABEL[d.method] || d.method)}</dd>
      <dt>放款账户</dt><dd>${esc(d.account_no || '')}</dd>
      <dt>经办 / 审批</dt><dd>${esc(d.officer_name || '')} / ${esc(d.approver_name || '—')}（四眼原则：不得同一人）</dd>
      <dt>已还本息</dt><dd>${money(d.paid_principal)} / ${money(d.paid_interest)} 元，罚息 ${money(d.penalty)} 元</dd>
      <dt>逾期</dt><dd>${d.overdue_days || 0} 天 ｜ 已提拨备 ${money(d.provision)} 元</dd>
    </dl>
    <h4 class="mt14">还款计划</h4>
    ${table([
    { title: '期次', key: 'period' }, { title: '到期日', key: 'due_date' },
    { title: '应还本金', cls: 'num', render: (r) => money(r.principal) },
    { title: '应还利息', cls: 'num', render: (r) => money(r.interest) },
    { title: '已还', cls: 'num', render: (r) => money(r.paid) },
    { title: '状态', render: (r) => tag(r.status, r.status === 'PAID' ? '已还' : '未还') },
  ], d.schedules, { empty: '尚未放款，无还款计划' })}
  `, `${acts.join('')}<button class="btn" data-close>关闭</button>`, (host, close) => {
    const call = async (path, body) => {
      try { await api(path, { method: 'POST', body: body || {} }); toast('操作成功'); close(); render(); }
      catch (e) { toast(e.message, 'err'); }
    };
    const b1 = host.querySelector('#okApprove'); if (b1) b1.onclick = () => call(`/loans/${lid}/approve`, { note: '同意' });
    const b2 = host.querySelector('#okReject'); if (b2) b2.onclick = () => call(`/loans/${lid}/reject`, { note: '不符合条件' });
    const b3 = host.querySelector('#okIssue'); if (b3) b3.onclick = () => call(`/loans/${lid}/disburse`);
    const b4 = host.querySelector('#okRepay'); if (b4) b4.onclick = () => call(`/loans/${lid}/repay`);
  });
}

async function loanApplyModal() {
  const [prods, custs] = await Promise.all([api('/loans/products'), api('/customers?size=200')]);
  openModal('新建贷款申请', `
    <div class="form-grid">
      <div class="field full"><label>客户 <span class="req">*</span></label>
        <select id="lcust">${custs.items.map((c) => `<option value="${c.id}">${esc(c.name)}（${esc(c.code)} · ${esc(c.type === 'PERSONAL' ? '个人' : '对公')}）</option>`).join('')}</select></div>
      <div class="field full"><label>放款/还款账户 <span class="req">*</span></label><select id="lacct"></select></div>
      <div class="field"><label>贷款产品 <span class="req">*</span></label>
        <select id="lprod">${prods.items.map((p) => `<option value="${p.code}">${esc(p.name)}（${esc(p.code)}）</option>`).join('')}</select></div>
      <div class="field"><label>申请金额（元） <span class="req">*</span></label><input id="lamt" type="number" step="0.01" value="1000"></div>
      <div class="field full"><label>贷款用途</label><input id="lpurpose" placeholder="如：装修 / 进货周转"></div>
    </div>
    <div class="alert info small mt14" id="lprodInfo"></div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="lSubmit">提交申请</button>',
  (host, close) => {
    const loadAccts = async () => {
      const cid = $('#lcust', host).value;
      const d = await api('/accounts?customer_id=' + cid + '&size=50');
      const opts = d.items.filter((a) => a.status === 'NORMAL');
      $('#lacct', host).innerHTML = opts.length
        ? opts.map((a) => `<option value="${a.id}">${esc(a.account_no)} ｜ 余额 ${money(a.balance)} 元</option>`).join('')
        : '<option value="">该客户暂无可用账户，请先开户</option>';
    };
    const showProd = () => {
      const p = prods.items.find((x) => x.code === $('#lprod', host).value);
      $('#lprodInfo', host).textContent = p ? `年利率 ${(p.rate * 100).toFixed(2)}%，期限 ${p.term_months} 期，金额区间 ${money(p.min_amount_fen / 100)} ~ ${money(p.max_amount_fen / 100)} 元，还款方式 ${METHOD_LABEL[p.method] || p.method}` : '';
      if (p) $('#lamt', host).value = (p.min_amount_fen / 100).toFixed(2);
    };
    $('#lcust', host).onchange = loadAccts;
    $('#lprod', host).onchange = showProd;
    loadAccts();
    showProd();
    $('#lSubmit', host).onclick = async () => {
      try {
        const r = await api('/loans/apply', {
          method: 'POST', body: {
            customer_id: Number($('#lcust', host).value),
            account_id: Number($('#lacct', host).value),
            product_code: $('#lprod', host).value,
            amount: $('#lamt', host).value,
            purpose: $('#lpurpose', host).value,
          }
        });
        toast('贷款申请已提交，等待审批');
        close();
        render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

/* ---------------------------------------------------------------- 合规与对账（v1.1） */
PAGES.compliance = async (view) => {
  let tab = canPerm('aml.view') || canPerm('aml.report') ? 'aml' : 'recon';
  const tabs = [];
  if (canPerm('aml.view') || canPerm('aml.report')) tabs.push(['aml', '反洗钱']);
  tabs.push(['recon', '对账中心']);
  if (canPerm('interest.accrue') || canPerm('interest.view')) tabs.push(['interest', '存款结息']);
  view.innerHTML = `
    <div class="page-head"><div><h1>合规与对账</h1>
      <div class="sub">反洗钱大额/可疑交易 · 现金账实核对 · 存款总分核对 · 活期与定期结息批处理</div></div></div>
    <div class="card"><div class="hd" style="gap:8px" id="cTabs"></div><div class="bd" id="cBody"></div></div>`;
  const paintTabs = () => {
    $('#cTabs').innerHTML = tabs.map(([k, l]) => `<button class="btn ${k === tab ? 'primary' : ''}" data-tab="${k}">${l}</button>`).join('');
    view.querySelectorAll('[data-tab]').forEach((b) => { b.onclick = () => { tab = b.dataset.tab; paintTabs(); paint(); }; });
  };
  const paint = async () => {
    const host = $('#cBody');
    host.innerHTML = '<div class="loading">加载中…</div>';
    try {
      if (tab === 'aml') await paintAml(host);
      else if (tab === 'recon') await paintRecon(host);
      else await paintInterest(host);
    } catch (e) { host.innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; }
  };
  paintTabs();
  await paint();
};

async function paintAml(host) {
  const d = await api('/aml?size=100');
  host.innerHTML = `
    <div class="flex mb8"><div class="small muted">单笔 ≥ 5 万元自动登记大额交易，≥ 20 万元登记可疑交易（阈值可在系统参数中调整）。</div>
      <span class="spacer" style="flex:1"></span><a class="btn" href="/api/aml/export.csv" target="_blank">导出报告 CSV</a></div>
    ${table([
    { title: '报告编号', key: 'report_no' },
    { title: '类型', render: (r) => tag(r.kind, r.kind_label) },
    { title: '客户', key: 'customer_name' },
    { title: '账号', key: 'account_no' },
    { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) },
    { title: '关联交易', key: 'txn_no' },
    { title: '状态', render: (r) => tag(r.status, { REPORTED: '已报告', REVIEWED: '已核查', ESCALATED: '已上报' }[r.status] || r.status) },
    { title: '操作', render: (r) => (r.status === 'REPORTED' && canPerm('aml.review'))
      ? `<button class="btn small" data-review="${r.id}">核查</button>` : '—' },
  ], d.items, { empty: '暂无大额/可疑交易报告' })}`;
  host.querySelectorAll('[data-review]').forEach((b) => {
    b.onclick = () => reviewAml(b.dataset.review);
  });
}

async function reviewAml(rid) {
  openModal('反洗钱报告核查', `
    <div class="form-grid">
      <div class="field full"><label>处理结论</label><select id="rvSt">
        <option value="REVIEWED">已核查，排除可疑</option><option value="ESCALATED">仍可疑，上报监管</option></select></div>
      <div class="field full"><label>核查意见</label><textarea id="rvNote" rows="3" placeholder="如：客户提供购销合同，资金来源为经营收入"></textarea></div>
    </div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="rvOk">提交</button>',
  (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    $('#rvOk', host).onclick = async () => {
      try {
        await api(`/aml/${rid}/review`, { method: 'POST', body: { status: $('#rvSt', host).value, reason: $('#rvNote', host).value } });
        toast('已保存核查结论'); close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function paintRecon(host) {
  host.innerHTML = `
    <div class="flex mb8">
      <button class="btn primary" id="rcCash">现金账实核对</button>
      <button class="btn" id="rcDep">存款总分核对</button>
      <span class="spacer" style="flex:1"></span>
      <span class="small muted">现金对账：本机构现金箱合计 vs 主管实点；总分核对：账户余额合计 vs 吸收存款科目余额</span>
    </div><div id="rcMsg" class="mb8"></div><div id="rcTable"></div>`;
  const reload = async () => {
    const d = await api('/recon?size=50');
    $('#rcTable').innerHTML = table([
      { title: '日期', key: 'business_date' },
      { title: '类型', render: (r) => esc(r.kind_label) },
      { title: '账面(元)', cls: 'num', render: (r) => money(r.book) },
      { title: '实点/科目(元)', cls: 'num', render: (r) => money(r.actual) },
      { title: '差额(元)', cls: 'num', render: (r) => money(r.diff) },
      { title: '结果', render: (r) => tag(r.status, r.status === 'MATCHED' ? '相符' : '有差异') },
      { title: '说明', key: 'detail' },
    ], d.items, { empty: '今日尚无对账记录' });
  };
  await reload();
  $('#rcCash').onclick = async () => {
    try {
      const r = await api('/recon/cash', { method: 'POST', body: {} });
      $('#rcMsg').innerHTML = `<div class="alert ${r.status === 'MATCHED' ? 'ok' : 'warn'}">现金账面 ${money(r.book)} 元 / 实点 ${money(r.actual)} 元 / 差额 ${money(r.diff)} 元</div>`;
      await reload();
    } catch (e) { toast(e.message, 'err'); }
  };
  $('#rcDep').onclick = async () => {
    try {
      const r = await api('/recon/deposit', { method: 'POST', body: {} });
      $('#rcMsg').innerHTML = `<div class="alert ${r.status === 'MATCHED' ? 'ok' : 'warn'}">存款账户合计 ${money(r.accounts_total)} 元 / 科目合计 ${money(r.gl_total)} 元 / 差额 ${money(r.diff)} 元</div>`;
      await reload();
    } catch (e) { toast(e.message, 'err'); }
  };
}

async function paintInterest(host) {
  host.innerHTML = `
    <div class="flex mb8">
      ${canPerm('interest.accrue') ? '<button class="btn primary" id="inDemand">活期结息</button>' : ''}
      ${canPerm('interest.accrue') ? '<button class="btn" id="inFixed">定期到期结息</button>' : ''}
      ${canPerm('dayend.close') ? '<button class="btn" id="inCob">日终批处理 COB</button>' : ''}
      <span class="spacer" style="flex:1"></span>
      <span class="small muted">活期按日计息（不足 1 分记录计提基数），定期到期一次性计息并转“已到期”</span>
    </div><div id="inMsg" class="mb8"></div><div id="inTable"></div>`;
  const reload = async () => {
    const d = await api('/interest/accruals?size=100');
    $('#inTable').innerHTML = table([
      { title: '日期', key: 'business_date' },
      { title: '账号', key: 'account_no' },
      { title: '客户', key: 'customer_name' },
      { title: '类型', render: (r) => (r.kind === 'DEMAND' ? '活期结息' : '定期到期') },
      { title: '利率', render: (r) => (r.rate * 100).toFixed(3) + '%' },
      { title: '天数', cls: 'num', key: 'days' },
      { title: '利息(元)', cls: 'num', render: (r) => money(r.amount, 4) },
    ], d.items, { empty: '暂无结息记录' });
  };
  await reload();
  const bD = $('#inDemand'); if (bD) bD.onclick = async () => {
    try {
      const r = await api('/interest/demand', { method: 'POST', body: {} });
      $('#inMsg').innerHTML = `<div class="alert ok">活期结息完成：${r.posted} 户，合计 ${money(r.total)} 元</div>`;
      await reload();
    } catch (e) { toast(e.message, 'err'); }
  };
  const bF = $('#inFixed'); if (bF) bF.onclick = async () => {
    try {
      const r = await api('/interest/fixed', { method: 'POST', body: {} });
      $('#inMsg').innerHTML = `<div class="alert ok">定期到期结算：${r.settled} 户</div>`;
      await reload();
    } catch (e) { toast(e.message, 'err'); }
  };
  const bC = $('#inCob'); if (bC) bC.onclick = async () => {
    try {
      if (!await confirmDanger({ title: '执行日终批量（COB）', okText: '执行 COB 批处理', icon: '🌙', text: '将批量执行逾期更新与五级分类、活期 / 定期结息、拨备差额计提等日终处理，结果写入账务并影响全班演示数据。', tip: '教学演示可重复执行；正式实训请在日终轧账核对后执行。' })) return;
      const r = await api('/dayend/cob', { method: 'POST', body: {} });
      $('#inMsg').innerHTML = `<div class="alert ok">COB 完成：逾期更新 ${r.overdue_changed.length} 笔，活期结息 ${r.interest_posted} 户（${money(r.interest_total)} 元），定期到期 ${r.fixed_settled} 户，拨备差额 ${money(r.provision_delta)} 元</div>`;
      await reload();
    } catch (e) { toast(e.message, 'err'); }
  };
}

/* ---------------------------------------------------------------- 票据与信用卡（v1.2） */
PAGES.trade = async (view) => {
  const tabs = [];
  if (canPerm('bill.view')) tabs.push(['bill', '银行承兑汇票']);
  if (canPerm('credit.view')) tabs.push(['credit', '贷记卡']);
  if (canPerm('agent.view')) tabs.push(['agent', '代发工资']);
  let tab = (S.wantTradeTab && tabs.some((t) => t[0] === S.wantTradeTab)) ? S.wantTradeTab : (tabs.length ? tabs[0][0] : 'bill');
  S.wantTradeTab = null;
  view.innerHTML = `
    <div class="page-head"><div><h1>票据与信用卡</h1>
      <div class="sub">表外业务：银行承兑汇票开票 / 承兑 / 贴现 / 到期付款 ｜ 贷记卡发卡 / 消费 / 还款 ｜ 企业代发工资</div></div>
      <div class="flex" id="tActions"></div></div>
    <div class="card"><div class="hd" style="gap:8px" id="tTabs"></div><div class="bd" id="tBody"></div></div>`;
  const paintTabs = () => {
    $('#tTabs').innerHTML = tabs.map(([k, l]) => `<button class="btn ${k === tab ? 'primary' : ''}" data-tab="${k}">${l}</button>`).join('');
    view.querySelectorAll('[data-tab]').forEach((b) => { b.onclick = () => { tab = b.dataset.tab; paintTabs(); paint(); }; });
  };
  const paint = async () => {
    const host = $('#tBody');
    $('#tActions').innerHTML = '';
    host.innerHTML = '<div class="loading">加载中…</div>';
    try {
      if (tab === 'bill') await paintBills(host);
      else if (tab === 'credit') await paintCredit(host);
      else await paintAgent(host);
    } catch (e) { host.innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; }
  };
  paintTabs();
  paint();
};

async function paintBills(host) {
  const [sm, list] = await Promise.all([api('/bills/summary'), api('/bills?size=50')]);
  const canIssue = canPerm('bill.issue');
  $('#tActions').innerHTML = canIssue ? '<button class="btn primary" id="btnBill">＋ 开票申请</button>' : '';
  if (canIssue) $('#btnBill').onclick = () => billIssueModal();
  host.innerHTML = `
    <div class="grid cols-4">
      <div class="card stat"><div class="label">票据笔数</div><div class="value">${sm.count}<small>笔</small></div></div>
      <div class="card stat"><div class="label">票面合计</div><div class="value">${money(sm.total_amount)}<small>元</small></div></div>
      <div class="card stat"><div class="label">未结清（已承兑/已贴现）</div><div class="value">${money(sm.outstanding)}<small>元</small></div></div>
      <div class="card stat accent"><div class="label">已付款</div><div class="value">${sm.by_status.PAID ? sm.by_status.PAID.count : 0}<small>笔</small></div></div>
    </div>
    <div class="card mt14"><div class="hd"><h3>票据台账</h3></div><div class="bd tight">${table([
    { title: '票据号', key: 'bill_no' },
    { title: '出票人', key: 'drawer_name' },
    { title: '收款人', key: 'payee_name' },
    { title: '票面(元)', cls: 'num', render: (r) => money(r.amount) },
    { title: '保证金', cls: 'num', render: (r) => money(r.margin) },
    { title: '出票日', key: 'issue_date' },
    { title: '到期日', key: 'due_date' },
    { title: '状态', render: (r) => tag(r.status, r.status_label) },
  ], list.items, { empty: '暂无票据，点击右上角开票', onRow: true }).replace(/<tr class="clickable" data-row="(\d+)">/g,
    (m, i) => `<tr class="clickable" data-bill="${list.items[i].id}">`)}</div></div>`;
  host.querySelectorAll('[data-bill]').forEach((tr) => { tr.onclick = () => openBill(tr.dataset.bill); });
}

function billIssueModal() {
  openModal('银行承兑汇票 · 开票申请', `
    <div class="form-grid">
      <div class="field full"><label>出票企业账户 <span class="req">*</span></label>
        <input id="bacct" placeholder="62 开头的对公账户" style="width:280px">
        <div class="alert info small mt8">需为企业活期结算账户，系统按参数收取 30% 保证金与承兑手续费 0.05%</div></div>
      <div class="field"><label>票面金额（元） <span class="req">*</span></label><input id="bamt" type="number" value="100000"></div>
      <div class="field"><label>期限 <span class="req">*</span></label>
        <select id="bmonths"><option value="6">6 个月</option><option value="3">3 个月</option><option value="1">1 个月</option><option value="12">12 个月</option></select></div>
      <div class="field full"><label>收款人名称 <span class="req">*</span></label><input id="bpayee" placeholder="如：西安秦风商贸有限公司"></div>
      <div class="field full"><label>收款人账号</label><input id="bpayeeacct" placeholder="选填"></div>
    </div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="bOk">提交开票申请</button>',
  (host, close) => {
    const inp = host.querySelector('#bacct');
    inp.oninput = async () => {
      const t = inp.value.trim();
      if (t.length < 6) return;
      const d = await api('/accounts?q=' + encodeURIComponent(t) + '&size=5');
      if (d.items[0]) inp.dataset.aid = d.items[0].id;
    };
    host.querySelector('[data-close]').onclick = close;
    host.querySelector('#bOk').onclick = async () => {
      try {
        const d = await api('/accounts?q=' + encodeURIComponent(inp.value.trim()) + '&size=5');
        if (!d.items.length) return toast('未找到该账户', 'err');
        const a = d.items.find((x) => x.category === 'CORPORATE') || d.items[0];
        await api('/bills', { method: 'POST', body: {
          account_id: a.id, amount: host.querySelector('#bamt').value,
          months: host.querySelector('#bmonths').value, payee_name: host.querySelector('#bpayee').value,
          payee_account_no: host.querySelector('#bpayeeacct').value } });
        toast('开票申请已提交，等待有权人承兑');
        close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function openBill(id) {
  const d = await api('/bills/' + id);
  const acts = [];
  if (d.status === 'ISSUED' && canPerm('bill.approve')) {
    acts.push('<button class="btn primary" id="bAccept">承兑（收保证金）</button>');
    acts.push('<button class="btn danger" id="bReject">拒付</button>');
  }
  if (d.status === 'ACCEPTED' && canPerm('bill.issue')) acts.push('<button class="btn primary" id="bDisc">办理贴现</button>');
  if ((d.status === 'ACCEPTED' || d.status === 'DISCOUNTED') && canPerm('bill.issue')) {
    acts.push('<button class="btn" id="bPay">到期付款</button>');
  }
  openModal(`银行承兑汇票 ${d.bill_no}`, `
    <div class="grid cols-3">
      <div class="card stat"><div class="label">票面金额</div><div class="value">${money(d.amount)}<small>元</small></div></div>
      <div class="card stat"><div class="label">保证金</div><div class="value">${money(d.margin)}<small>元</small></div></div>
      <div class="card stat"><div class="label">状态</div><div class="value" style="font-size:16px">${esc(d.status_label)}</div></div>
    </div>
    <dl class="kv mt14">
      <dt>出票人</dt><dd>${esc(d.drawer_name)}（账户 ${esc(d.drawer_account_no)}）</dd>
      <dt>收款人</dt><dd>${esc(d.payee_name)} ${esc(d.payee_account_no || '')}</dd>
      <dt>出票 / 到期</dt><dd>${esc(d.issue_date)} / ${esc(d.due_date)}</dd>
      <dt>承兑手续费</dt><dd>${money(d.fee)} 元</dd>
      <dt>贴现息</dt><dd>${money(d.discount_interest_fen)} 元</dd>
    </dl>
    <h4 class="mt14">票据事件</h4>
    ${table([
    { title: '动作', key: 'action' }, { title: '金额(元)', cls: 'num', render: (r) => money(r.amount_fen / 100) },
    { title: '说明', key: 'detail' }, { title: '时间', key: 'created_at' },
  ], d.events, { empty: '暂无事件' })}`,
  `${acts.join('')}<button class="btn" data-close>关闭</button>`, (host, close) => {
    const call = async (path, body) => {
      try { await api(path, { method: 'POST', body: body || {} }); toast('操作成功'); close(); render(); }
      catch (e) { toast(e.message, 'err'); }
    };
    const bind = (sel, path, body) => { const b = host.querySelector(sel); if (b) b.onclick = () => call(path, body); };
    bind('#bAccept', `/bills/${id}/accept`, {});
    bind('#bReject', `/bills/${id}/reject`, { reason: '资料不合规' });
    bind('#bDisc', `/bills/${id}/discount`, {});
    bind('#bPay', `/bills/${id}/pay`, {});
    const c = host.querySelector('[data-close]'); if (c) c.onclick = close;
  });
}

async function paintCredit(host) {
  const [sm, list] = await Promise.all([api('/credit/summary'), api('/credit-cards?size=50')]);
  $('#tActions').innerHTML = canPerm('credit.view') ? '<button class="btn primary" id="btnCc">＋ 贷记卡申请</button>' : '';
  if ($('#btnCc')) $('#btnCc').onclick = () => creditApplyModal();
  host.innerHTML = `
    <div class="grid cols-3">
      <div class="card stat"><div class="label">发卡数量</div><div class="value">${sm.count}<small>张</small></div></div>
      <div class="card stat"><div class="label">授信总额</div><div class="value">${money(sm.limit_total)}<small>元</small></div></div>
      <div class="card stat accent"><div class="label">已用额度</div><div class="value">${money(sm.used_total)}<small>元</small></div></div>
    </div>
    <div class="card mt14"><div class="hd"><h3>贷记卡台账</h3></div><div class="bd tight">${table([
    { title: '卡号', key: 'card_no' }, { title: '持卡人', key: 'customer_name' },
    { title: '额度(元)', cls: 'num', render: (r) => money(r.limit) },
    { title: '已用(元)', cls: 'num', render: (r) => money(r.used) },
    { title: '可用(元)', cls: 'num', render: (r) => money(r.available) },
    { title: '状态', render: (r) => tag(r.status, r.status_label) },
  ], list.items, { empty: '暂无贷记卡', onRow: true }).replace(/<tr class="clickable" data-row="(\d+)">/g,
    (m, i) => `<tr class="clickable" data-cc="${list.items[i].id}">`)}</div></div>`;
  host.querySelectorAll('[data-cc]').forEach((tr) => { tr.onclick = () => openCredit(tr.dataset.cc); });
}

async function creditApplyModal() {
  const custs = await api('/customers?type=PERSONAL&size=200');
  openModal('贷记卡申请', `
    <div class="form-grid">
      <div class="field full"><label>申请人 <span class="req">*</span></label>
        <select id="cccust">${custs.items.map((c) => `<option value="${c.id}">${esc(c.name)}（${esc(c.code)}）</option>`).join('')}</select></div>
      <div class="field"><label>申请额度（元） <span class="req">*</span></label><input id="cclimit" type="number" value="20000"></div>
      <div class="field"><label>还款关联账户（选填）</label><select id="ccacct"><option value="">审批后指定</option></select></div>
    </div>
    <div class="alert info small mt14">最高授信 50,000 元，审批由会计主管完成，消费需指定商户对公账户。</div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="ccOk">提交申请</button>',
  (host, close) => {
    const load = async () => {
      const d = await api('/accounts?customer_id=' + host.querySelector('#cccust').value + '&size=20');
      host.querySelector('#ccacct').innerHTML = '<option value="">审批后指定</option>' +
        d.items.filter((a) => a.status === 'NORMAL').map((a) => `<option value="${a.id}">${esc(a.account_no)}</option>`).join('');
    };
    host.querySelector('#cccust').onchange = load; load();
    host.querySelector('[data-close]').onclick = close;
    host.querySelector('#ccOk').onclick = async () => {
      try {
        await api('/credit-cards', { method: 'POST', body: {
          customer_id: Number(host.querySelector('#cccust').value),
          limit: host.querySelector('#cclimit').value,
          account_id: host.querySelector('#ccacct').value || null } });
        toast('贷记卡申请已提交'); close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function openCredit(id) {
  const d = await api('/credit-cards/' + id);
  const acts = [];
  if (d.status === 'APPLIED' && canPerm('credit.approve')) {
    acts.push('<button class="btn primary" id="cApprove">审批通过</button>');
    acts.push('<button class="btn danger" id="cReject">拒绝</button>');
  }
  if (d.status === 'ACTIVE' && canPerm('credit.consume')) acts.push('<button class="btn primary" id="cConsume">刷卡消费</button>');
  if ((d.status === 'ACTIVE' || d.status === 'FROZEN') && canPerm('credit.repay')) acts.push('<button class="btn" id="cRepay">还款</button>');
  openModal(`贷记卡 ${d.card_no}`, `
    <div class="grid cols-4">
      <div class="card stat"><div class="label">信用额度</div><div class="value">${money(d.limit)}<small>元</small></div></div>
      <div class="card stat"><div class="label">已用</div><div class="value">${money(d.used)}<small>元</small></div></div>
      <div class="card stat"><div class="label">可用</div><div class="value">${money(d.available)}<small>元</small></div></div>
      <div class="card stat"><div class="label">最低还款</div><div class="value">${money(d.min_payment)}<small>元</small></div></div>
    </div>
    <dl class="kv mt14">
      <dt>持卡人</dt><dd>${esc(d.customer_name)}</dd>
      <dt>状态</dt><dd>${esc(d.status_label)}</dd>
      <dt>账单日 / 到期还款日</dt><dd>每月 ${d.bill_day} 日 / 每月 ${d.due_day} 日</dd>
    </dl>
    <h4 class="mt14">用卡明细</h4>
    ${table([
    { title: '类型', key: 'type', render: (r) => esc({ CONSUME: '消费', REPAY: '还款' }[r.type] || r.type) },
    { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) },
    { title: '时间', key: 'created_at' },
  ], d.txns, { empty: '暂无交易' })}`,
  `${acts.join('')}<button class="btn" data-close>关闭</button>`, (host, close) => {
    host.querySelector('[data-close]').onclick = close;
    const post = async (path, body) => {
      try { await api(path, { method: 'POST', body }); toast('操作成功'); close(); render(); }
      catch (e) { toast(e.message, 'err'); }
    };
    const b1 = host.querySelector('#cApprove'); if (b1) b1.onclick = () => post(`/credit-cards/${id}/approve`, { limit: d.limit });
    const b2 = host.querySelector('#cReject'); if (b2) b2.onclick = () => post(`/credit-cards/${id}/reject`, {});
    const b3 = host.querySelector('#cConsume');
    if (b3) b3.onclick = () => {
      openModal('贷记卡消费', `
        <div class="form-grid">
          <div class="field full"><label>商户对公账户 <span class="req">*</span></label><input id="mAcct" placeholder="输入商户账号查询" style="width:280px"></div>
          <div class="field full"><label>消费金额（元） <span class="req">*</span></label><input id="mAmt" type="number" value="1000"></div>
        </div>`, '<button class="btn" data-close>取消</button><button class="btn primary" id="mOk">确认消费</button>',
      (h2, c2) => {
        h2.querySelector('[data-close]').onclick = c2;
        h2.querySelector('#mOk').onclick = async () => {
          try {
            const acc = await api('/accounts?q=' + encodeURIComponent(h2.querySelector('#mAcct').value.trim()) + '&size=5');
            const a = acc.items.find((x) => x.category === 'CORPORATE');
            if (!a) return toast('未找到商户对公账户', 'err');
            await api(`/credit-cards/${id}/consume`, { method: 'POST', body: { amount: h2.querySelector('#mAmt').value, merchant_account_id: a.id } });
            toast('消费成功'); c2(); close(); render();
          } catch (e) { toast(e.message, 'err'); }
        };
      });
    };
    const b4 = host.querySelector('#cRepay');
    if (b4) b4.onclick = () => {
      openModal('贷记卡还款', `
        <div class="form-grid">
          <div class="field full"><label>还款账户账号 <span class="req">*</span></label><input id="rAcct" placeholder="输入还款账户" style="width:280px"></div>
          <div class="field full"><label>还款金额（元） <span class="req">*</span></label><input id="rAmt" type="number" value="${d.used}"></div>
        </div>`, '<button class="btn" data-close>取消</button><button class="btn primary" id="rOk">确认还款</button>',
      (h3, c3) => {
        h3.querySelector('[data-close]').onclick = c3;
        h3.querySelector('#rOk').onclick = async () => {
          try {
            const acc = await api('/accounts?q=' + encodeURIComponent(h3.querySelector('#rAcct').value.trim()) + '&size=5');
            if (!acc.items.length) return toast('未找到还款账户', 'err');
            await api(`/credit-cards/${id}/repay`, { method: 'POST', body: { amount: h3.querySelector('#rAmt').value, account_id: acc.items[0].id } });
            toast('还款成功'); c3(); close(); render();
          } catch (e) { toast(e.message, 'err'); }
        };
      });
    };
  });
}

async function paintAgent(host) {
  const list = await api('/agent/batches?size=50');
  $('#tActions').innerHTML = canPerm('agent.payroll') ? '<button class="btn primary" id="btnPay">＋ 新建代发批次</button>' : '';
  if ($('#btnPay')) $('#btnPay').onclick = () => payrollModal();
  host.innerHTML = `
    <div class="card"><div class="hd"><h3>代发业务台账</h3></div><div class="bd tight">${table([
    { title: '批次号', key: 'batch_no' }, { title: '企业账户', key: 'corp_account_no' },
    { title: '笔数', cls: 'num', key: 'count' },
    { title: '金额合计(元)', cls: 'num', render: (r) => money(r.total) },
    { title: '手续费', cls: 'num', render: (r) => money(r.fee) },
    { title: '时间', key: 'created_at' },
  ], list.items, { empty: '暂无代发批次', onRow: true }).replace(/<tr class="clickable" data-row="(\d+)">/g,
    (m, i) => `<tr class="clickable" data-ag="${list.items[i].id}">`)}</div></div>`;
  host.querySelectorAll('[data-ag]').forEach((tr) => { tr.onclick = () => openAgent(tr.dataset.ag); });
}

async function openAgent(id) {
  const d = await api('/agent/batches/' + id);
  openModal(`代发批次 ${d.batch_no}`, `
    <div class="grid cols-3">
      <div class="card stat"><div class="label">笔数</div><div class="value">${d.count}<small>笔</small></div></div>
      <div class="card stat"><div class="label">金额合计</div><div class="value">${money(d.total)}<small>元</small></div></div>
      <div class="card stat"><div class="label">手续费</div><div class="value">${money(d.fee)}<small>元</small></div></div>
    </div>
    ${table([
    { title: '收款账号', key: 'account_no' },
    { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) },
    { title: '状态', render: (r) => tag(r.status, r.status === 'OK' ? '已入账' : '失败') },
  ], d.items, { empty: '无明细' })}`, '<button class="btn" data-close>关闭</button>',
  (host, close) => { host.querySelector('[data-close]').onclick = close; });
}

function payrollModal() {
  openModal('企业代发工资', `
    <div class="form-grid">
      <div class="field full"><label>付款企业账户 <span class="req">*</span></label><input id="pAcct" placeholder="输入企业活期结算账户" style="width:300px"></div>
      <div class="field full"><label>代发明细（每行：账号,金额） <span class="req">*</span></label>
        <textarea id="pItems" rows="5" placeholder="6217000000000001,5000&#10;6217000000000002,4500"></textarea></div>
    </div>
    <div class="alert info small mt14">整批校验：任一条账号不存在或状态异常，整批退回；批次最多 200 笔。</div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="pOk">提交代发</button>',
  (host, close) => {
    host.querySelector('[data-close]').onclick = close;
    host.querySelector('#pOk').onclick = async () => {
      try {
        const acc = await api('/accounts?q=' + encodeURIComponent(host.querySelector('#pAcct').value.trim()) + '&size=5');
        const a = acc.items.find((x) => x.category === 'CORPORATE');
        if (!a) return toast('未找到企业账户', 'err');
        const items = host.querySelector('#pItems').value.split('\n').map((l) => l.trim()).filter(Boolean)
          .map((l) => { const p = l.split(/[,，\s]+/); return { account_no: p[0], amount: p[1] }; });
        if (!items.length) return toast('请填写代发明细', 'err');
        await api('/agent/payroll', { method: 'POST', body: { corp_account_id: a.id, items } });
        toast('代发成功'); close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

/* ---------------------------------------------------------------- 运营内控（v1.2） */
const RISK_LABEL = { LOW: '低风险', MEDIUM: '中风险', HIGH: '高风险', '低': '低风险', '中': '中风险', '高': '高风险' };
PAGES.ops = async (view) => {
  const [hs, vs, ch] = await Promise.all([
    canPerm('cash.handover') ? api('/cash/handover?size=20') : Promise.resolve({ items: [] }),
    canPerm('voucher.query') ? api('/teller/vouchers') : Promise.resolve({ items: [] }),
    api('/day').catch(() => ({})),
  ]);
  const authRows = canPerm('auth.approve') ? (await api('/authorizations?size=20')).items : [];
  const kyc = canPerm('kyc.review') ? await api('/kyc/due') : { items: [] };
  view.innerHTML = `
    <div class="page-head"><div><h1>运营内控</h1>
      <div class="sub">尾箱交接（双人确认）· 重要空白凭证作废/缴回 · 大额业务授权记录 · 客户 KYC 风险复核</div></div></div>
    <div class="grid cols-2">
      <div class="card"><div class="hd"><h3>现金尾箱交接</h3><span class="spacer"></span>
        ${canPerm('cash.handover') ? '<button class="btn sm primary" id="btnHo">发起交接</button>' : ''}</div>
        <div class="bd tight" id="hoList">${table([
    { title: '编号', key: 'id' }, { title: '交出', key: 'from_name' }, { title: '接收', key: 'to_name' },
    { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) },
    { title: '状态', render: (r) => tag(r.status, r.status_label) },
    { title: '', cls: 'right', render: (r) => (r.status === 'PENDING' && r.to_teller_id === S.me.id
      ? `<button class="btn sm primary" data-confirm="${r.id}">确认接收</button>` : '') },
  ], hs.items, { empty: '暂无交接记录' })}</div></div>
      <div class="card"><div class="hd"><h3>我的重要空白凭证</h3></div>
        <div class="bd tight">${table([
    { title: '凭证号', key: 'voucher_no' }, { title: '类型', key: 'type_name' },
    { title: '', cls: 'right', render: (r) => `<button class="btn sm" data-ret="${r.voucher_no}">缴回</button>${canPerm('voucher.void') ? `<button class="btn sm danger" data-void="${r.voucher_no}">作废</button>` : ''}` },
  ], vs.items.slice(0, 15), { empty: '暂无领用凭证' })}</div></div>
    </div>
    <div class="grid cols-2 mt14">
      ${canPerm('auth.approve') ? `<div class="card"><div class="hd"><h3>大额业务授权记录</h3></div><div class="bd tight">${table([
    { title: '业务', key: 'biz_label' }, { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) },
    { title: '授权人', key: 'supervisor_name' }, { title: '时间', key: 'created_at' },
  ], authRows, { empty: '暂无授权记录（≥5 万元业务需主管授权）' })}</div></div>` : '<div class="card"><div class="hd"><h3>大额业务授权</h3></div><div class="bd"><div class="alert info small">本柜员无授权查询权限；≥5 万元现金业务需主管授权，由主管账号录入授权密码，记录可在主管端查询。</div></div></div>'}
      ${canPerm('kyc.review') ? `<div class="card"><div class="hd"><h3>KYC 到期/高风险客户复核</h3></div><div class="bd tight">${table([
    { title: '客户', key: 'name' },
    { title: '类型', render: (r) => esc(r.type === 'PERSONAL' ? '个人' : '对公') },
    { title: '风险等级', render: (r) => esc(RISK_LABEL[r.risk_level] || r.risk_level) },
    { title: '上次复核后到期日', render: (r) => esc(r.next_review_date || '未复核') },
    { title: '', cls: 'right', render: (r) => `<button class="btn sm primary" data-kyc="${r.id}">复核</button>` },
  ], kyc.items.slice(0, 12), { empty: '暂无待复核客户' })}
  ${kyc.total > 12 ? `<div class="alert info small mt8">共 ${kyc.total} 位客户待复核，此处显示前 12 位；已复核客户会自动移出清单。</div>` : ''}</div></div>` : '<div class="card"><div class="hd"><h3>客户 KYC</h3></div><div class="bd"><div class="alert info small">KYC 风险复核由风险经理 / 会计主管办理；柜员开户时系统已强制校验证件号、联系电话与企业法人信息。</div></div></div>'}
    </div>`;
  const btnHo = $('#btnHo');
  if (btnHo) btnHo.onclick = () => handoverModal();
  view.querySelectorAll('[data-confirm]').forEach((b) => {
    b.onclick = async () => {
      try { await api('/cash/handover/' + b.dataset.confirm + '/confirm', { method: 'POST', body: {} }); toast('已确认接收'); render(); }
      catch (e) { toast(e.message, 'err'); }
    };
  });
  view.querySelectorAll('[data-ret]').forEach((b) => {
    b.onclick = async () => {
      try { await api('/vouchers/return', { method: 'POST', body: { voucher_no: b.dataset.ret } }); toast('凭证已缴回库存'); render(); }
      catch (e) { toast(e.message, 'err'); }
    };
  });
  view.querySelectorAll('[data-void]').forEach((b) => {
    b.onclick = async () => {
      const reason = prompt('请输入凭证作废原因');
      if (!reason) return;
      try { await api('/vouchers/void', { method: 'POST', body: { voucher_no: b.dataset.void, reason } }); toast('凭证已作废'); render(); }
      catch (e) { toast(e.message, 'err'); }
    };
  });
  view.querySelectorAll('[data-kyc]').forEach((b) => {
    b.onclick = () => kycModal(b.dataset.kyc);
  });
};

function handoverModal() {
  openModal('发起现金尾箱交接', `
    <div class="form-grid">
      <div class="field full"><label>接收柜员账号 <span class="req">*</span></label><input id="hTo" placeholder="如 teller02"></div>
      <div class="field full"><label>交接金额（元） <span class="req">*</span></label><input id="hAmt" type="number" value="1000"></div>
      <div class="field full"><label>交接原因</label><input id="hReason" value="尾箱现金交接"></div>
    </div>
    <div class="alert info small mt14">发起后现金从本柜员箱转出，需接收柜员登录本人账号确认后才入其现金箱（双人复核）。</div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="hOk">发起交接</button>',
  (host, close) => {
    host.querySelector('[data-close]').onclick = close;
    host.querySelector('#hOk').onclick = async () => {
      try {
        await api('/cash/handover', { method: 'POST', body: { to_teller: host.querySelector('#hTo').value.trim(),
          amount: host.querySelector('#hAmt').value, reason: host.querySelector('#hReason').value } });
        toast('交接已发起，等待对方确认'); close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

function kycModal(cid) {
  openModal('客户 KYC 复核', `
    <div class="form-grid">
      <div class="field full"><label>调整后风险等级 <span class="req">*</span></label>
        <select id="kLevel"><option value="LOW">低风险</option><option value="MEDIUM">中风险</option><option value="HIGH">高风险</option></select></div>
      <div class="field full"><label>复核结论 <span class="req">*</span></label>
        <textarea id="kNote" rows="3" placeholder="如：核查经营流水与资金来源，维持中风险"></textarea></div>
    </div>`, '<button class="btn" data-close>取消</button><button class="btn primary" id="kOk">提交复核</button>',
  (host, close) => {
    host.querySelector('[data-close]').onclick = close;
    host.querySelector('#kOk').onclick = async () => {
      try {
        const r = await api('/kyc/' + cid, { method: 'POST', body: {
          risk_level: host.querySelector('#kLevel').value, conclusion: host.querySelector('#kNote').value } });
        toast(r.message); close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

/* ---------------------------------------------------------------- 教学分析与报告（v1.2） */
PAGES.teach = async (view) => {
  const mode = await api('/teaching/mode');
  let an = null;
  try { an = await api('/teaching/analysis'); } catch (e) { an = null; }
  if (!an) {
    view.innerHTML = `
      <div class="page-head"><div><h1>教学分析与报告</h1><div class="sub">实训 / 测评模式切换 · 班级成绩分析 · 学生实验报告导出</div></div></div>
      <div class="card"><div class="hd"><h3>教学模式</h3><span class="spacer"></span>
        <span class="tag ${mode.mode === 'TEST' ? 'warn' : 'ok'}">当前：${esc(mode.label)}</span></div>
        <div class="bd"><div class="flex">
          <button class="btn ${mode.mode === 'PRACTICE' ? 'primary' : ''}" data-mode="PRACTICE">实训模式（可看提示）</button>
          <button class="btn ${mode.mode === 'TEST' ? 'primary' : ''}" data-mode="TEST">测评模式（关闭提示）</button>
        </div>
        <div class="alert warn small mt14">当前岗位可切换教学模式，但成绩分析与实验报告仅教师/管理员可查看（需 score.* 权限）。</div></div></div>`;
    view.querySelectorAll('[data-mode]').forEach((b) => {
      b.onclick = async () => {
        try { const r = await api('/teaching/mode', { method: 'POST', body: { mode: b.dataset.mode } }); toast('已切换为' + r.label); render(); }
        catch (e) { toast(e.message, 'err'); }
      };
    });
    return;
  }
  view.innerHTML = `
    <div class="page-head"><div><h1>教学分析与报告</h1>
      <div class="sub">实训 / 测评模式切换 · 班级成绩分析 · 学生实验报告导出</div></div></div>
    <div class="card"><div class="hd"><h3>教学模式</h3><span class="spacer"></span>
      <span class="tag ${mode.mode === 'TEST' ? 'warn' : 'ok'}">当前：${esc(mode.label)}</span></div>
      <div class="bd"><div class="flex">
        <button class="btn ${mode.mode === 'PRACTICE' ? 'primary' : ''}" data-mode="PRACTICE">实训模式（可看提示）</button>
        <button class="btn ${mode.mode === 'TEST' ? 'primary' : ''}" data-mode="TEST">测评模式（关闭提示）</button>
      </div>
      <div class="alert info small mt14">测评模式下学生端“帮助与知识库”不可用，用于课程考核或竞赛；切换需教师/管理员权限。</div></div></div>
    <div class="grid cols-4 mt14">
      <div class="card stat"><div class="label">任务分派</div><div class="value">${an.overall.assignments}<small>人次</small></div></div>
      <div class="card stat"><div class="label">已评分</div><div class="value">${an.overall.scored}<small>人次</small></div></div>
      <div class="card stat accent"><div class="label">平均分</div><div class="value">${an.overall.avg}<small>分</small></div></div>
      <div class="card stat"><div class="label">任务模板</div><div class="value">${an.tasks.length}<small>个</small></div></div>
    </div>
    <div class="card mt14"><div class="hd"><h3>按任务统计</h3></div><div class="bd tight">${table([
    { title: '任务', render: (r) => `${esc(r.code)} ${esc(r.name)}` },
    { title: '分派', cls: 'num', key: 'assigned' },
    { title: '提交', cls: 'num', key: 'submitted' },
    { title: '完成率', cls: 'num', render: (r) => `${r.completion_rate}%` },
    { title: '平均分', cls: 'num', render: (r) => (r.avg == null ? '—' : r.avg) },
    { title: '最高/最低', cls: 'num', render: (r) => `${r.max == null ? '—' : r.max} / ${r.min == null ? '—' : r.min}` },
    { title: '及格率', cls: 'num', render: (r) => (r.pass_rate == null ? '—' : r.pass_rate + '%') },
  ], an.tasks, { empty: '暂无任务' })}</div></div>
    <div class="grid cols-2 mt14">
      <div class="card"><div class="hd"><h3>学生成绩</h3></div><div class="bd tight">${table([
    { title: '学生', key: 'name' }, { title: '账号', key: 'username' },
    { title: '任务', cls: 'num', render: (r) => `${r.scored} / ${r.assigned}` },
    { title: '平均分', cls: 'num', render: (r) => (r.avg == null ? '—' : r.avg) },
    { title: '差错', cls: 'num', key: 'errors' },
    { title: '', cls: 'right', render: (r) => `<a class="btn sm" href="/api/teaching/report/${r.student_id}.md" target="_blank">报告</a>` },
  ], an.students, { empty: '暂无学生成绩' })}</div></div>
      <div class="card"><div class="hd"><h3>差错集中任务 TOP5</h3></div><div class="bd tight">${table([
    { title: '任务', render: (r) => `${esc(r.code)} ${esc(r.name)}` },
    { title: '差错次数', cls: 'num', key: 'count' },
  ], an.error_top, { empty: '暂无差错记录' })}</div></div>
    </div>`;
  view.querySelectorAll('[data-mode]').forEach((b) => {
    b.onclick = async () => {
      try { const r = await api('/teaching/mode', { method: 'POST', body: { mode: b.dataset.mode } }); toast('已切换为' + r.label); render(); }
      catch (e) { toast(e.message, 'err'); }
    };
  });
};

/* ---------------------------------------------------------------- 支付结算（v1.3） */
const SETTLE_KIND = {
  CHEQUE_CASH: '现金支票', CHEQUE_TRANS: '转账支票', PROMISSORY: '银行本票',
  BANK_DRAFT: '银行汇票', REMITTANCE: '汇兑', ENTRUST: '委托收款',
};

PAGES.settle = async (view) => {
  const tabs = [];
  if (canPerm('settle.view') || canPerm('settle.issue')) tabs.push(['biz', '结算业务']);
  if (canPerm('clearing.view') || canPerm('clearing.clear')) tabs.push(['clear', '同城票据交换']);
  if (canPerm('term.view') || canPerm('term.open')) tabs.push(['term', '单位定期 / 大额存单']);
  if (canPerm('debit.view') || canPerm('debit.manage')) tabs.push(['debit', '代理收付（代扣）']);
  let tab = tabs.length ? tabs[0][0] : 'biz';
  view.innerHTML = `
    <div class="page-head"><div><h1>支付结算</h1>
      <div class="sub">支票 / 本票 / 汇票 / 汇兑 / 委托收款 ｜ 同城票据交换与清算 ｜ 单位定期与大额存单 ｜ 代扣代缴</div></div>
      <div class="flex" id="sActions"></div></div>
    <div class="card"><div class="hd" style="gap:8px" id="sTabs"></div><div class="bd" id="sBody"></div></div>`;
  const paintTabs = () => {
    $('#sTabs').innerHTML = tabs.map(([k, l]) => `<button class="btn ${k === tab ? 'primary' : ''}" data-tab="${k}">${l}</button>`).join('');
    view.querySelectorAll('[data-tab]').forEach((b) => { b.onclick = () => { tab = b.dataset.tab; paintTabs(); paint(); }; });
  };
  const paint = async () => {
    const host = $('#sBody');
    $('#sActions').innerHTML = '';
    host.innerHTML = '<div class="loading">加载中…</div>';
    try {
      if (tab === 'biz') await paintSettle(host);
      else if (tab === 'clear') await paintClearing(host);
      else if (tab === 'term') await paintTerm(host);
      else await paintDebit(host);
    } catch (e) { host.innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; }
  };
  paintTabs();
  paint();
};

async function paintSettle(host) {
  const [sm, list] = await Promise.all([api('/settle/summary'), api('/settle/list?size=50')]);
  $('#sActions').innerHTML = canPerm('settle.issue') ? '<button class="btn primary" id="btnIssue">＋ 受理结算业务</button>' : '';
  if (canPerm('settle.issue')) $('#btnIssue').onclick = () => settleIssueModal();
  host.innerHTML = `
    <div class="grid cols-4">
      ${sm.items.map((k) => `<div class="card stat"><div class="label">${esc(k.label)}</div>
        <div class="value">${k.count}<small>笔 / 已解付 ${k.cleared}</small></div>
        <div class="small muted">合计 ${money(k.amount)} 元</div></div>`).join('') || '<div class="card stat"><div class="label">尚无结算业务</div><div class="value" style="font-size:15px">点击右上角受理</div></div>'}
    </div>
    <div class="card mt14"><div class="hd"><h3>结算台账</h3><span class="spacer"></span>
      <span class="muted small">累计发生 ${money(sm.total_amount)} 元</span></div>
    <div class="bd tight">${table([
    { title: '业务号', key: 'settle_no' },
    { title: '种类', key: 'kind_label' },
    { title: '付款人', render: (r) => esc(r.drawer_name || '') },
    { title: '收款人', render: (r) => esc(r.payee_name || '') },
    { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) },
    { title: '手续费', cls: 'num', render: (r) => money(r.fee) },
    { title: '出票日 / 到期', render: (r) => `${esc(r.issue_date)} / ${esc(r.due_date || '—')}` },
    { title: '状态', render: (r) => tag(r.status, r.status_label) },
  ], list.items, { empty: '暂无结算业务', onRow: true }).replace(/<tr class="clickable" data-row="(\d+)">/g,
    (m, i) => `<tr class="clickable" data-sid="${list.items[i].id}">`)}</div></div>`;
  host.querySelectorAll('[data-sid]').forEach((tr) => { tr.onclick = () => openSettlement(tr.dataset.sid); });
}

function settleIssueModal() {
  openModal('受理支付结算业务', `
    <div class="form-grid">
      <div class="field"><label>业务种类 <span class="req">*</span></label>
        <select id="sKind">${Object.keys(SETTLE_KIND).map((k) => `<option value="${k}">${SETTLE_KIND[k]}</option>`).join('')}</select></div>
      <div class="field"><label>结算金额（元） <span class="req">*</span></label><input id="sAmt" type="number" value="1000"></div>
      <div class="field full"><label>付款账户 <span class="req">*</span></label><div id="sPick"></div></div>
      <div class="field full"><label>收款人名称 <span class="req">*</span></label><input id="sPayee" placeholder="如：西安星河科技有限公司"></div>
      <div class="field full"><label>收款人本行账户（同行可选）</label><div id="sPick2"></div></div>
      <div class="field full"><label>收款人开户行（跨行必填）</label><input id="sBank" placeholder="如：工商银行北京分行"></div>
    </div>
    <div class="alert info small mt14">现金支票只能由基本存款账户签发；本票/汇票/跨行汇兑签发票据时先挂“开出本票/汇票/清算资金往来”，解付时再入收款人账户。</div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="sOk">提交受理</button>', async (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    await accountPicker($('#sPick', host), null, null);
    await accountPicker($('#sPick2', host), null, null);
    $('#sOk', host).onclick = async () => {
      const a = S.pickAccount;
      if (!a) return toast('请先选择付款账户', 'warn');
      const p2 = $('#sPick2', host).querySelector('.alert.ok');
      try {
        const r = await api('/settle/issue', { method: 'POST', body: {
          kind: $('#sKind', host).value, account_id: a.id, amount: $('#sAmt', host).value,
          payee_name: $('#sPayee', host).value, payee_bank: $('#sBank', host).value } });
        toast('受理成功：' + r.settle_no + '（' + r.status_label + '）');
        close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function openSettlement(id) {
  const d = await api('/settle/' + id);
  const acts = [];
  if ((d.status === 'ISSUED' || d.status === 'PRESENTED') && canPerm('settle.issue')) {
    acts.push('<button class="btn primary" id="sClear">解付入账</button>');
    acts.push('<button class="btn" id="sRefund">未用退回 / 退票</button>');
  }
  const lines = (d.entry && d.entry.lines) || [];
  openModal(`${d.kind_label} ${d.settle_no}`, `
    <div class="grid cols-3">
      <div class="card stat"><div class="label">金额</div><div class="value">${money(d.amount)}<small>元</small></div></div>
      <div class="card stat"><div class="label">手续费</div><div class="value">${money(d.fee)}<small>元</small></div></div>
      <div class="card stat"><div class="label">状态</div><div class="value" style="font-size:16px">${esc(d.status_label)}</div></div>
    </div>
    <dl class="kv mt14">
      <dt>付款账户</dt><dd>${esc(d.drawer_account_no || '')} ${esc(d.customer_name || '')}</dd>
      <dt>收款人</dt><dd>${esc(d.payee_name)} ${esc(d.payee_bank || '')}</dd>
      <dt>出票 / 到期</dt><dd>${esc(d.issue_date)} / ${esc(d.due_date || '—')}</dd>
      <dt>备注</dt><dd>${esc(d.remark || '—')}</dd>
    </dl>
    <h4 class="mt14">会计分录</h4>
    ${table([
    { title: '方向', key: 'direction' }, { title: '科目', render: (r) => `${esc(r.subject_code)} ${esc(r.subject_name || '')}` },
    { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) },
  ], lines, { empty: '暂无分录' })}`,
  `<button class="btn" data-close>关闭</button>${acts.join('')}`, (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    if ($('#sClear', host)) $('#sClear', host).onclick = async () => {
      try { await api(`/settle/${id}/clear`, { method: 'POST', body: {} }); toast('已解付'); close(); openSettlement(id); render(); }
      catch (e) { toast(e.message, 'err'); }
    };
    if ($('#sRefund', host)) $('#sRefund', host).onclick = async () => {
      if (!await confirmDanger({ title: '结算业务未用退回', okText: '确认退回', icon: '↩️', text: '将把该笔结算资金退回付款人原账户，并登记退回原因“未用退回”，该操作会生成反向账务记录。' })) return;
      try { await api(`/settle/${id}/refund`, { method: 'POST', body: { reason: '未用退回' } }); toast('已退回原账户'); close(); openSettlement(id); render(); }
      catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function paintClearing(host) {
  const [list] = await Promise.all([api('/clearing/list')]);
  const cur = list.items.find((x) => x.status === 'OPEN');
  $('#sActions').innerHTML = canPerm('clearing.view') ? '<button class="btn primary" id="btnBatch">＋ 新建今日交换批次</button>' : '';
  if (canPerm('clearing.view')) $('#btnBatch').onclick = async () => {
    try { const b = await api('/clearing/new', { method: 'POST', body: {} }); toast('批次 ' + b.batch_no + ' 已就绪'); render(); }
    catch (e) { toast(e.message, 'err'); }
  };
  host.innerHTML = `${cur ? '' : '<div class="alert info small">今日尚无“提出/提入”批次，点击右上角新建。提出=本行持票向对方行收款，提入=对方行持票向本行收款。</div>'}
    <div class="card"><div class="hd"><h3>交换批次</h3></div><div class="bd tight">${table([
    { title: '批次号', key: 'batch_no' }, { title: '营业日', key: 'business_date' },
    { title: '机构', key: 'branch_name' },
    { title: '提出借方', cls: 'num', render: (r) => money(r.present_debit_fen / 100) },
    { title: '提出贷方', cls: 'num', render: (r) => money(r.present_credit_fen / 100) },
    { title: '提入借方', cls: 'num', render: (r) => money(r.inward_debit_fen / 100) },
    { title: '提入贷方', cls: 'num', render: (r) => money(r.inward_credit_fen / 100) },
    { title: '清算差额', cls: 'num', render: (r) => money(r.net) },
    { title: '状态', render: (r) => tag(r.status, r.status === 'OPEN' ? '待清算' : '已清算') },
    { title: '', cls: 'right', render: (r) => `<button class="btn sm" data-batch="${r.id}">查看</button>` },
  ], list.items, { empty: '暂无交换批次' })}</div></div>
    ${cur ? `<div class="card mt14"><div class="hd"><h3>当前批次 ${esc(cur.batch_no)} 明细</h3>
      <span class="spacer"></span><button class="btn sm" id="btnItem">＋ 录入交换条目</button></div>
      <div class="bd tight">${table([
    { title: '方向', key: 'direction_label' }, { title: '借贷', key: 'side_label' },
    { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) },
    { title: '状态', key: 'status' },
    { title: '退票原因', render: (r) => esc(r.reason || '—') },
    { title: '', cls: 'right', render: (r) => (r.status === 'PENDING' ? `<button class="btn sm danger" data-ret="${r.id}">退票</button>` : '') },
  ], cur.items, { empty: '尚未录入条目' })}</div>
      <div class="bd"><button class="btn primary" id="btnClear" ${canPerm('clearing.clear') ? '' : 'disabled'}>执行清算（差额入 1011 清算资金往来）</button>
      ${canPerm('clearing.clear') ? '' : '<span class="muted small">需会计主管权限 clearing.clear</span>'}</div></div>` : ''}`;
  host.querySelectorAll('[data-batch]').forEach((b) => { b.onclick = () => openClearing(b.dataset.batch); });
  host.querySelectorAll('[data-ret]').forEach((b) => { b.onclick = async () => {
    if (!await confirmDanger({ title: '确认退票', okText: '确认退票', icon: '↩️', text: '将以“付款人账户余额不足”为由退回该交换票据条目，并登记退票记录。' })) return;
    try { await api('/clearing/items/' + b.dataset.ret + '/return', { method: 'POST', body: { reason: '付款人账户余额不足' } }); toast('已退票'); render(); }
    catch (e) { toast(e.message, 'err'); }
  }; });
  if ($('#btnItem')) $('#btnItem').onclick = () => openModal('录入交换条目', `
    <div class="form-grid">
      <div class="field"><label>方向</label><select id="cDir"><option value="PRESENT">提出（本行收款）</option><option value="INWARD">提入（本行付款）</option></select></div>
      <div class="field"><label>借贷</label><select id="cSide"><option value="DEBIT">借方</option><option value="CREDIT">贷方</option></select></div>
      <div class="field full"><label>金额（元） <span class="req">*</span></label><input id="cAmt" type="number" value="50000"></div>
    </div>`, '<button class="btn" data-close>取消</button><button class="btn primary" id="cOk">录入</button>', (h2, c2) => {
    h2.querySelectorAll('[data-close]').forEach((x) => x.onclick = c2);
    $('#cOk', h2).onclick = async () => {
      try {
        await api('/clearing/' + cur.id + '/items', { method: 'POST', body: {
          direction: $('#cDir', h2).value, side: $('#cSide', h2).value, amount: $('#cAmt', h2).value } });
        toast('条目已录入'); c2(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
  if ($('#btnClear') && canPerm('clearing.clear')) $('#btnClear').onclick = async () => {
    if (!await confirmDanger({ title: '执行票据交换清算', okText: '确认清算', icon: '🏦', text: '将按交换批次汇总应收 / 应付差额，净额记入“1011 清算资金往来”；清算完成后该批次不能再录入交换条目。' })) return;
    try { const r = await api('/clearing/' + cur.id + '/clear', { method: 'POST', body: {} }); toast('清算完成，差额 ' + r.net + ' 元'); render(); }
    catch (e) { toast(e.message, 'err'); }
  };
}

async function openClearing(id) {
  const d = await api('/clearing/' + id);
  openModal('同城票据交换 ' + d.batch_no, `
    <div class="grid cols-3">
      <div class="card stat"><div class="label">提出借方/贷方</div><div class="value" style="font-size:15px">${money(d.present_debit)} / ${money(d.present_credit)}</div></div>
      <div class="card stat"><div class="label">提入借方/贷方</div><div class="value" style="font-size:15px">${money(d.inward_debit)} / ${money(d.inward_credit)}</div></div>
      <div class="card stat accent"><div class="label">清算差额（正=应收）</div><div class="value" style="font-size:16px">${money(d.net)}</div></div>
    </div>
    <div class="mt14">${table([
    { title: '方向', key: 'direction_label' }, { title: '借贷', key: 'side_label' },
    { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) }, { title: '状态', key: 'status' },
  ], d.items, { empty: '暂无条目' })}</div>`, '<button class="btn" data-close>关闭</button>', (h, c) => {
    h.querySelector('[data-close]').onclick = c;
  });
}

async function paintTerm(host) {
  const list = await api('/term/list?size=50');
  $('#sActions').innerHTML = canPerm('term.open') ? '<button class="btn primary" id="btnTerm">＋ 开立单位定期 / 大额存单</button>' : '';
  if (canPerm('term.open')) $('#btnTerm').onclick = () => termOpenModal();
  host.innerHTML = `
    <div class="alert info small">单位定期与大额存单以“对公结算账户转存”方式办理：开户时从结算账户扣款贷记 201104 单位定期存款；支取按到期/提前分别计息（提前按活期利率）。</div>
    <div class="card mt14"><div class="hd"><h3>定期存单台账</h3></div><div class="bd tight">${table([
    { title: '存单号', key: 'cert_no' }, { title: '产品', key: 'product_label' },
    { title: '户名', render: (r) => esc(r.customer_name || '') },
    { title: '本金(元)', cls: 'num', render: (r) => money(r.principal) },
    { title: '已支取', cls: 'num', render: (r) => money(r.withdrawn) },
    { title: '年利率', cls: 'num', render: (r) => (r.rate * 100).toFixed(2) + '%' },
    { title: '期限', cls: 'num', render: (r) => r.term_months + ' 个月' },
    { title: '到期日', key: 'due_date' },
    { title: '状态', render: (r) => tag(r.status, r.status_label) },
    { title: '', cls: 'right', render: (r) => (r.status === 'CLOSED' ? '' : `<button class="btn sm" data-term="${r.id}">支取</button>`) },
  ], list.items, { empty: '暂无定期存单' })}</div></div>`;
  host.querySelectorAll('[data-term]').forEach((b) => { b.onclick = () => termWithdrawModal(b.dataset.term); });
}

function termOpenModal() {
  openModal('开立单位定期存款 / 大额存单', `
    <div class="form-grid">
      <div class="field"><label>产品</label><select id="tProd"><option value="CORP_TERM">单位定期存款</option><option value="CD">大额存单</option></select></div>
      <div class="field"><label>期限</label><select id="tTerm"><option value="3">3 个月</option><option value="6">6 个月</option><option value="12" selected>12 个月</option><option value="24">24 个月</option><option value="36">36 个月</option></select></div>
      <div class="field full"><label>金额（元） <span class="req">*</span></label><input id="tAmt" type="number" value="100000"></div>
      <div class="field full"><label>转存账户（对公结算账户） <span class="req">*</span></label><div id="tPick"></div></div>
    </div>`, '<button class="btn" data-close>取消</button><button class="btn primary" id="tOk">确认转存</button>', async (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    await accountPicker($('#tPick', host), null, null);
    $('#tOk', host).onclick = async () => {
      const a = S.pickAccount;
      if (!a) return toast('请先选择转存账户', 'warn');
      try {
        const r = await api('/term/open', { method: 'POST', body: {
          account_id: a.id, product: $('#tProd', host).value, term_months: $('#tTerm', host).value,
          amount: $('#tAmt', host).value } });
        toast('存单 ' + r.cert_no + ' 已开立'); close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

function termWithdrawModal(id) {
  openModal('支取单位定期存款', `
    <div class="alert warn small">全额支取且已到期按票面利率计息；部分支取或提前支取按活期利率计息，利息直接入原结算账户。</div>
    <div class="field mt14"><label>本次支取金额（元，留空=全部支取）</label><input id="wAmt" type="number" placeholder="全部支取"></div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="wOk">确认支取</button>', (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    $('#wOk', host).onclick = async () => {
      try {
        const body = {};
        if ($('#wAmt', host).value) body.amount = $('#wAmt', host).value;
        const r = await api('/term/' + id + '/withdraw', { method: 'POST', body });
        toast('支取成功，本次利息 ' + r.this_interest + ' 元，状态 ' + r.status_label);
        close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function paintDebit(host) {
  const [ags, batches] = await Promise.all([api('/debit/agreements?size=50'), api('/debit/batches')]);
  $('#sActions').innerHTML = (canPerm('debit.manage') ? '<button class="btn" id="btnAg">＋ 签约代扣</button>' : '') +
    (canPerm('debit.run') ? '<button class="btn primary" id="btnRun">批量代扣</button>' : '');
  if ($('#btnAg')) $('#btnAg').onclick = () => debitAgreementModal();
  if ($('#btnRun')) $('#btnRun').onclick = () => debitRunModal();
  host.innerHTML = `
    <div class="grid cols-2">
      <div class="card"><div class="hd"><h3>代扣协议</h3></div><div class="bd tight">${table([
    { title: '协议号', key: 'agreement_no' }, { title: '户名', render: (r) => esc(r.customer_name || '') },
    { title: '账号', key: 'account_no' }, { title: '业务', key: 'biz_label' },
    { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) },
    { title: '收费单位', render: (r) => esc(r.payee_name) },
    { title: '状态', render: (r) => tag(r.status, r.status === 'ACTIVE' ? '生效' : '已撤销') },
    { title: '', cls: 'right', render: (r) => (r.status === 'ACTIVE' && canPerm('debit.manage') ? `<button class="btn sm" data-cancel="${r.id}">撤销</button>` : '') },
  ], ags.items, { empty: '暂无代扣协议' })}</div></div>
      <div class="card"><div class="hd"><h3>代扣批次</h3></div><div class="bd tight">${table([
    { title: '批次号', key: 'batch_no' }, { title: '业务', key: 'biz_label' },
    { title: '户数', cls: 'num', render: (r) => `${r.ok_count} / ${r.count}` },
    { title: '金额(元)', cls: 'num', render: (r) => money(r.total) },
    { title: '手续费', cls: 'num', render: (r) => money(r.fee) },
    { title: '日期', key: 'business_date' },
    { title: '', cls: 'right', render: (r) => `<button class="btn sm" data-batch="${r.id}">明细</button>` },
  ], batches.items, { empty: '暂无代扣批次' })}</div></div>
    </div>`;
  host.querySelectorAll('[data-cancel]').forEach((b) => { b.onclick = async () => {
    try { await api('/debit/agreements/' + b.dataset.cancel + '/cancel', { method: 'POST', body: {} }); toast('协议已撤销'); render(); }
    catch (e) { toast(e.message, 'err'); }
  }; });
  host.querySelectorAll('[data-batch]').forEach((b) => { b.onclick = () => openDebitBatch(b.dataset.batch); });
}

function debitAgreementModal() {
  openModal('签约代扣协议', `
    <div class="form-grid">
      <div class="field"><label>业务类型</label><select id="dBiz">
        <option value="WATER">水费</option><option value="ELEC">电费</option><option value="TEL">话费</option>
        <option value="TUITION">学费</option><option value="OTHER">其他</option></select></div>
      <div class="field"><label>每期扣款金额（元） <span class="req">*</span></label><input id="dAmt" type="number" value="30"></div>
      <div class="field full"><label>委托扣款账户 <span class="req">*</span></label><div id="dPick"></div></div>
      <div class="field full"><label>收费单位名称 <span class="req">*</span></label><input id="dPayee" placeholder="如：西安市自来水公司"></div>
    </div>`, '<button class="btn" data-close>取消</button><button class="btn primary" id="dOk">签约</button>', async (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    await accountPicker($('#dPick', host), null, null);
    $('#dOk', host).onclick = async () => {
      const a = S.pickAccount;
      if (!a) return toast('请先选择扣款账户', 'warn');
      try {
        const r = await api('/debit/agreements', { method: 'POST', body: {
          account_id: a.id, biz_type: $('#dBiz', host).value, amount: $('#dAmt', host).value,
          payee_name: $('#dPayee', host).value } });
        toast('协议 ' + r.agreement_no + ' 已生效'); close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

function debitRunModal() {
  openModal('批量代扣', `<div class="form-grid"><div class="field full"><label>业务类型</label><select id="rBiz">
    <option value="WATER">水费</option><option value="ELEC">电费</option><option value="TEL">话费</option>
    <option value="TUITION">学费</option><option value="OTHER">其他</option></select></div></div>
    <div class="alert info small mt14">系统按协议逐户扣款，余额不足或账户异常的记为失败并保留原因；每笔收取代扣手续费。</div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="rOk">执行代扣</button>', (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    $('#rOk', host).onclick = async () => {
      try {
        const r = await api('/debit/run', { method: 'POST', body: { biz_type: $('#rBiz', host).value } });
        toast(`代扣完成：成功 ${r.ok_count} / 共 ${r.count} 户`); close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function openDebitBatch(id) {
  const d = await api('/debit/batches/' + id);
  openModal('代扣批次 ' + d.batch_no, `<dl class="kv"><dt>业务</dt><dd>${esc(d.biz_label)}</dd>
    <dt>成功 / 总户数</dt><dd>${d.ok_count} / ${d.count}</dd><dt>金额</dt><dd>${money(d.total)} 元</dd></dl>
    <div class="mt14">${table([
    { title: '协议号', key: 'agreement_no' }, { title: '账号', key: 'account_no' },
    { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) },
    { title: '结果', render: (r) => tag(r.status === 'OK' ? 'ok' : 'bad', r.status === 'OK' ? '成功' : '失败') },
    { title: '原因', render: (r) => esc(r.reason || '—') },
  ], d.items, { empty: '无明细' })}</div>`, '<button class="btn" data-close>关闭</button>', (h, c) => {
    h.querySelector('[data-close]').onclick = c;
  });
}

/* ---------------------------------------------------------------- 教学组织（v1.3） */
PAGES.classroom = async (view) => {
  const tabs = [];
  if (canPerm('class.manage') || canPerm('score')) tabs.push(['cls', '班级与考勤']);
  if (canPerm('quiz.view') || canPerm('quiz.manage')) tabs.push(['quiz', '题库与测验']);
  if (canPerm('contest.view') || canPerm('contest.manage')) tabs.push(['contest', '竞赛与排行']);
  if (canPerm('score')) tabs.push(['ana', '成绩与补考']);
  let tab = (S._classTab && tabs.some(([k]) => k === S._classTab))
    ? S._classTab
    : (tabs.length ? tabs[0][0] : 'quiz');
  view.innerHTML = `
    <div class="page-head"><div><h1>班级考勤 · 测验 · 竞赛与成绩</h1>
      <div class="sub">按下方选项卡依次完成：班级与学生导入、考勤登记、题库组卷与在线测验、竞赛排行，以及成绩与补考查询。</div></div>
      <div class="flex" id="cActions"></div></div>
    <div class="card"><div class="hd" style="gap:8px" id="cTabs"></div><div class="bd" id="cBody"></div></div>`;
  const paintTabs = () => {
    $('#cTabs').innerHTML = tabs.map(([k, l]) => `<button class="btn ${k === tab ? 'primary' : ''}" data-tab="${k}">${l}</button>`).join('');
    view.querySelectorAll('#cTabs [data-tab]').forEach((b) => { b.onclick = () => { tab = b.dataset.tab; S._classTab = tab; paintTabs(); paint(); }; });
  };
  const paint = async () => {
    const host = $('#cBody');
    $('#cActions').innerHTML = '';
    host.innerHTML = '<div class="loading">加载中…</div>';
    try {
      if (tab === 'cls') await paintClass(host);
      else if (tab === 'quiz') await paintQuiz(host);
      else if (tab === 'contest') await paintContest(host);
      else await paintScore(host);
    } catch (e) { host.innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; }
  };
  paintTabs();
  paint();
};

async function paintClass(host) {
  const list = await api('/class/list');
  const cid = S._cid || (list.items[0] && list.items[0].id);
  S._cid = cid;
  $('#cActions').innerHTML = canPerm('class.manage') ? '<button class="btn primary" id="btnClass">＋ 新建班级</button>' : '';
  if ($('#btnClass')) $('#btnClass').onclick = () => openModal('新建班级', `
    <div class="form-grid"><div class="field"><label>班级名称 <span class="req">*</span></label><input id="cName" placeholder="如：金融2203班"></div>
    <div class="field"><label>班级编码</label><input id="cCode" placeholder="留空自动生成"></div>
    <div class="field full"><label>学期</label><input id="cTerm" value="2026-2027-1"></div></div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="ccOk">创建</button>', (h2, c2) => {
    h2.querySelectorAll('[data-close]').forEach((x) => x.onclick = c2);
    $('#ccOk', h2).onclick = async () => {
      try { await api('/class/create', { method: 'POST', body: { name: $('#cName', h2).value, code: $('#cCode', h2).value, term: $('#cTerm', h2).value } }); toast('班级已创建'); c2(); render(); }
      catch (e) { toast(e.message, 'err'); }
    };
  });
  if (!cid) { host.innerHTML = '<div class="alert info small">暂无班级，请先新建班级。</div>'; return; }
  const [detail, att, sum] = await Promise.all([
    api('/class/' + cid), api('/class/' + cid + '/attendance'), api('/class/' + cid + '/attendance/summary')]);
  host.innerHTML = `
    <div class="flex" style="gap:8px;flex-wrap:wrap">
      ${list.items.map((c) => `<button class="btn ${c.id === cid ? 'primary' : ''}" data-cid="${c.id}">${esc(c.name)}（${c.student_count}人）</button>`).join('')}
    </div>
    <div class="grid cols-4 mt14">
      <div class="card stat"><div class="label">班级</div><div class="value" style="font-size:16px">${esc(detail.class.name)}</div><div class="small muted">${esc(detail.class.code)} · ${esc(detail.class.term || '')}</div></div>
      <div class="card stat"><div class="label">学生数</div><div class="value">${detail.items.length}<small>人</small></div></div>
      <div class="card stat"><div class="label">今日出勤</div><div class="value">${att.stat.PRESENT}<small>人</small></div><div class="small muted">迟到 ${att.stat.LATE} / 请假 ${att.stat.LEAVE} / 缺勤 ${att.stat.ABSENT}</div></div>
      <div class="card stat accent"><div class="label">考勤日期</div><div class="value" style="font-size:16px">${esc(att.date)}</div></div>
    </div>
    <div class="card mt14"><div class="hd"><h3>学生名单与考勤</h3><span class="spacer"></span>
      ${canPerm('attendance.manage') ? '<button class="btn sm" id="btnAtt">登记考勤</button>' : ''}
      ${canPerm('class.manage') ? '<button class="btn sm" id="btnImp">批量导入学生</button>' : ''}</div>
    <div class="bd tight">${table([
    { title: '学号/账号', key: 'username' }, { title: '姓名', key: 'real_name' },
    { title: '柜员号', render: (r) => esc(r.teller_no || '—') },
    { title: '今日考勤', key: 'status_label' },
    { title: '', cls: 'right', render: (r) => (canPerm('class.manage') ? `<button class="btn sm" data-del="${r.id}">移出</button>` : '') },
  ], att.items, { empty: '班级还没有学生，点击右上角批量导入' })}</div></div>
    <div class="card mt14"><div class="hd"><h3>出勤统计</h3></div><div class="bd tight">${table([
    { title: '学生', key: 'real_name' }, { title: '出勤', cls: 'num', key: 'present' },
    { title: '迟到', cls: 'num', key: 'late' }, { title: '请假', cls: 'num', key: 'leave_n' },
    { title: '缺勤', cls: 'num', key: 'absent' }, { title: '出勤率', cls: 'num', render: (r) => (r.rate == null ? '—' : r.rate + '%') },
  ], sum.items, { empty: '暂无考勤记录' })}</div></div>`;
  host.querySelectorAll('[data-cid]').forEach((b) => { b.onclick = () => { S._cid = Number(b.dataset.cid); render(); }; });
  host.querySelectorAll('[data-del]').forEach((b) => { b.onclick = async () => {
    if (!await confirmDanger({ title: '将学生移出班级？', okText: '确认移出', icon: '👥', text: '移出后该学生不再属于本班级、不再接收本班任务与测验；学生账号和已有成绩记录仍保留，可重新导入或加回。' })) return;
    try { await api(`/class/${cid}/remove/${b.dataset.del}`, { method: 'POST', body: {} }); toast('已移出班级'); render(); }
    catch (e) { toast(e.message, 'err'); }
  }; });
  if ($('#btnImp')) $('#btnImp').onclick = () => openModal('批量导入学生', `
    <div class="alert info small">每行一名学生，格式“学号,姓名”，例如 stu0001,张三；新账号初始密码 Bank@123。</div>
    <div class="field mt14"><label>导入名单</label><textarea id="impRows" rows="8" placeholder="stu0001,张三&#10;stu0002,李四"></textarea></div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="impOk">开始导入</button>', (h2, c2) => {
    h2.querySelectorAll('[data-close]').forEach((x) => x.onclick = c2);
    $('#impOk', h2).onclick = async () => {
      try {
        const r = await api('/class/' + cid + '/import', { method: 'POST', body: { rows: $('#impRows', h2).value } });
        const bad = r.results.filter((x) => !x.ok).map((x) => '第' + x.row + '行：' + x.message).join('；');
        toast(`导入 ${r.added} / ${r.total} 人` + (bad ? '（' + bad + '）' : ''));
        c2(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
  if ($('#btnAtt')) $('#btnAtt').onclick = () => {
    const opts = [['PRESENT', '出勤'], ['LATE', '迟到'], ['LEAVE', '请假'], ['ABSENT', '缺勤']];
    openModal('登记考勤 ' + att.date, `<div class="form-grid">${att.items.map((s) => `
      <div class="field"><label>${esc(s.real_name)}（${esc(s.username)}）</label>
        <select data-stu="${s.id}">${opts.map(([k, l]) => `<option value="${k}" ${(s.st || 'PRESENT') === k ? 'selected' : ''}>${l}</option>`).join('')}</select></div>`).join('')}</div>`,
    '<button class="btn" data-close>取消</button><button class="btn primary" id="attOk">保存考勤</button>', (h2, c2) => {
      h2.querySelectorAll('[data-close]').forEach((x) => x.onclick = c2);
      $('#attOk', h2).onclick = async () => {
        try {
          const entries = Array.from(h2.querySelectorAll('[data-stu]')).map((sel) => ({ student_id: Number(sel.dataset.stu), status: sel.value }));
          await api('/class/' + cid + '/attendance', { method: 'POST', body: { date: att.date, entries } });
          toast('考勤已保存'); c2(); render();
        } catch (e) { toast(e.message, 'err'); }
      };
    });
  };
}

async function paintQuiz(host) {
  const mine = await api('/quiz/mine');
  const teacher = canPerm('quiz.manage');
  $('#cActions').innerHTML = teacher ? '<button class="btn" id="btnQ">＋ 新增题目</button><button class="btn primary" id="btnQuiz">＋ 组卷发布</button><button class="btn" id="btnV24Imp">📥 Excel/CSV题库</button><button class="btn" id="btnV24Paper">📄 整卷/线下考试</button><button class="btn" id="btnV24Grade">✍ 主观题批阅</button>' : '';
  if ($('#btnQ')) $('#btnQ').onclick = () => openModal('新增题目', `
    <div class="form-grid">
      <div class="field"><label>题型</label><select id="qType" onchange="var a=document.getElementById('qAns'),o=document.getElementById('qOpts');var v=this.value;var ph={ORDER:'正确先后顺序字母串，如 BACD',MULTI:'如 ABC',JUDGE:'T 或 F',FILL:'填空题标准答案（多个等价答案可用 | 分隔）',ESSAY:'参考答案要点（可留空，教师按要点批阅）',ENTRY:'参考分录/答案（可留空）',SINGLE:'如 B'};if(a)a.placeholder=ph[v]||'如 B';if(o)o.placeholder=(v==='ESSAY'||v==='ENTRY'||v==='FILL')?'该题型无需选项，留空即可':'A选项,B选项,C选项,D选项';"><option value="SINGLE">单选题</option><option value="MULTI">多选题</option><option value="JUDGE">判断题</option><option value="ORDER">排序题（流程先后）</option><option value="FILL">填空题（自动判分）</option><option value="ESSAY">简答题（教师批阅）</option><option value="ENTRY">分录/案例题（教师批阅）</option></select></div>
      <div class="field"><label>分值</label><input id="qScore" type="number" value="5"></div>
      <div class="field"><label>难度</label><select id="qDiff"><option value="NORMAL">中等</option><option value="EASY">简单</option><option value="HARD">较难</option></select></div>
      <div class="field full"><label>题干 <span class="req">*</span></label><textarea id="qStem" rows="3"></textarea></div>
      <div class="field full"><label>选项（英文逗号分隔；判断填 正确,错误；排序按任意初始顺序；填空/简答/分录留空）</label><input id="qOpts" placeholder="A选项,B选项,C选项,D选项"></div>
      <div class="field full"><label>标准答案 / 参考答案（单选 B、多选 ABC、判断 T、排序 BACD、填空填答案；简答与分录可填参考要点或留空）</label><input id="qAns" placeholder="客观题必填；主观题可留空，由教师批阅给分"></div>
      <div class="field full"><label>答案解析（可选，考后向学生公布）</label><textarea id="qAnalysis" rows="2" placeholder="解题依据、易错点、制度出处…"></textarea></div>
      <div class="field full"><label>标签 / 知识点</label><input id="qTag" placeholder="结算 / 存款 / 内控"></div>
    </div>`, '<button class="btn" data-close>取消</button><button class="btn primary" id="qOk">保存</button>', (h2, c2) => {
    h2.querySelectorAll('[data-close]').forEach((x) => x.onclick = c2);
    $('#qOk', h2).onclick = async () => {
      try {
        await api('/quiz/questions', { method: 'POST', body: {
          type: $('#qType', h2).value, score: $('#qScore', h2).value, stem: $('#qStem', h2).value,
          options: $('#qOpts', h2).value.split(',').map((x) => x.trim()).filter(Boolean),
          answer: $('#qAns', h2).value, tags: $('#qTag', h2).value,
          difficulty: $('#qDiff', h2).value, analysis: $('#qAnalysis', h2).value } });
        toast('题目已保存'); c2(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
  if ($('#btnQuiz')) $('#btnQuiz').onclick = async () => {
    const [qs, cls] = await Promise.all([api('/quiz/questions?size=1000'), api('/class/list')]);
    const allQ = qs.items || [];
    const selected = new Set();
    let kw = '', ftype = '', ftag = '';
    const typeLabel = { SINGLE: '单选题', MULTI: '多选题', JUDGE: '判断题', ORDER: '排序题', FILL: '填空题', ESSAY: '简答题', ENTRY: '分录/案例题' };
    const qTags = (q) => String(q.tags || q.tag || '');
    const filtered = () => allQ.filter((q) => {
      if (ftype && q.type !== ftype) return false;
      if (ftag && !qTags(q).includes(ftag)) return false;
      if (kw) {
        const hay = ((q.code || '') + ' ' + (q.stem || '') + ' ' + qTags(q)).toLowerCase();
        if (!hay.includes(kw.toLowerCase())) return false;
      }
      return true;
    });
    openModal(`组卷发布测验（题库共 ${allQ.length} 题，可搜索 / 筛选 / 随机抽题）`, `
      <div class="form-grid">
        <div class="field"><label>测验名称 <span class="req">*</span></label><input id="zTitle" placeholder="如：柜面上岗综合测"></div>
        <div class="field"><label>限时（分钟）</label><input id="zMin" type="number" value="30"></div>
        <div class="field full"><label>面向班级</label><select id="zCls">${cls.items.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join('')}</select></div>
      </div>
      <div class="flex" style="gap:8px;flex-wrap:wrap;margin:6px 0;align-items:center">
        <input id="zKw" placeholder="搜索题干 / 题号 / 标签" style="min-width:200px">
        <select id="zType"><option value="">全部题型</option><option value="SINGLE">单选题</option><option value="MULTI">多选题</option><option value="JUDGE">判断题</option><option value="ORDER">排序题</option><option value="FILL">填空题</option><option value="ESSAY">简答题</option><option value="ENTRY">分录/案例题</option></select>
        <input id="zTag" placeholder="标签，如 存款" style="width:130px">
        <button class="btn sm" id="zSelAll" type="button">全选当前筛选</button>
        <button class="btn sm" id="zClr" type="button">清空已选</button>
        <span class="spacer"></span>
        <select id="zRndType"><option value="">随机·全部题型</option><option value="SINGLE">随机·单选</option><option value="MULTI">随机·多选</option><option value="JUDGE">随机·判断</option><option value="ORDER">随机·排序</option><option value="FILL">随机·填空</option><option value="ESSAY">随机·简答</option><option value="ENTRY">随机·分录案例</option></select>
        <input id="zRndN" type="number" value="10" min="1" style="width:64px" title="随机抽题数量">
        <button class="btn sm primary" id="zRnd" type="button">随机抽题加入</button>
      </div>
      <div class="small muted" id="zCount" style="margin-bottom:6px"></div>
      <div id="zList" style="max-height:260px;overflow:auto;border:1px solid #e5e7eb;border-radius:8px;padding:8px"></div>`,
      '<button class="btn" data-close>取消</button><button class="btn primary" id="zOk">发布测验</button>', (h2, c2) => {
      h2.querySelectorAll('[data-close]').forEach((x) => x.onclick = c2);
      const listEl = $('#zList', h2), countEl = $('#zCount', h2);
      const draw = () => {
        const rows = filtered();
        countEl.textContent = `当前筛选 ${rows.length} 题 · 已选 ${selected.size} 题（切换筛选不会丢失已选）`;
        listEl.innerHTML = rows.length ? rows.map((q) => `
          <label class="small" style="display:block;padding:5px 2px;border-bottom:1px dashed #eee">
            <input type="checkbox" data-q="${q.id}" style="width:auto" ${selected.has(q.id) ? 'checked' : ''}>
            <b>${esc(q.code || '')}</b> ${esc((q.stem || '').slice(0, 46))}
            <span class="tag">${esc(q.type_label || typeLabel[q.type] || q.type || '')}</span>
            ${qTags(q) ? `<span class="muted">${esc(qTags(q))}</span>` : ''}
          </label>`).join('') : '<div class="empty">没有符合条件的题目，可换关键词或清空筛选。</div>';
        listEl.querySelectorAll('[data-q]').forEach((cb) => {
          cb.onchange = () => { const id = Number(cb.dataset.q); if (cb.checked) selected.add(id); else selected.delete(id); draw(); };
        });
      };
      $('#zKw', h2).oninput = (e) => { kw = e.target.value.trim(); draw(); };
      $('#zType', h2).onchange = (e) => { ftype = e.target.value; draw(); };
      $('#zTag', h2).oninput = (e) => { ftag = e.target.value.trim(); draw(); };
      $('#zSelAll', h2).onclick = () => { filtered().forEach((q) => selected.add(q.id)); draw(); };
      $('#zClr', h2).onclick = () => { selected.clear(); draw(); };
      $('#zRnd', h2).onclick = () => {
        const rt = $('#zRndType', h2).value;
        const n = Math.max(1, Number($('#zRndN', h2).value || 10));
        const pool = allQ.filter((q) => (!rt || q.type === rt) && !selected.has(q.id));
        for (let i = pool.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [pool[i], pool[j]] = [pool[j], pool[i]]; }
        const picked = pool.slice(0, n);
        picked.forEach((q) => selected.add(q.id));
        toast(`已随机加入 ${picked.length} 题，当前共选 ${selected.size} 题`);
        draw();
      };
      $('#zOk', h2).onclick = async () => {
        const ids = Array.from(selected);
        if (!ids.length) return toast('请至少选择一道题（可搜索勾选或随机抽题）', 'warn');
        const title = $('#zTitle', h2).value.trim();
        if (!title) return toast('请填写测验名称', 'warn');
        try {
          await api('/quiz/create', { method: 'POST', body: { title, duration_min: $('#zMin', h2).value,
            class_id: Number($('#zCls', h2).value), question_ids: ids } });
          toast('测验已发布到班级，学生可在“班级测验与竞赛”作答'); c2(); render();
        } catch (e) { toast(e.message, 'err'); }
      };
      draw();
    });
  };
  if ($('#btnV24Imp')) $('#btnV24Imp').onclick = () => v24OpenImport();
  if ($('#btnV24Paper')) $('#btnV24Paper').onclick = () => v24OpenPaperExam();
  if ($('#btnV24Grade')) $('#btnV24Grade').onclick = () => v24OpenGrading();
  host.innerHTML = `<div class="alert info small">学生端在此参加测验，提交后客观题自动判分；简答/分录题由教师在“主观题批阅”给分；支持 Excel/CSV 批量导题、整卷上传存档与线下考试录分；不及格由教师在“成绩与补考”页开放补考。</div>
    <div class="card mt14"><div class="hd"><h3>已发布测验</h3></div><div class="bd tight">${table([
    { title: '编号', key: 'code' }, { title: '名称', key: 'title' },
    { title: '班级', render: (r) => esc(r.class_name || '全部') },
    { title: '题目数', cls: 'num', key: 'qcount' },
    { title: '限时', cls: 'num', render: (r) => (r.duration_min || '—') + ' 分钟' },
    { title: teacher ? '答卷情况' : '我的成绩', cls: 'num', render: (r) => (teacher
      ? `${r.submitted || 0} / ${r.attempts || 0} 份已交`
      : (r.my_status === 'SUBMITTED' ? `${r.my_score}/${r.my_total}（${r.percent}%）` : (r.my_status === 'MAKEUP' ? '待补考' : (r.my_status === 'DOING' ? '作答中' : '未作答')))) },
    { title: '', cls: 'right', render: (r) => ((teacher || r.my_status === 'SUBMITTED') ? (teacher ? `<button class="btn sm" data-res2="${r.id}">成绩</button>` : '') : `<button class="btn sm primary" data-quiz="${r.id}">开始答题</button>`) },
  ], mine.items, { empty: '暂无已发布测验' })}</div></div>`;
  host.querySelectorAll('[data-quiz]').forEach((b) => { b.onclick = () => startQuiz(b.dataset.quiz); });
  host.querySelectorAll('[data-res2]').forEach((b) => { b.onclick = async () => {
    const d = await api('/quiz/' + b.dataset.res2 + '/results');
    openModal('成绩 · ' + d.quiz.title, table([
      { title: '学生', key: 'real_name' }, { title: '账号', key: 'username' },
      { title: '得分', cls: 'num', render: (r) => `${r.score}/${r.total}` },
      { title: '百分比', cls: 'num', render: (r) => r.percent + '%' },
    ], d.items, { empty: '暂无答卷' }), '<button class="btn" data-close>关闭</button>', (h, c) => { h.querySelector('[data-close]').onclick = c; });
  }; });
}

// ================= v2.4 题库导入 / 整卷考试 / 主观题批阅 =================
function v24ReadFileB64(file) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => resolve(String(fr.result || '').split(',')[1] || '');
    fr.onerror = reject;
    fr.readAsDataURL(file);
  });
}
function v24Size(n) {
  n = Number(n || 0);
  if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
  if (n >= 1024) return (n / 1024).toFixed(1) + ' KB';
  return n + ' B';
}

async function v24OpenImport() {
  openModal('题库批量导入（Excel .xlsx / CSV）', `
    <div class="alert info small">推荐先下载标准模板对照表头：<a href="/api/v17/quiz/template.csv" target="_blank" rel="noopener">点此下载 CSV 模板</a>。Excel 请按相同列：题型、题干、选项、答案、分值、标签（可另加“难度、解析”列）；选项之间用 | 分隔，判断题答案可写 对/错 或 T/F。</div>
    <div class="field mt14"><label>选择题库文件（.xlsx / .csv / .txt，≤25MB）</label><input type="file" id="v24ImpFile" accept=".xlsx,.csv,.txt"></div>
    <div id="v24ImpPrev" class="small muted mt8">尚未选择文件</div>
    <div id="v24ImpResult" class="mt10"></div>`,
  '<button class="btn" data-close>关闭</button><button class="btn primary" id="v24ImpOk" disabled>解析并导入</button>', (h, c) => {
    h.querySelectorAll('[data-close]').forEach((b) => (b.onclick = c));
    let rows = null;
    const fileEl = $('#v24ImpFile', h), prev = $('#v24ImpPrev', h), ok = $('#v24ImpOk', h), res = $('#v24ImpResult', h);
    fileEl.onchange = async () => {
      const f = fileEl.files[0];
      if (!f) return;
      rows = null; ok.disabled = true;
      prev.textContent = '正在解析 ' + f.name + ' …';
      try {
        const b64 = await v24ReadFileB64(f);
        const r = await api('/v24/quiz/parse-file', { method: 'POST', body: { filename: f.name, content_b64: b64 } });
        rows = r.rows;
        prev.innerHTML = `已解析 <b>${r.count}</b> 道题（${esc(r.format)}）。前 3 题预览：` +
          rows.slice(0, 3).map((x) => `<div class="small" style="margin-top:4px">· [${esc(x.type || '')}] ${esc((x.stem || '').slice(0, 60))} ｜ 答案：${esc(x.answer || '（主观题/空）')}</div>`).join('');
        ok.disabled = false;
      } catch (e) { prev.innerHTML = '<span class="bad">解析失败：' + esc(e.message) + '</span>'; }
    };
    ok.onclick = async () => {
      if (!rows || !rows.length) return;
      ok.disabled = true; ok.textContent = '导入中…';
      try {
        const r = await api('/v17/quiz/questions/import', { method: 'POST', body: { rows } });
        res.innerHTML = `<div class="alert ${r.error_count ? 'warn' : 'ok'} small">导入完成：新增 <b>${r.added}</b> 题，跳过重复 ${r.skipped} 题，错误 ${r.error_count} 题。` +
          ((r.errors && r.errors.length) ? '<ul style="margin:6px 0 0 18px">' + r.errors.slice(0, 20).map((e) => `<li>第 ${e.row} 行：${esc(e.msg)}</li>`).join('') + '</ul>' : '') + '</div>';
        toast(`新增 ${r.added} 题，错误 ${r.error_count}`);
        ok.textContent = '完成';
        setTimeout(() => { c(); render(); }, 1300);
      } catch (e) {
        res.innerHTML = '<div class="alert bad small">' + esc(e.message) + '</div>';
        ok.disabled = false; ok.textContent = '解析并导入';
      }
    };
  });
}

async function v24OpenPaperExam() {
  const [cls, exams, papers] = await Promise.all([
    api('/class/list'), api('/quiz/list'), api('/v24/exam/paper/list')]);
  const clsOpts = () => cls.items.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join('');
  const examOpts = exams.items.map((x) => `<option value="${x.id}">${esc(x.title)}（${esc(x.code)}）</option>`).join('');
  const paperRows = papers.items || [];
  openModal('整卷上传 · 线下考试 · 成绩录入', `
  <div class="flex" style="gap:8px;flex-wrap:wrap">
    <button type="button" class="btn primary sm" id="v24TabUp">① 上传整卷并建考试</button>
    <button type="button" class="btn sm" id="v24TabScore">② 线下考试成绩录入</button>
    <button type="button" class="btn sm" id="v24TabFiles">③ 试卷文件库（${paperRows.length}）</button>
  </div>
  <div id="v24PaneUp" class="mt14">
    <div class="alert info small">适用于笔试/上机考后存档：把 Word/PDF/图片版整卷上传留档，并建立一场“上传卷/线下考试”；学生成绩在第②页录入，自动进入成绩册与综合排行。需要学生在线作答的题目请用“＋ 组卷发布”。</div>
    <div class="form-grid mt10">
      <div class="field full"><label>考试名称 <span class="req">*</span></label><input id="pTitle" placeholder="如：2026秋柜面业务期末笔试（A卷）"></div>
      <div class="field"><label>考试方式</label><select id="pMode"><option value="UPLOADED">上传整卷（先传文件再建档）</option><option value="OFFLINE">线下考试（无电子卷，仅录成绩）</option></select></div>
      <div class="field"><label>面向班级</label><select id="pCls">${clsOpts()}</select></div>
      <div class="field"><label>及格线(%)</label><input id="pPass" type="number" value="60"></div>
      <div class="field"><label>时长(分钟)</label><input id="pMin" type="number" value="90"></div>
      <div class="field full" id="pFileWrap"><label>整卷文件（Word/PDF/Excel/PPT/图片/压缩包/TXT，≤25MB）</label><input type="file" id="pFile" accept=".doc,.docx,.pdf,.xls,.xlsx,.ppt,.pptx,.jpg,.jpeg,.png,.gif,.zip,.rar,.txt,.csv"><div class="small muted mt4">文件保存在本机 data/uploads/exam_papers，可在第③页下载；不会自动解析成在线题目。</div></div>
    </div>
    <div class="mt10"><button class="btn primary" id="pCreate">创建考试</button> <span id="pMsg" class="small"></span></div>
  </div>
  <div id="v24PaneScore" class="mt14" style="display:none">
    <div class="form-grid">
      <div class="field full"><label>选择考试 <span class="req">*</span></label><select id="sExam">${examOpts || '<option value="">暂无考试，请先在①创建</option>'}</select></div>
      <div class="field"><label>班级（筛选学生）</label><select id="sCls">${clsOpts()}</select></div>
      <div class="field"><label>学生 <span class="req">*</span></label><select id="sStu"></select></div>
      <div class="field"><label>得分 <span class="req">*</span></label><input id="sScore" type="number" step="0.5" min="0"></div>
      <div class="field"><label>满分</label><input id="sTotal" type="number" value="100"></div>
    </div>
    <div class="mt10"><button class="btn primary" id="sSave">录入 / 更新成绩</button> <span class="small muted">同一学生同一考试重复录入会覆盖旧成绩；成绩自动进入成绩册与排行。</span></div>
  </div>
  <div id="v24PaneFiles" class="mt14" style="display:none">
    ${table([
      { title: '文件名', render: (r) => esc(r.original_name) + (r.quiz_id ? '' : ' <span class="tag">未关联考试</span>') },
      { title: '大小', cls: 'num', render: (r) => v24Size(r.size_bytes) },
      { title: '上传时间', key: 'created_at' },
      { title: '上传人', render: (r) => esc(r.uploader_name || '—') },
      { title: '操作', cls: 'right', render: (r) => `<a class="btn sm" href="/api/v24/exam/paper/${r.id}/download" target="_blank" rel="noopener">下载</a>` },
    ], paperRows, { empty: '还没有上传过整卷文件' })}
  </div>`,
  '<button class="btn" data-close>关闭</button>', (h, c) => {
    h.querySelectorAll('[data-close]').forEach((b) => (b.onclick = c));
    const panes = { UP: $('#v24PaneUp', h), SC: $('#v24PaneScore', h), FI: $('#v24PaneFiles', h) };
    const tabs = { UP: $('#v24TabUp', h), SC: $('#v24TabScore', h), FI: $('#v24TabFiles', h) };
    const show = (k) => {
      Object.entries(panes).forEach(([kk, el]) => { el.style.display = kk === k ? '' : 'none'; });
      Object.entries(tabs).forEach(([kk, b]) => b.classList.toggle('primary', kk === k));
    };
    tabs.UP.onclick = () => show('UP');
    tabs.SC.onclick = () => show('SC');
    tabs.FI.onclick = () => show('FI');
    $('#pMode', h).onchange = (e) => { $('#pFileWrap', h).style.display = e.target.value === 'UPLOADED' ? '' : 'none'; };
    const loadStu = async () => {
      const cid = $('#sCls', h).value;
      const sel = $('#sStu', h);
      if (!cid) { sel.innerHTML = '<option value="">请先选择班级</option>'; return; }
      try {
        const d = await api('/class/' + cid);
        sel.innerHTML = d.items.map((s) => `<option value="${s.id}">${esc(s.real_name)}（${esc(s.username)}）</option>`).join('') || '<option value="">该班暂无学生</option>';
      } catch (e) { sel.innerHTML = '<option value="">学生加载失败</option>'; }
    };
    $('#sCls', h).onchange = loadStu;
    loadStu();
    $('#pCreate', h).onclick = async () => {
      const title = $('#pTitle', h).value.trim();
      if (!title) return toast('请填写考试名称', 'warn');
      const mode = $('#pMode', h).value;
      const msg = $('#pMsg', h);
      try {
        let fid = null;
        const f = $('#pFile', h).files[0];
        if (mode === 'UPLOADED') {
          if (!f) return toast('请选择要上传的整卷文件，或改用“线下考试”方式', 'warn');
          msg.textContent = '正在上传文件…';
          const b64 = await v24ReadFileB64(f);
          const up = await api('/v24/exam/paper/upload', { method: 'POST', body: { filename: f.name, content_b64: b64, mime: f.type || '' } });
          fid = up.id;
        }
        msg.textContent = '正在创建考试…';
        await api('/v24/exam/create', { method: 'POST', body: {
          title, exam_mode: mode, class_id: Number($('#pCls', h).value) || null,
          pass_score: Number($('#pPass', h).value) || 60, duration_min: Number($('#pMin', h).value) || 90, paper_file_id: fid } });
        toast(mode === 'UPLOADED' ? '整卷已上传并建档，可到第②页录入成绩' : '线下考试已建档，可到第②页录入成绩');
        c(); render();
      } catch (e) { msg.textContent = ''; toast(e.message, 'err'); }
    };
    $('#sSave', h).onclick = async () => {
      const body = { quiz_id: Number($('#sExam', h).value), student_id: Number($('#sStu', h).value),
        score: Number($('#sScore', h).value), total: Number($('#sTotal', h).value) || 100 };
      if (!body.quiz_id) return toast('请选择考试', 'warn');
      if (!body.student_id) return toast('请选择学生（若列表为空，请先在“班级”页导入学生）', 'warn');
      if ($('#sScore', h).value === '') return toast('请填写得分', 'warn');
      try {
        await api('/v24/exam/offline-score', { method: 'POST', body });
        toast('成绩已录入'); $('#sScore', h).value = ''; render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function v24OpenGrading() {
  const r = await api('/v24/exam/pending');
  const rows = r.items || [];
  openModal('主观题批阅队列（简答 / 分录案例）', `
    <div class="alert info small">学生提交的简答、会计分录/案例题在此批阅给分；填空题与客观题已自动判分。全部主观题批完后整卷转为“终评”，及格且关联了实训任务的测验会自动回写任务步骤成绩。</div>
    <div id="gList" class="mt10">${rows.length ? table([
      { title: '学生', render: (x) => esc(x.real_name) + ' <span class="muted small">' + esc(x.username) + '</span>' },
      { title: '考试', key: 'title' },
      { title: '当前得分', cls: 'num', render: (x) => `${x.score || 0}/${x.total || 0}` },
      { title: '待批/主观', cls: 'num', render: (x) => `<b class="bad">${x.pending_left}</b> / ${x.subjective_total}` },
      { title: '提交时间', key: 'submitted_at' },
      { title: '操作', cls: 'right', render: (x) => `<button class="btn sm primary" data-grade="${x.attempt_id}">批阅</button>` },
    ], rows) : '<div class="empty">没有待批阅的主观题答卷 🎉</div>'}</div>`,
  '<button class="btn" data-close>关闭</button>', (h, c) => {
    h.querySelectorAll('[data-close]').forEach((b) => (b.onclick = c));
    h.querySelectorAll('[data-grade]').forEach((b) => { b.onclick = () => v24GradeAttempt(b.dataset.grade); });
  });
}

async function v24GradeAttempt(aid) {
  const d = await api('/v24/exam/attempt/' + aid + '/grading');
  const a = d.attempt;
  const typeCN = { SINGLE: '单选', MULTI: '多选', JUDGE: '判断', ORDER: '排序', FILL: '填空', ESSAY: '简答', ENTRY: '分录/案例' };
  openModal('批阅 · ' + a.real_name + ' · ' + a.title, `
    <div class="small muted">客观题与填空题已自动判分；请为下列简答/分录案例题打分（不超过该题满分）并可填写评语。</div>
    <div id="gaList" style="max-height:48vh;overflow:auto" class="mt8">
    ${d.items.map((q, idx) => {
      const subj = (q.type === 'ESSAY' || q.type === 'ENTRY');
      return `<div class="card" style="margin-bottom:8px"><div class="bd">
        <b>${idx + 1}. ${esc(q.stem)}</b> <span class="tag">${typeCN[q.type] || q.type}</span> <span class="muted small">满分 ${q.question_score} 分</span>
        <div class="small mt4"><b>学生作答：</b><div style="white-space:pre-wrap;background:#f8fafc;border:1px solid #eee;border-radius:6px;padding:6px;margin-top:2px">${esc(q.student_answer || '（未作答）')}</div></div>
        ${q.standard_answer ? `<div class="small mt4"><b>参考答案：</b><span style="white-space:pre-wrap">${esc(q.standard_answer)}</span></div>` : ''}
        ${subj ? `<div class="flex mt8" style="gap:8px;align-items:center;flex-wrap:wrap">
          <label class="small">得分 <input type="number" min="0" max="${q.question_score}" step="0.5" data-gscore="${q.answer_id}" value="${q.grade_status === 'GRADED' ? q.score : ''}" style="width:96px"></label>
          <input data-gcomment="${q.answer_id}" placeholder="教师评语（可选）" value="${esc(q.teacher_comment || '')}" style="flex:1;min-width:200px">
          <span class="small muted">/ ${q.question_score} 分</span></div>`
          : `<div class="small mt4">自动判分：<b>${q.score}</b> 分 ${q.correct ? '<span class="tag">正确</span>' : '<span class="tag warn">错误</span>'}</div>`}
      </div></div>`;
    }).join('')}
    </div>
    <div class="mt10"><button class="btn primary" id="gaSave">保存全部主观题评分</button> <span id="gaMsg" class="small"></span></div>`,
  '<button class="btn" data-close>关闭</button>', (h, c) => {
    h.querySelectorAll('[data-close]').forEach((b) => (b.onclick = c));
    $('#gaSave', h).onclick = async () => {
      const inputs = Array.from(h.querySelectorAll('[data-gscore]'));
      const todo = inputs.filter((inp) => inp.value !== '');
      if (!todo.length) return toast('请至少为一道主观题填写得分', 'warn');
      const btn = $('#gaSave', h);
      btn.disabled = true; btn.textContent = '保存中…';
      try {
        let saved = 0;
        for (const inp of todo) {
          const ansId = inp.dataset.gscore;
          const cmtEl = h.querySelector(`[data-gcomment="${ansId}"]`);
          await api('/v24/exam/answer/' + ansId + '/grade', {
            method: 'POST', body: { score: Number(inp.value), teacher_comment: cmtEl ? cmtEl.value : '' } });
          saved++;
        }
        $('#gaMsg', h).innerHTML = `<span class="ok">已保存 ${saved} 题，正在刷新批阅队列…</span>`;
        toast('批阅已保存');
        c();
        render();
        setTimeout(() => v24OpenGrading(), 350);
      } catch (e) {
        toast(e.message, 'err');
        btn.disabled = false; btn.textContent = '保存全部主观题评分';
      }
    };
  });
}

function qOpts(q) {
  const v = q && q.options_list;
  if (Array.isArray(v)) return v;
  if (typeof v === 'string' && v) { try { const p = JSON.parse(v); return Array.isArray(p) ? p : Object.values(p); } catch (e) { return v.split(','); } }
  if (v && typeof v === 'object') return Object.values(v);
  return [];
}

async function startQuiz(id) {
  const d = await api('/quiz/' + id + '/start');
  const typeCN = { SINGLE: '单选题', MULTI: '多选题', JUDGE: '判断题', ORDER: '排序题', FILL: '填空题', ESSAY: '简答题', ENTRY: '分录/案例题' };
  const inputs = d.items.map((q, i) => {
    if (q.type === 'ORDER') {
      const oopts = qOpts(q);
      return `<div class="card" style="margin-bottom:10px"><div class="bd"><b>${i + 1}. ${esc(q.stem)}</b>（排序题，${q.score} 分）
        <div class="small muted mt4">用右侧 ↑ ↓ 把下列各项排成正确的先后顺序：</div>
        <ol data-order-list="${q.id}" style="list-style:none;padding:0;margin:8px 0 0">
          ${oopts.map((o, k) => `<li data-opt="${String.fromCharCode(65 + k)}" style="display:flex;align-items:center;gap:8px;padding:6px 8px;margin:4px 0;border:1px solid var(--border,#ddd);border-radius:8px;background:#fafafa">
            <b style="min-width:20px">${String.fromCharCode(65 + k)}</b><span style="flex:1">${esc(o)}</span>
            <button type="button" class="btn sm" data-up title="上移">↑</button><button type="button" class="btn sm" data-down title="下移">↓</button></li>`).join('')}
        </ol></div></div>`;
    }
    if (q.type === 'FILL') {
      return `<div class="card" style="margin-bottom:10px"><div class="bd"><b>${i + 1}. ${esc(q.stem)}</b>（填空题，${q.score} 分）
        <div class="mt8"><input data-qq="${q.id}" type="text" style="width:100%" placeholder="请在此填写答案（多个空按题目顺序作答）"></div></div></div>`;
    }
    if (q.type === 'ESSAY' || q.type === 'ENTRY') {
      const ph = q.type === 'ENTRY' ? '请写出完整会计分录（借/贷科目、方向、金额）或案例分析过程…' : '请输入解答要点…';
      return `<div class="card" style="margin-bottom:10px;border-left:3px solid #2563eb"><div class="bd"><b>${i + 1}. ${esc(q.stem)}</b>（${typeCN[q.type]}，${q.score} 分，<span class="muted">教师批阅给分</span>）
        <div class="mt8"><textarea data-qq="${q.id}" rows="5" style="width:100%" placeholder="${ph}"></textarea></div></div></div>`;
    }
    if (q.type === 'JUDGE') {
      return `<div class="card" style="margin-bottom:10px"><div class="bd"><b>${i + 1}. ${esc(q.stem)}</b>（${q.score} 分）
        <div class="mt8"><select data-qq="${q.id}"><option value="">请选择</option><option value="T">正确</option><option value="F">错误</option></select></div></div></div>`;
    }
    if (q.type === 'MULTI') {
      return `<div class="card" style="margin-bottom:10px"><div class="bd"><b>${i + 1}. ${esc(q.stem)}</b>（多选，${q.score} 分）
        <div class="mt8">${qOpts(q).map((o, k) => `<label class="small" style="display:inline-block;margin-right:14px">
          <input type="checkbox" data-qq="${q.id}" data-opt="${String.fromCharCode(65 + k)}" style="width:auto"> ${String.fromCharCode(65 + k)}. ${esc(o)}</label>`).join('')}</div></div></div>`;
    }
    return `<div class="card" style="margin-bottom:10px"><div class="bd"><b>${i + 1}. ${esc(q.stem)}</b>（单选，${q.score} 分）
      <div class="mt8">${qOpts(q).map((o, k) => `<label class="small" style="display:block;padding:3px 0">
        <input type="radio" name="r${q.id}" data-qq="${q.id}" data-opt="${String.fromCharCode(65 + k)}" style="width:auto"> ${String.fromCharCode(65 + k)}. ${esc(o)}</label>`).join('')}</div></div></div>`;
  }).join('');
  const hasSubjective = d.items.some((q) => q.type === 'ESSAY' || q.type === 'ENTRY');
  openModal(`${d.quiz.title} · 答题`, `<div class="alert warn small">共 ${d.items.length} 题，满分 ${d.total_score} 分；客观题提交后自动判分，不能修改。${hasSubjective ? '本卷含简答/分录题，需教师批阅后公布最终成绩。' : ''}</div>
    <div class="mt14" style="max-height:420px;overflow:auto">${inputs}</div>`,
  '<button class="btn" data-close>稍后再答</button><button class="btn primary" id="qSub">提交答卷</button>', (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    host.querySelectorAll('[data-order-list]').forEach((ol) => {
      ol.querySelectorAll('[data-up]').forEach((b) => { b.onclick = () => { const li = b.closest('li'); if (li.previousElementSibling) ol.insertBefore(li, li.previousElementSibling); }; });
      ol.querySelectorAll('[data-down]').forEach((b) => { b.onclick = () => { const li = b.closest('li'); if (li.nextElementSibling) ol.insertBefore(li.nextElementSibling, li); }; });
    });
    $('#qSub', host).onclick = async () => {
      const answers = {};
      host.querySelectorAll('[data-qq]').forEach((el) => {
        const qid = el.dataset.qq;
        if (el.type === 'checkbox') {
          if (el.checked) answers[qid] = (answers[qid] || '') + el.dataset.opt;
        } else if (el.type === 'radio') {
          if (el.checked) answers[qid] = el.dataset.opt || el.value;
        } else if (el.tagName === 'SELECT') {
          if (el.value) answers[qid] = el.value;
        } else if (el.tagName === 'TEXTAREA' || el.type === 'text') {
          if (el.value && el.value.trim()) answers[qid] = el.value;
        }
      });
      host.querySelectorAll('[data-order-list]').forEach((ol) => {
        answers[ol.dataset.orderList] = Array.from(ol.querySelectorAll('li[data-opt]')).map((li) => li.dataset.opt).join('');
      });
      try {
        const r = await api('/quiz/attempt/' + d.attempt_id + '/submit', { method: 'POST', body: { answers } });
        if (r.pending) toast(`客观题已提交（暂得 ${r.score}/${r.total} 分）；简答/分录题待教师批阅，最终成绩稍后公布`, 'warn');
        else toast(`得分 ${r.score}/${r.total}（${r.percent}%）` + (r.passed ? '，已通过' : '，未通过'));
        close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function paintContest(host) {
  const [list, board] = await Promise.all([api('/contest/list'), api('/leaderboard')]);
  $('#cActions').innerHTML = canPerm('contest.manage') ? '<button class="btn primary" id="btnCt">＋ 创建竞赛</button>' : '';
  if ($('#btnCt')) $('#btnCt').onclick = () => openModal('创建竞赛', `
    <div class="form-grid"><div class="field"><label>竞赛名称 <span class="req">*</span></label><input id="ctTitle" placeholder="如：点钞与传票录入赛"></div>
    <div class="field"><label>模式</label><select id="ctMode"><option value="SPEED">速度赛</option><option value="ACCURACY">准确率赛</option><option value="MIXED">综合赛</option></select></div>
    <div class="field full"><label>面向班级</label><select id="ctCls"></select></div></div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="ctOk">创建并开赛</button>', async (h2, c2) => {
    h2.querySelectorAll('[data-close]').forEach((x) => x.onclick = c2);
    const cls = await api('/class/list');
    $('#ctCls', h2).innerHTML = cls.items.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join('');
    $('#ctOk', h2).onclick = async () => {
      try {
        await api('/contest/create', { method: 'POST', body: { title: $('#ctTitle', h2).value, mode: $('#ctMode', h2).value,
          class_id: Number($('#ctCls', h2).value) } });
        toast('竞赛已创建'); c2(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
  host.innerHTML = `<div class="grid cols-2">
    <div class="card"><div class="hd"><h3>竞赛列表</h3></div><div class="bd tight">${table([
    { title: '编号', key: 'code' }, { title: '名称', key: 'title' },
    { title: '模式', render: (r) => ({ SPEED: '速度赛', ACCURACY: '准确率赛', MIXED: '综合赛' }[r.mode] || r.mode) },
    { title: '参赛', cls: 'num', key: 'entries' },
    { title: '', cls: 'right', render: (r) => `<button class="btn sm" data-ct="${r.id}">排行榜</button>` },
  ], list.items, { empty: '暂无竞赛' })}</div></div>
    <div class="card"><div class="hd"><h3>综合排行榜</h3><span class="spacer"></span><span class="muted small">测验 + 任务 + 竞赛</span></div>
    <div class="bd tight">${table([
    { title: '名次', cls: 'num', key: 'rank' }, { title: '学生', key: 'real_name' },
    { title: '测验', cls: 'num', key: 'qz' }, { title: '任务', cls: 'num', key: 'sc' },
    { title: '竞赛', cls: 'num', key: 'ct' }, { title: '总分', cls: 'num', render: (r) => `<b>${r.total}</b>` },
  ], board.items, { empty: '暂无成绩数据' })}</div></div></div>`;
  host.querySelectorAll('[data-ct]').forEach((b) => { b.onclick = async () => {
    const d = await api('/contest/' + b.dataset.ct);
    openModal('竞赛排行榜 · ' + d.contest.title, table([
      { title: '名次', cls: 'num', key: 'rank' }, { title: '学生', key: 'real_name' },
      { title: '成绩', cls: 'num', key: 'score' }, { title: '提交时间', key: 'created_at' },
    ], d.items, { empty: '还没有参赛成绩' }), '<button class="btn" data-close>关闭</button>', (h2, c2) => {
      h2.querySelector('[data-close]').onclick = c2;
    });
  }; });
}

async function paintScore(host) {
  const [qlist, make] = await Promise.all([api('/quiz/list'), api('/makeup/list')]);
  host.innerHTML = `
    <div class="card"><div class="hd"><h3>测验成绩</h3></div><div class="bd tight">${table([
    { title: '编号', key: 'code' }, { title: '测验', key: 'title' }, { title: '班级', render: (r) => esc(r.class_name || '全部') },
    { title: '题数', cls: 'num', key: 'qcount' },
    { title: '', cls: 'right', render: (r) => `<button class="btn sm" data-res="${r.id}">成绩</button> <button class="btn sm" data-ans="${r.id}">答案</button>` },
  ], qlist.items, { empty: '暂无测验' })}</div></div>
    <div class="card mt14"><div class="hd"><h3>补考名单</h3><span class="spacer"></span><span class="muted small">及格线 ${make.pass_score} 分</span></div>
    <div class="bd tight">${table([
    { title: '学生', key: 'real_name' }, { title: '测验', key: 'title' },
    { title: '得分', cls: 'num', render: (r) => `${r.score}/${r.total}（${r.percent}%）` },
    { title: '提交时间', key: 'submitted_at' },
    { title: '', cls: 'right', render: (r) => `<button class="btn sm primary" data-mk="${r.quiz_id}:${r.username}">开放补考</button>` },
  ], make.items, { empty: '暂无不及格记录' })}</div></div>`;
  host.querySelectorAll('[data-res]').forEach((b) => { b.onclick = async () => {
    const d = await api('/quiz/' + b.dataset.res + '/results');
    openModal('成绩 · ' + d.quiz.title, table([
      { title: '学生', key: 'real_name' }, { title: '账号', key: 'username' },
      { title: '得分', cls: 'num', render: (r) => `${r.score}/${r.total}` },
      { title: '百分比', cls: 'num', render: (r) => r.percent + '%' },
      { title: '状态', render: (r) => tag(r.status === 'SUBMITTED' ? 'ok' : 'warn', r.status === 'SUBMITTED' ? '已提交' : '补考中') },
    ], d.items, { empty: '暂无答卷' }), '<button class="btn" data-close>关闭</button>', (h2, c2) => { h2.querySelector('[data-close]').onclick = c2; });
  }; });
  host.querySelectorAll('[data-ans]').forEach((b) => { b.onclick = async () => {
    const d = await api('/quiz/' + b.dataset.ans + '/answers');
    openModal('标准答案', table([
      { title: '题号', cls: 'num', key: 'seq' }, { title: '题型', key: 'type_label' },
      { title: '题干', render: (r) => esc(r.stem) }, { title: '答案', render: (r) => `<b>${esc(r.answer)}</b>` },
      { title: '分值', cls: 'num', key: 'score' },
    ], d.items, { empty: '暂无题目' }), '<button class="btn" data-close>关闭</button>', (h2, c2) => { h2.querySelector('[data-close]').onclick = c2; });
  }; });
  host.querySelectorAll('[data-mk]').forEach((b) => { b.onclick = async () => {
    const [qid, uname] = b.dataset.mk.split(':');
    try {
      const cls = await api('/class/list');
      let sid = null;
      for (const c of cls.items) {
        const d = await api('/class/' + c.id);
        const s = d.items.find((x) => x.username === uname);
        if (s) { sid = s.id; break; }
      }
      if (!sid) return toast('未找到该学生所在班级', 'warn');
      const r = await api(`/makeup/${qid}/allow/${sid}`, { method: 'POST', body: {} });
      toast(r.message); render();
    } catch (e) { toast(e.message, 'err'); }
  }; });
}

/* ---------------------------------------------------------------- 报表中心（v1.3） */
PAGES.reports = async (view) => {
  const tabs = [['turnover', '科目发生额表'], ['trial', '试算平衡表'], ['balance', '资产负债表'], ['income', '利润表']];
  let tab = 'turnover';
  let df = '';
  let dt = new Date().toISOString().slice(0, 10);
  view.innerHTML = `
    <div class="page-head"><div><h1>报表中心</h1>
      <div class="sub">按期间筛选的科目发生额、试算平衡、资产负债表与利润表，支持 CSV 导出（可直接用 Excel 打开）</div></div>
      <div class="flex" id="rActions"></div></div>
    <div class="card"><div class="hd" style="gap:8px;flex-wrap:wrap" id="rTabs"></div><div class="bd" id="rBody"></div></div>`;
  const paintTabs = () => {
    $('#rTabs').innerHTML = `<span class="muted small">期间</span><input id="rFrom" type="date" style="width:150px" value="${df}">
      <span class="muted small">至</span><input id="rTo" type="date" style="width:150px" value="${dt}">
      <button class="btn sm" id="rGo">查询</button><span style="width:8px"></span>` +
      tabs.map(([k, l]) => `<button class="btn ${k === tab ? 'primary' : ''}" data-tab="${k}">${l}</button>`).join('');
    view.querySelectorAll('[data-tab]').forEach((b) => { b.onclick = () => { tab = b.dataset.tab; paintTabs(); paint(); }; });
    $('#rGo').onclick = () => { df = $('#rFrom').value; dt = $('#rTo').value; paint(); };
  };
  const paint = async () => {
    const host = $('#rBody');
    host.innerHTML = '<div class="loading">加载中…</div>';
    $('#rActions').innerHTML = `<a class="btn" href="/api/reports/${tab}.csv?date_from=${df}&date_to=${dt}" target="_blank">导出 CSV</a>`;
    try {
      if (tab === 'turnover') {
        const d = await api(`/reports/turnover?date_from=${df}&date_to=${dt}`);
        host.innerHTML = `<div class="flex" style="gap:12px;margin-bottom:10px"><span class="tag ${d.balanced ? 'ok' : 'bad'}">借贷${d.balanced ? '平衡' : '不平'}</span>
          <span class="muted small">借方合计 ${money(d.total_debit)} 元 · 贷方合计 ${money(d.total_credit)} 元</span></div>` +
          table([
            { title: '科目', render: (r) => `${esc(r.subject_code)} ${esc(r.name)}` },
            { title: '类别', key: 'category' },
            { title: '期初余额', cls: 'num', render: (r) => money(r.opening) },
            { title: '借方发生额', cls: 'num', render: (r) => money(r.debit) },
            { title: '贷方发生额', cls: 'num', render: (r) => money(r.credit) },
            { title: '期末余额', cls: 'num', render: (r) => money(r.balance) + ' ' + esc(r.side) },
          ], d.items, { empty: '该期间无记账凭证' });
      } else if (tab === 'trial') {
        const d = await api(`/reports/trial?date_to=${dt}`);
        host.innerHTML = `<div class="tag ${d.balanced ? 'ok' : 'bad'}">试算${d.balanced ? '平衡' : '不平'}</div><div class="mt14">` + table([
          { title: '科目', render: (r) => `${esc(r.subject_code)} ${esc(r.name)}` },
          { title: '借方余额', cls: 'num', render: (r) => money(r.debit) },
          { title: '贷方余额', cls: 'num', render: (r) => money(r.credit) },
          { title: '方向', key: 'side' }, { title: '余额', cls: 'num', render: (r) => money(r.balance) },
        ], d.items, { empty: '暂无数据' }) + '</div>';
      } else if (tab === 'balance') {
        const d = await api(`/reports/balance?date_to=${dt}`);
        host.innerHTML = `<div class="grid cols-3">
          <div class="card stat"><div class="label">资产合计</div><div class="value">${money(d.assets)}<small>元</small></div></div>
          <div class="card stat"><div class="label">负债合计</div><div class="value">${money(d.liabilities)}<small>元</small></div></div>
          <div class="card stat accent"><div class="label">所有者权益（含当期损益）</div><div class="value">${money(d.equity)}<small>元</small></div></div></div>
          <div class="mt14"><dl class="kv"><dt>实收资本及留存</dt><dd>${money(d.equity_detail)} 元</dd>
          <dt>当期损益</dt><dd>${money(d.retained_profit)} 元</dd>
          <dt>负债及权益合计</dt><dd>${money(d.liab_equity)} 元</dd>
          <dt>平衡校验</dt><dd>${tag(d.balanced ? 'ok' : 'bad', d.balanced ? '资产 = 负债 + 权益' : '不平衡')}</dd></dl>
          <div class="alert info small mt14">${esc(d.note || '')}</div></div>`;
      } else {
        const d = await api(`/reports/income?date_from=${df}&date_to=${dt}`);
        host.innerHTML = `<div class="grid cols-3">
          <div class="card stat"><div class="label">收入合计</div><div class="value">${money(d.income)}<small>元</small></div></div>
          <div class="card stat"><div class="label">支出合计</div><div class="value">${money(d.expense)}<small>元</small></div></div>
          <div class="card stat accent"><div class="label">净利润</div><div class="value">${money(d.profit)}<small>元</small></div></div></div>
          <div class="mt14">${table([{ title: '项目', key: 'item' }, { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) }], d.detail, { empty: '该期间无损益发生' })}</div>
          <div class="alert info small mt14">${esc(d.note || '')}</div>`;
      }
    } catch (e) { host.innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; }
  };
  paintTabs();
  paint();
};

/* ---------------------------------------------------------------- 总账中心（v1.4） */
PAGES.gl = async (view) => {
  const tabs = [['opening', '总账与期初余额'], ['ledger', '科目总账账页'], ['trial', '三栏试算平衡'],
    ['stmt', '资产负债及损益报表'], ['snap', '报表快照与打印']];
  let tab = 'opening';
  let df = '';
  let dt = new Date().toISOString().slice(0, 10);
  view.innerHTML = `
    <div class="page-head"><div><h1>总账中心</h1>
      <div class="sub">期初余额设置与锁定 ｜ 科目总账账页 ｜ 期初/本期/期末三栏试算平衡 ｜ 资产负债及损益合并报表 ｜ 报表快照与打印</div></div>
      <div class="flex" id="glActions"></div></div>
    <div class="card"><div class="hd" style="gap:8px;flex-wrap:wrap" id="glTabs"></div><div class="bd" id="glBody"></div></div>`;
  const paintTabs = () => {
    $('#glTabs').innerHTML = tabs.map(([k, l]) => `<button class="btn ${k === tab ? 'primary' : ''}" data-tab="${k}">${l}</button>`).join('');
    view.querySelectorAll('[data-tab]').forEach((b) => { b.onclick = () => { tab = b.dataset.tab; paintTabs(); paint(); }; });
  };
  const paint = async () => {
    const host = $('#glBody');
    host.innerHTML = '<div class="loading">加载中…</div>';
    $('#glActions').innerHTML = '';
    try {
      if (tab === 'opening') await paintGlOpening(host);
      else if (tab === 'ledger') await paintGlLedger(host);
      else if (tab === 'trial') await paintGlTrial(host);
      else if (tab === 'stmt') await paintGlStmt(host, df, dt);
      else await paintGlSnap(host);
    } catch (e) { host.innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; }
  };
  paintTabs();
  paint();
};

async function paintGlOpening(host) {
  const d = await api('/gl/opening');
  const canEdit = canPerm('gl.manage') && !d.locked;
  host.innerHTML = `
    <div class="grid cols-3">
      <div class="card stat"><div class="label">借方期初合计</div><div class="value">${money(d.total_debit)}<small>元</small></div></div>
      <div class="card stat"><div class="label">贷方期初合计</div><div class="value">${money(d.total_credit)}<small>元</small></div></div>
      <div class="card stat ${d.balanced ? 'accent' : ''}"><div class="label">平衡校验</div>
        <div class="value" style="font-size:16px">${d.balanced ? '借贷平衡' : '借贷不平'}</div>
        <div class="small muted">${d.locked ? '期初已锁定' : '期初可编辑'}</div></div>
    </div>
    ${d.locked ? `<div class="alert warn small mt14">${esc(d.locked_hint)}</div>` : ''}
    ${canPerm('gl.manage') ? '' : '<div class="alert info small mt14">🔒 当前为查询/柜员角色，总账期初余额仅可查看；如需录入、保存或锁定，请使用会计主管账号（如 chief01）。</div>'}
    <div class="flex mt14" style="gap:8px;margin-bottom:10px;flex-wrap:wrap">
      <button class="btn primary sm" id="glSave" ${canEdit ? '' : 'disabled'}>保存修改</button>
      <button class="btn sm" id="glLock" ${canPerm('gl.manage') ? '' : 'disabled'}>${d.locked ? '解除锁定' : '锁定期初余额'}</button>
      <span class="muted small">口径：显式设置的科目取手工值；未设置的按“期初基准日之前”的历史分录自动推导（来源列可区分）</span>
    </div>
    <div id="glOpenTbl">${glOpeningTable(d.items, canEdit)}</div>`;
  $('#glLock').onclick = async () => {
    try {
      if (!await confirmDanger({ title: d.locked ? '解除期初余额锁定？' : '锁定期初余额？', okText: d.locked ? '确认解锁' : '确认锁定', icon: '📚', text: d.locked ? '解锁后可重新编辑各科目期初余额，改动会影响后续试算平衡与报表。' : '锁定后期初余额作为本期总账基准，可防止误改；确需调整可再次解锁。' })) return;
      await api('/gl/lock', { method: 'POST', body: { locked: !d.locked } });
      toast(d.locked ? '已解除锁定' : '已锁定期初余额'); render();
    } catch (e) { toast(e.message, 'err'); }
  };
  $('#glSave').onclick = async () => {
    const items = [];
    host.querySelectorAll('tr[data-code]').forEach((tr) => {
      const amt = $('#glA_' + tr.dataset.code, host).value;
      if (amt === '') return;
      items.push({ subject_code: tr.dataset.code, amount: amt, side: $('#glS_' + tr.dataset.code, host).value });
    });
    if (!items.length) return toast('请至少填写一个科目的期初余额', 'warn');
    try {
      await api('/gl/opening', { method: 'POST', body: { items } });
      toast('期初余额已保存'); render();
    } catch (e) { toast(e.message, 'err'); }
  };
}

function glOpeningTable(items, editable) {
  const rows = items.map((r) => `<tr data-code="${esc(r.subject_code)}">
      <td>${esc(r.subject_code)}</td><td>${esc(r.name)}</td><td>${esc(r.category)}</td>
      <td class="num"><input type="number" style="width:120px" id="glA_${esc(r.subject_code)}" value="${r.amount}"
        ${editable ? '' : 'disabled'}></td>
      <td><select id="glS_${esc(r.subject_code)}" ${editable ? '' : 'disabled'}>
        <option value="借" ${r.side === '借' ? 'selected' : ''}>借</option>
        <option value="贷" ${r.side === '贷' ? 'selected' : ''}>贷</option></select></td>
      <td>${esc(r.source)}</td></tr>`).join('');
  return `<div class="scroll-x"><table class="tbl"><thead><tr><th>科目</th><th>名称</th><th>类别</th>
    <th class="num">余额(元)</th><th>方向</th><th>来源</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

async function paintGlLedger(host) {
  const subs = await api('/reports/turnover');
  const opts = (subs.items || []).map((s) => `<option value="${esc(s.subject_code)}">${esc(s.subject_code)} ${esc(s.name)}</option>`).join('');
  host.innerHTML = `<div class="flex" style="gap:8px;flex-wrap:wrap;margin-bottom:10px">
      <select id="glSub" style="width:280px">${opts}</select>
      <input id="glDf" type="date" style="width:150px"><span class="muted small">至</span>
      <input id="glDt" type="date" style="width:150px">
      <button class="btn sm primary" id="glQuery">查询账页</button>
      <span class="muted small">默认期间从期初基准日开始，期初余额为账页起点前累计</span></div>
    <div id="glLedgerBox"></div>`;
  const show = async () => {
    const box = $('#glLedgerBox');
    box.innerHTML = '<div class="loading">加载中…</div>';
    try {
      const d = await api(`/gl/ledger?subject=${encodeURIComponent($('#glSub').value)}&date_from=${$('#glDf').value}&date_to=${$('#glDt').value}`);
      box.innerHTML = `<div class="grid cols-4">
        <div class="card stat"><div class="label">期初余额</div><div class="value" style="font-size:17px">${money(d.opening)}<small>${esc(d.opening_side)}</small></div></div>
        <div class="card stat"><div class="label">本期借方</div><div class="value" style="font-size:17px">${money(d.total_debit)}<small>元</small></div></div>
        <div class="card stat"><div class="label">本期贷方</div><div class="value" style="font-size:17px">${money(d.total_credit)}<small>元</small></div></div>
        <div class="card stat accent"><div class="label">期末余额</div><div class="value" style="font-size:17px">${money(d.closing)}<small>${esc(d.closing_side)}</small></div></div></div>
        <div class="mt14">${table([
        { title: '日期', key: 'date' }, { title: '凭证号', key: 'voucher_no' }, { title: '摘要', render: (r) => esc(r.summary) },
        { title: '借方', cls: 'num', render: (r) => (r.debit === '' ? '' : money(r.debit)) },
        { title: '贷方', cls: 'num', render: (r) => (r.credit === '' ? '' : money(r.credit)) },
        { title: '余额', cls: 'num', render: (r) => money(r.balance) + ' ' + esc(r.side) },
      ], d.items, { empty: '该期间无本科目账务' })}</div>`;
    } catch (e) { box.innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; }
  };
  $('#glQuery').onclick = show;
  show();
}

async function paintGlTrial(host) {
  host.innerHTML = `<div class="flex" style="gap:8px;margin-bottom:10px">
      <input id="glTDf" type="date" style="width:150px"><span class="muted small">至</span>
      <input id="glTDt" type="date" style="width:150px"><button class="btn sm primary" id="glTGo">重新试算</button>
      <button class="btn sm" id="glTsnap">冻结为报表快照</button></div><div id="glTBox"></div>`;
  const show = async () => {
    const box = $('#glTBox');
    box.innerHTML = '<div class="loading">加载中…</div>';
    try {
      const d = await api(`/gl/trial3?date_from=${$('#glTDf').value}&date_to=${$('#glTDt').value}`);
      box.innerHTML = `<div class="grid cols-4">
        <div class="card stat"><div class="label">期初借方/贷方</div><div class="value" style="font-size:15px">${money(d.opening_debit)} / ${money(d.opening_credit)}</div></div>
        <div class="card stat"><div class="label">本期发生 借/贷</div><div class="value" style="font-size:15px">${money(d.debit_total)} / ${money(d.credit_total)}</div></div>
        <div class="card stat"><div class="label">期末借方/贷方</div><div class="value" style="font-size:15px">${money(d.closing_debit)} / ${money(d.closing_credit)}</div></div>
        <div class="card stat ${d.balanced ? 'accent' : ''}"><div class="label">三重平衡校验</div>
          <div class="value" style="font-size:16px">${d.balanced ? '平衡' : '不平'}</div>
          <div class="small muted">期初、发生额、期末均需借贷相等</div></div></div>
        <div class="mt14">${table([
        { title: '科目', render: (r) => `${esc(r.subject_code)} ${esc(r.name)}` },
        { title: '期初', cls: 'num', render: (r) => money(r.opening) + ' ' + esc(r.opening_side) },
        { title: '本期借方', cls: 'num', render: (r) => money(r.debit) },
        { title: '本期贷方', cls: 'num', render: (r) => money(r.credit) },
        { title: '期末', cls: 'num', render: (r) => money(r.closing) + ' ' + esc(r.closing_side) },
      ], d.items, { empty: '暂无数据' })}</div>`;
    } catch (e) { box.innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; }
  };
  $('#glTGo').onclick = show;
  $('#glTsnap').onclick = async () => {
    try {
      const r = await api('/reports/snapshots', { method: 'POST', body: { kind: 'trial', date_from: $('#glTDf').value, date_to: $('#glTDt').value } });
      toast('已生成快照 ' + r.snap_no);
    } catch (e) { toast(e.message, 'err'); }
  };
  show();
}

async function paintGlStmt(host, df, dt) {
  host.innerHTML = `<div class="flex" style="gap:8px;margin-bottom:10px">
      <input id="glSDf" type="date" style="width:150px" value="${df}"><span class="muted small">至</span>
      <input id="glSDt" type="date" style="width:150px" value="${dt}"><button class="btn sm primary" id="glSGo">重新生成</button>
      <button class="btn sm" id="glSSnap">冻结快照</button>
      <button class="btn sm" id="glSPrint">打印</button></div><div id="glSBox"></div>`;
  const show = async () => {
    const box = $('#glSBox');
    box.innerHTML = '<div class="loading">加载中…</div>';
    try {
      const d = await api(`/gl/statement?date_from=${$('#glSDf').value}&date_to=${$('#glSDt').value}`);
      S.glStmt = d;
      const secs = d.sections.map((s) => `<h4 class="mt14">${esc(s.label)}</h4>` + table([
        { title: '科目', render: (r) => `${esc(r.subject_code)} ${esc(r.name)}` },
        { title: '期初', cls: 'num', render: (r) => money(r.opening) + ' ' + esc(r.opening_side) },
        { title: '本期借/贷', cls: 'num', render: (r) => money(r.debit) + ' / ' + money(r.credit) },
        { title: '期末', cls: 'num', render: (r) => money(r.closing) + ' ' + esc(r.closing_side) },
      ], s.items)).join('');
      box.innerHTML = `<div class="grid cols-4">
        <div class="card stat"><div class="label">资产合计</div><div class="value">${money(d.assets)}<small>元</small></div>
          <div class="small muted">期初 ${money(d.opening.assets)}</div></div>
        <div class="card stat"><div class="label">负债合计</div><div class="value">${money(d.liabilities)}<small>元</small></div>
          <div class="small muted">期初 ${money(d.opening.liabilities)}</div></div>
        <div class="card stat"><div class="label">所有者权益</div><div class="value">${money(d.equity)}<small>元</small></div>
          <div class="small muted">期初 ${money(d.opening.equity)}</div></div>
        <div class="card stat accent"><div class="label">当期损益</div><div class="value">${money(d.profit)}<small>元</small></div>
          <div class="small muted">收入 ${money(d.income)} / 支出 ${money(d.expense)}</div></div></div>
        <div class="flex mt14" style="gap:10px"><span class="tag ${d.balanced ? 'ok' : 'bad'}">${d.balanced ? '资产 = 负债 + 所有者权益' : '报表不平衡'}</span>
          <span class="muted small">${esc(d.note || '')}</span></div>
        ${secs}`;
    } catch (e) { box.innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; }
  };
  $('#glSGo').onclick = show;
  $('#glSSnap').onclick = async () => {
    try {
      const r = await api('/reports/snapshots', { method: 'POST', body: { kind: 'statement', date_from: $('#glSDf').value, date_to: $('#glSDt').value } });
      toast('已生成快照 ' + r.snap_no);
    } catch (e) { toast(e.message, 'err'); }
  };
  $('#glSPrint').onclick = () => printStmt(S.glStmt);
  show();
}

function printStmt(d) {
  if (!d) return toast('请先生成报表', 'warn');
  const w = window.open('', '_blank');
  if (!w) return toast('浏览器拦截了打印窗口，请允许弹出窗口', 'err');
  const rows = (d.sections || []).map((s) => `<h3>${esc(s.label)}</h3><table border="1" cellspacing="0" cellpadding="6" width="100%">
    <tr><th>科目</th><th>期初</th><th>本期借贷</th><th>期末</th></tr>
    ${s.items.map((r) => `<tr><td>${esc(r.subject_code)} ${esc(r.name)}</td>
      <td align="right">${money(r.opening)} ${esc(r.opening_side)}</td>
      <td align="right">${money(r.debit)} / ${money(r.credit)}</td>
      <td align="right">${money(r.closing)} ${esc(r.closing_side)}</td></tr>`).join('')}</table>`).join('');
  w.document.write(`<html><head><meta charset="utf-8"><title>资产负债及损益报表</title>
    <style>body{font-family:"Microsoft YaHei",sans-serif;padding:24px}h1{font-size:20px;text-align:center}
    h3{font-size:15px;margin:14px 0 6px}table{border-collapse:collapse;font-size:12px}th{background:#eef2f7}
    .sum{margin:12px 0;font-size:13px}</style></head><body>
    <h1>商业银行综合仿真实训平台 · 资产负债及损益报表</h1>
    <div class="sum" align="center">期间：${esc(d.date_from || '期初基准日')} 至 ${esc(d.date_to || '最新')} ｜ 制表时间：${new Date().toLocaleString('zh-CN')}</div>
    <div class="sum">资产合计 <b>${money(d.assets)}</b> 元 ｜ 负债合计 <b>${money(d.liabilities)}</b> 元 ｜
      所有者权益 <b>${money(d.equity)}</b> 元 ｜ 当期损益 <b>${money(d.profit)}</b> 元 ｜
      平衡校验：<b>${d.balanced ? '平衡' : '不平衡'}</b></div>
    ${rows}
    <div class="sum" style="margin-top:20px;font-size:12px;color:#666">本报表由教学系统自动生成，数据为模拟数据，仅用于实训教学。</div>
    <script>window.onload=function(){window.print();}<\/script></body></html>`);
  w.document.close();
}

async function paintGlSnap(host) {
  host.innerHTML = `<div class="flex" style="gap:8px;margin-bottom:10px;flex-wrap:wrap">
      <button class="btn primary sm" id="snapNew">冻结当前报表快照</button>
      <span class="muted small">快照把当期报表数据冻结存档，可随时查看与打印，不受后续账务变动影响</span></div>
    <div id="snapBox"></div>`;
  const show = async () => {
    const box = $('#snapBox');
    box.innerHTML = '<div class="loading">加载中…</div>';
    try {
      const d = await api('/reports/snapshots');
      box.innerHTML = table([
        { title: '编号', key: 'snap_no' },
        { title: '报表', key: 'label' },
        { title: '期间', render: (r) => `${esc(r.period_from || '—')} 至 ${esc(r.period_to || '—')}` },
        { title: '制表人', render: (r) => esc(r.user_name || '') },
        { title: '制表时间', key: 'created_at' },
        { title: '操作', render: (r) => `<button class="btn sm" data-snap="${r.id}">查看 / 打印</button>` },
      ], d.items, { empty: '尚未生成报表快照' });
      box.querySelectorAll('[data-snap]').forEach((b) => { b.onclick = () => openSnapshot(b.dataset.snap); });
    } catch (e) { box.innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; }
  };
  $('#snapNew').onclick = async () => {
    try {
      const r = await api('/reports/snapshots', { method: 'POST', body: { kind: 'statement' } });
      toast('已生成快照 ' + r.snap_no); show();
    } catch (e) { toast(e.message, 'err'); }
  };
  show();
}

async function openSnapshot(id) {
  try {
    const d = await api('/reports/snapshots/' + id);
    const p = d.payload || {};
    let body = '';
    if (d.kind === 'statement') {
      body = `<div class="grid cols-4">
        <div class="card stat"><div class="label">资产</div><div class="value" style="font-size:16px">${money(p.assets)}</div></div>
        <div class="card stat"><div class="label">负债</div><div class="value" style="font-size:16px">${money(p.liabilities)}</div></div>
        <div class="card stat"><div class="label">权益</div><div class="value" style="font-size:16px">${money(p.equity)}</div></div>
        <div class="card stat"><div class="label">损益</div><div class="value" style="font-size:16px">${money(p.profit)}</div></div></div>`;
    } else if (d.kind === 'trial') {
      body = table([
        { title: '科目', render: (r) => `${esc(r.subject_code)} ${esc(r.name)}` },
        { title: '期初', cls: 'num', render: (r) => money(r.opening) + ' ' + esc(r.opening_side) },
        { title: '本期借方', cls: 'num', render: (r) => money(r.debit) },
        { title: '本期贷方', cls: 'num', render: (r) => money(r.credit) },
        { title: '期末', cls: 'num', render: (r) => money(r.closing) + ' ' + esc(r.closing_side) },
      ], p.items || []);
    } else {
      body = `<pre class="small" style="white-space:pre-wrap;max-height:420px;overflow:auto">${esc(JSON.stringify(p, null, 2))}</pre>`;
    }
    openModal(`报表快照 ${d.snap_no} · ${d.label}`, `
      <dl class="kv"><dt>期间</dt><dd>${esc(d.period_from || '—')} 至 ${esc(d.period_to || '—')}</dd>
        <dt>制表人</dt><dd>${esc(d.user_name || '')} ${esc(d.created_at || '')}</dd></dl>
      <div class="mt14">${body}</div>`,
    '<button class="btn" data-close>关闭</button><button class="btn primary" id="snapPrint">打印这张快照</button>',
    (host, close) => {
      host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
      $('#snapPrint', host).onclick = () => printStmt(d.kind === 'statement' ? p : {
        date_from: d.period_from, date_to: d.period_to, assets: '—', liabilities: '—', equity: '—', profit: '—',
        balanced: true, sections: [{ label: d.label, items: p.items || [] }] });
    });
  } catch (e) { toast(e.message, 'err'); }
}

/* ---------------------------------------------------------------- 风险预警中心（v1.4） */
PAGES.risk = async (view) => {
  const tabs = [['alerts', '预警台账与处置'], ['rules', '阈值规则'], ['fees', '手续费记账台账']];
  let tab = 'alerts';
  view.innerHTML = `
    <div class="page-head"><div><h1>风险预警中心</h1>
      <div class="sub">风险阈值规则 ｜ 一键扫描（单笔大额现金、同一客户单日现金累计、短时高频交易）｜ 受理事后留痕 ｜ 手续费收入台账</div></div>
      <div class="flex" id="rkActions"></div></div>
    <div class="card"><div class="hd" style="gap:8px" id="rkTabs"></div><div class="bd" id="rkBody"></div></div>`;
  const paintTabs = () => {
    $('#rkTabs').innerHTML = tabs.map(([k, l]) => `<button class="btn ${k === tab ? 'primary' : ''}" data-tab="${k}">${l}</button>`).join('');
    view.querySelectorAll('[data-tab]').forEach((b) => { b.onclick = () => { tab = b.dataset.tab; paintTabs(); paint(); }; });
  };
  const paint = async () => {
    const host = $('#rkBody');
    host.innerHTML = '<div class="loading">加载中…</div>';
    $('#rkActions').innerHTML = canPerm('risk.view') ? `<button class="btn primary" id="rkScan">扫描最近交易</button>` : '';
    if (canPerm('risk.view')) $('#rkScan').onclick = async () => {
      try {
        const r = await api('/risk/scan', { method: 'POST', body: { days: 30 } });
        toast(`扫描 ${r.rules} 条规则（近 ${r.days} 天），新增预警 ${r.created} 条`);
        $('#rkScan').disabled = false;
        paint();
      } catch (e) { toast(e.message, 'err'); }
    };
    try {
      if (tab === 'alerts') await paintRiskAlerts(host);
      else if (tab === 'rules') await paintRiskRules(host);
      else await paintFeeLedger(host);
    } catch (e) { host.innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; }
  };
  paintTabs();
  paint();
};

async function paintRiskAlerts(host) {
  const d = await api('/risk/alerts');
  const st = d.status_stat || {};
  host.innerHTML = `<div class="grid cols-4">
      <div class="card stat"><div class="label">预警总数</div><div class="value">${d.total}<small>条</small></div></div>
      <div class="card stat"><div class="label">待受理</div><div class="value">${st.NEW || 0}<small>条</small></div></div>
      <div class="card stat"><div class="label">已受理</div><div class="value">${st.ACK || 0}<small>条</small></div></div>
      <div class="card stat accent"><div class="label">已关闭</div><div class="value">${st.CLOSED || 0}<small>条</small></div></div></div>
    <div class="mt14">${table([
    { title: '预警号', key: 'alert_no' },
    { title: '规则', render: (r) => `${esc(r.rule_name)}<div class="small muted">${esc(r.rule_code)}</div>` },
    { title: '等级', render: (r) => tag(r.level === 'HIGH' ? 'LARGE' : 'SUSPICIOUS', r.level_label) },
    { title: '客户/账户', render: (r) => `${esc(r.customer_name || '—')}<div class="small muted">${esc(r.account_no || '')}</div>` },
    { title: '涉及金额', cls: 'num', render: (r) => money(r.amount) },
    { title: '预警内容', render: (r) => `<span class="small">${esc(r.detail)}</span>` },
    { title: '状态', render: (r) => tag(r.status === 'CLOSED' ? 'POSTED' : r.status === 'ACK' ? 'PARTIAL' : 'PENDING', r.status_label) },
    { title: '处置', render: (r) => (r.status === 'CLOSED' ? esc(r.handler_name || '') : `<button class="btn sm" data-alert="${r.id}">处置</button>`) },
  ], d.items, { empty: '暂无预警：可点击右上角“扫描最近交易”生成' })}</div>`;
  host.querySelectorAll('[data-alert]').forEach((b) => { b.onclick = () => riskHandleModal(b.dataset.alert); });
}

function riskHandleModal(id) {
  openModal('预警处置', `<div class="form-grid">
      <div class="field"><label>处置动作</label><select id="rkAct">
        <option value="ACK">受理（确认预警有效，进入调查）</option>
        <option value="CLOSED">关闭（调查结束，解除预警）</option></select></div>
      <div class="field full"><label>处置意见（必填，全程留痕）</label>
        <textarea id="rkNote" rows="3" placeholder="如：已核实客户资金来源为工资收入，已登记大额现金台账"></textarea></div>
    </div><div class="alert info small mt14">处置记录会写入审计日志，学生需按真实反洗钱流程先受理、再关闭。</div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="rkOk">提交处置</button>',
  (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    $('#rkOk', host).onclick = async () => {
      try {
        await api(`/risk/alerts/${id}/handle`, { method: 'POST', body: { action: $('#rkAct', host).value, note: $('#rkNote', host).value.trim() } });
        toast('处置已保存'); close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function paintRiskRules(host) {
  const d = await api('/risk/rules');
  host.innerHTML = `<div class="flex" style="gap:8px;margin-bottom:10px">
      <button class="btn primary sm" id="rkAdd" ${canPerm('risk.manage') ? '' : 'disabled'}>＋ 新增规则</button>
      <span class="muted small">规则可随时启停；阈值以元或笔数填写，扫描时按“规则类型”分别计算</span></div>
    ${table([
    { title: '编码', key: 'code' }, { title: '规则名称', key: 'name' },
    { title: '类型', render: (r) => esc({ CASH_SINGLE: '单笔大额现金', CASH_DAILY: '单日现金累计', TXN_BURST: '短时高频' }[r.rule_type] || r.rule_type) },
    { title: '阈值', cls: 'num', render: (r) => (r.rule_type === 'TXN_BURST' ? r.threshold_fen + ' 笔' : money(r.threshold) + ' 元') },
    { title: '窗口', render: (r) => (r.window_hours ? r.window_hours + ' 小时' : '—') },
    { title: '等级', render: (r) => tag(r.level === 'HIGH' ? 'LARGE' : 'SUSPICIOUS', r.level_label) },
    { title: '状态', render: (r) => tag(r.enabled ? 'ENABLED' : 'DISABLED') },
    { title: '操作', render: (r) => `<button class="btn sm" data-rule="${esc(r.code)}">${r.enabled ? '停用' : '启用'}</button>` },
  ], d.items, { empty: '暂无规则' })}`;
  host.querySelectorAll('[data-rule]').forEach((b) => {
    b.onclick = async () => {
      try { await api(`/risk/rules/${b.dataset.rule}/toggle`, { method: 'POST', body: {} }); toast('已切换'); render(); }
      catch (e) { toast(e.message, 'err'); }
    };
  });
  $('#rkAdd').onclick = () => riskRuleModal();
}

function riskRuleModal() {
  openModal('新增 / 修改风险规则', `<div class="form-grid">
      <div class="field"><label>规则编码</label><input id="rCode" placeholder="如 CASH_SINGLE"></div>
      <div class="field"><label>规则名称</label><input id="rName" placeholder="如 单笔大额现金"></div>
      <div class="field"><label>规则类型</label><select id="rType">
        <option value="CASH_SINGLE">单笔大额现金（元）</option><option value="CASH_DAILY">同一客户单日现金累计（元）</option>
        <option value="TXN_BURST">同一账户短时高频（笔）</option></select></div>
      <div class="field"><label>阈值</label><input id="rTh" type="number" value="50000"></div>
      <div class="field"><label>窗口（小时，0=不限制）</label><input id="rWin" type="number" value="0"></div>
      <div class="field"><label>风险等级</label><select id="rLevel">
        <option value="HIGH">高</option><option value="MIDDLE" selected>中</option><option value="LOW">低</option></select></div>
      <div class="field full"><label>说明</label><input id="rNote" placeholder="教学用说明"></div>
    </div>`, '<button class="btn" data-close>取消</button><button class="btn primary" id="rOk">保存</button>',
  (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    $('#rOk', host).onclick = async () => {
      try {
        await api('/risk/rules', { method: 'POST', body: { code: $('#rCode', host).value, name: $('#rName', host).value,
          rule_type: $('#rType', host).value, threshold: $('#rTh', host).value, window_hours: $('#rWin', host).value,
          level: $('#rLevel', host).value, note: $('#rNote', host).value } });
        toast('规则已保存'); close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

async function paintFeeLedger(host) {
  host.innerHTML = `<div class="flex" style="gap:8px;margin-bottom:10px">
      <input id="feeDf" type="date" style="width:150px"><span class="muted small">至</span>
      <input id="feeDt" type="date" style="width:150px"><button class="btn sm primary" id="feeGo">查询</button></div>
    <div id="feeBox"></div>`;
  const show = async () => {
    const box = $('#feeBox');
    box.innerHTML = '<div class="loading">加载中…</div>';
    try {
      const d = await api(`/risk/fees?date_from=${$('#feeDf').value}&date_to=${$('#feeDt').value}`);
      box.innerHTML = `<div class="grid cols-3">
        <div class="card stat"><div class="label">手续费收入合计</div><div class="value">${money(d.total)}<small>元</small></div></div>
        <div class="card stat"><div class="label">记账笔数</div><div class="value">${d.count}<small>笔</small></div></div>
        <div class="card stat accent"><div class="label">业务种类</div><div class="value">${d.kinds.length}<small>类</small></div></div></div>
        <h4 class="mt14">按业务种类汇总</h4>
        ${table([{ title: '种类', key: 'kind' }, { title: '笔数', cls: 'num', key: 'count' },
        { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) }], d.kinds, { empty: '该期间无手续费收入' })}
        <h4 class="mt14">手续费明细分录</h4>
        ${table([{ title: '日期', key: 'date' }, { title: '凭证号', key: 'voucher_no' }, { title: '科目', key: 'subject' },
        { title: '种类', key: 'kind' }, { title: '摘要', key: 'summary' },
        { title: '金额(元)', cls: 'num', render: (r) => money(r.amount) }], d.items, { empty: '该期间无手续费记账' })}`;
    } catch (e) { box.innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; }
  };
  $('#feeGo').onclick = show;
  show();
}

/* ---------------------------------------------------------------- 贷款逾期分层（v1.4） */
PAGES.aging = async (view) => {
  const d = await api('/loans/aging');
  view.innerHTML = `
    <div class="page-head"><div><h1>贷款逾期分层</h1>
      <div class="sub">以基准日计算每笔贷款逾期天数并按 未逾期 / 1–90 天 / 91–180 天 / 181–360 天 / 360 天以上 分层，联动五级分类</div></div></div>
    <div class="grid cols-5">${d.buckets.map((b) => `<div class="card stat ${b.key === 'B4' ? 'accent' : ''}">
      <div class="label">${esc(b.label)}</div><div class="value">${b.count}<small>笔</small></div>
      <div class="small muted">余额 ${money(b.balance)} 元 · 占比 ${b.ratio}%</div></div>`).join('')}</div>
    <div class="alert info small mt14">基准日 ${esc(d.date)} ｜ 合计 ${d.count} 笔在贷业务，余额 ${money(d.total)} 元。逾期天数取“应还日/到期日”与基准日之差，并按已登记逾期天数取大值。</div>
    <div class="card mt14"><div class="hd"><h3>分层明细</h3></div><div class="bd tight">${table([
    { title: '借据号', key: 'loan_no' },
    { title: '客户', key: 'customer_name' },
    { title: '余额(元)', cls: 'num', render: (r) => money(r.balance) },
    { title: '逾期天数', cls: 'num', key: 'days' },
    { title: '逾期分层', render: (r) => tag(r.bucket === 'CURRENT' ? 'POSTED' : r.bucket === 'B1' ? 'PARTIAL' : 'FAILED', r.bucket_label) },
    { title: '五级分类', key: 'classification_label' },
    { title: '到期日 / 应还日', render: (r) => `${esc(r.maturity_date || '—')} / ${esc(r.due_date || '—')}` },
  ], d.items, { empty: '暂无在贷业务' })}</div></div>`;
};

/* ---------------------------------------------------------------- 教学环境（v1.4） */
PAGES.tenants = async (view) => {
  const d = await api('/tenants');
  view.innerHTML = `
    <div class="page-head"><div><h1>教学环境</h1>
      <div class="sub">每个班级一个独立数据库（完全隔离的客户、账户、账务与教学数据），学生登录时选择自己的班级环境</div></div>
      <div class="flex"><button class="btn primary" id="tNew">＋ 新建教学环境</button></div></div>
    <div class="alert info small">新建环境时会自动生成一套完整的种子数据（含演示账号、客户、账户、科目与岗位），与公共演示库互不影响。数据库目录：${esc(d.data_dir)}</div>
    <div class="card mt14"><div class="hd"><h3>环境列表</h3></div><div class="bd tight">${table([
    { title: '编码', key: 'code' }, { title: '名称', key: 'name' },
    { title: '学生数', cls: 'num', key: 'students' }, { title: '班级数', cls: 'num', key: 'classes' },
    { title: '账户数', cls: 'num', key: 'accounts' }, { title: '交易数', cls: 'num', key: 'txns' },
    { title: '状态', render: (r) => tag(r.status === 'ENABLED' ? 'ENABLED' : 'DISABLED') },
    { title: '操作', render: (r) => `<button class="btn sm" data-tenant="${r.id}">${r.status === 'ENABLED' ? '停用' : '启用'}</button>` },
  ], d.items, { empty: '暂无独立教学环境，所有教学均在公共演示库中进行' })}</div></div>`;
  view.querySelectorAll('[data-tenant]').forEach((b) => {
    b.onclick = async () => {
      const act = (b.textContent || '').trim() || '切换';
      if (!await confirmDanger({ title: `确认${act}该教学环境`, okText: `确认${act}`, icon: '🏫', text: act === '停用' ? '停用后该独立环境的师生将无法登录；环境与数据完整保留，可随时重新启用。' : '启用后该教学环境恢复登录；本操作只改变环境启用状态，不删除任何数据。' })) return;
      try { await api(`/tenants/${b.dataset.tenant}/toggle`, { method: 'POST', body: {} }); toast('操作成功'); render(); }
      catch (e) { toast(e.message, 'err'); }
    };
  });
  $('#tNew').onclick = () => openModal('新建教学环境', `<div class="form-grid">
      <div class="field"><label>环境编码 <span class="req">*</span></label><input id="tCode" placeholder="如 CL-2026-02"></div>
      <div class="field"><label>环境名称 <span class="req">*</span></label><input id="tName" placeholder="如 金融 2602 班"></div>
      <div class="field full"><label>对应班级编码（可选）</label><input id="tClass" placeholder="如 CL-2026-02"></div>
    </div><div class="alert info small mt14">新建过程会在 data/tenants 下生成独立数据库并写入完整种子数据，约需数秒。</div>`,
  '<button class="btn" data-close>取消</button><button class="btn primary" id="tOk">创建</button>', (host, close) => {
    host.querySelectorAll('[data-close]').forEach((b) => b.onclick = close);
    $('#tOk', host).onclick = async () => {
      try {
        const r = await api('/tenants', { method: 'POST', body: { code: $('#tCode', host).value, name: $('#tName', host).value, class_code: $('#tClass', host).value } });
        toast('已创建教学环境：' + r.code); close(); render();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
};

/* ---------------------------------------------------------------- 启动 */
(function init() {
  fetch('/api/tenants/public').then((r) => r.json()).then((d) => {
    const sel = document.getElementById('tenantSel');
    if (sel && d.items) {
      sel.innerHTML = d.items.map((t) => `<option value="${t.code}">${t.name}</option>`).join('');
    }
  }).catch(() => {});
  const hash = (location.hash || '#dashboard').replace('#', '');
  api('/me').then((me) => { S.me = me; boot(); }).catch(() => showLogin());
})();
window.go = go; window.startQuiz = startQuiz; window.openTask = openTask; window.S = S;
window.render = render;
