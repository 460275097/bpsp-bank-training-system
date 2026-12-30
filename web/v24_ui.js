/* ============================================================
 * BPSP v2.4 P0 柜面新业务中心 前端扩展
 * 学生：7 项 P0 业务办理 + 我的单据 + 状态机推进 + 自动评分
 * 教师/管理员：P0 业务办理监控（只读）+ 教师四通道布置 SOP
 * 依赖 app.js 全局：api go toast $ $$ S PAGES NAV ROUTE_TITLES buildNav
 * ============================================================ */
(function () {
  'use strict';

  const CSS = `
.p0-tabs{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0}
.p0-tab{padding:9px 15px;border:1.5px solid #dbe3ef;background:#fff;border-radius:999px;cursor:pointer;font-size:13.5px;color:#334155}
.p0-tab:hover{border-color:#2563eb;color:#1d4ed8}
.p0-tab.on{background:#2563eb;border-color:#2563eb;color:#fff;font-weight:700}
.p0-layout{display:grid;grid-template-columns:minmax(360px,460px) 1fr;gap:16px;align-items:start}
.p0-left{background:#fff;border:1px solid #e5e7eb;border-radius:14px;padding:16px 18px;position:sticky;top:10px}
.p0-left h3{margin:0 0 12px;font-size:16px;color:#1e3a8a}
.p0-form{display:grid;grid-template-columns:1fr 1fr;gap:11px 12px}
.p0-f{display:flex;flex-direction:column;gap:4px}
.p0-f.full{grid-column:1/-1}
.p0-f label{font-size:12.5px;color:#475569;font-weight:600}
.p0-f label b{color:#dc2626}
.p0-f input,.p0-f select,.p0-f textarea{width:100%;padding:8px 10px;border:1px solid #d1d5db;border-radius:8px;font-size:13.5px;font-family:inherit;box-sizing:border-box}
.p0-f textarea{min-height:60px;resize:vertical}
.p0-submit{grid-column:1/-1;display:flex;align-items:center;gap:12px;margin-top:4px}
.p0-tip{font-size:12px;color:#64748b}
.p0-right{min-width:0}
.p0-list-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}
.p0-list-head h3{margin:0;font-size:15px;color:#1e3a8a}
.p0-order{background:#fff;border:1px solid #e5e7eb;border-radius:11px;padding:11px 14px;margin-bottom:9px;cursor:pointer;transition:.15s}
.p0-order:hover{border-color:#2563eb;box-shadow:0 2px 10px rgba(37,99,235,.08)}
.p0-o-top{display:flex;justify-content:space-between;align-items:center;margin-bottom:4px}
.p0-no{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;color:#64748b}
.p0-o-title{font-size:14px;font-weight:700;color:#111827;margin:2px 0}
.p0-o-meta{font-size:12.5px;color:#6b7280}
.p0-badge{font-size:11.5px;padding:2px 10px;border-radius:999px;font-weight:700;white-space:nowrap}
.st-PENDING,.st-REVIEW,.st-REGISTERED,.st-DRAFT{background:#fef3c7;color:#92400e}
.st-ACTIVE,.st-PROCESSING,.st-ISSUED,.st-SETTLED{background:#dbeafe;color:#1e40af}
.st-PAID,.st-RESOLVED,.st-APPROVED,.st-CLOSED{background:#dcfce7;color:#166534}
.st-REJECTED{background:#fee2e2;color:#991b1b}
.p0-empty{background:#fff;border:1px dashed #cbd5e1;border-radius:12px;padding:34px;text-align:center;color:#94a3b8;font-size:13.5px}
.p0-detail{background:#fff;border:1px solid #bfdbfe;border-radius:14px;padding:16px 18px;margin-top:12px}
.p0-detail h4{margin:0 0 10px;font-size:15px;color:#1e3a8a;display:flex;justify-content:space-between;align-items:center}
.p0-kv{display:grid;grid-template-columns:120px 1fr;gap:5px 12px;font-size:13px;margin:8px 0}
.p0-kv .k{color:#64748b;text-align:right}
.p0-kv .v{color:#111827;word-break:break-all}
.p0-events{margin:12px 0;border-left:2px solid #dbeafe;padding-left:14px;display:flex;flex-direction:column;gap:8px}
.p0-ev{position:relative;font-size:12.5px;color:#334155}
.p0-ev:before{content:'';position:absolute;left:-20px;top:4px;width:9px;height:9px;border-radius:50%;background:#2563eb}
.p0-ev .t{color:#94a3b8;font-size:11.5px;margin-right:6px}
.p0-actions{display:flex;gap:9px;flex-wrap:wrap;margin-top:12px;padding-top:12px;border-top:1px dashed #e2e8f0}
.p0-actfields{display:grid;grid-template-columns:1fr 1fr;gap:9px;margin-top:10px}
.p0-actfields .full{grid-column:1/-1}
.p0-actfields label{font-size:12px;color:#475569;display:block;margin-bottom:3px}
.p0-actfields input,.p0-actfields select,.p0-actfields textarea{width:100%;padding:7px 9px;border:1px solid #d1d5db;border-radius:8px;font-size:13px;box-sizing:border-box}
.btn.danger{background:#dc2626;color:#fff;border-color:#dc2626}
.btn.warn{background:#f59e0b;color:#fff;border-color:#f59e0b}
.btn.normal{background:#e2e8f0;color:#1e293b;border-color:#e2e8f0}
.p0-sop{background:linear-gradient(135deg,#eff6ff,#f5f3ff);border:1px solid #c7d2fe;border-radius:14px;padding:14px 18px;margin:12px 0}
.p0-sop h3{margin:0 0 8px;font-size:15px;color:#312e81}
.p0-sop ol{margin:6px 0;padding-left:20px;font-size:13px;line-height:1.9;color:#3730a3}
.p0-sop .btn{margin:2px 6px 2px 0}
.p0-stat{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0}
.p0-stat .c{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:8px 14px;font-size:13px}
.p0-stat .c b{font-size:18px;color:#1d4ed8;margin-left:6px}
.p0-table{width:100%;border-collapse:collapse;background:#fff;border-radius:12px;overflow:hidden;font-size:12.8px}
.p0-table th,.p0-table td{border-bottom:1px solid #eef2f7;padding:8px 10px;text-align:left;vertical-align:top}
.p0-table th{background:#f8fafc;color:#475569;font-weight:700;white-space:nowrap}
.p0-table tr.clickable{cursor:pointer}.p0-table tr.clickable:hover{background:#f5f9ff}
.p0-filters{display:flex;gap:10px;flex-wrap:wrap;align-items:center;background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:11px 14px;margin-bottom:12px}
.p0-filters select{padding:7px 10px;border:1px solid #d1d5db;border-radius:8px;font-size:13px}
.p0-readonly{background:#fffbeb;border:1px solid #fcd34d;color:#92400e;border-radius:10px;padding:9px 14px;font-size:13px;margin-bottom:12px}
@media(max-width:980px){.p0-layout{grid-template-columns:1fr}.p0-left{position:static}.p0-form,.p0-actfields{grid-template-columns:1fr}}
`;
  const styleEl = document.createElement('style');
  styleEl.textContent = CSS;
  document.head.appendChild(styleEl);

  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  const esc24 = (s) => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  const getS = () => (typeof S !== 'undefined' ? S : (window.S || {}));
  const roleOf = () => { const s = getS(); return (s && s.me && s.me.role) || ''; };
  const isStaff = () => ['TEACHER', 'ADMIN'].includes(roleOf());
  async function ensureMe() {
    const s = getS();
    if (!s.me) { try { s.me = await api('/me'); } catch (e) { /* ignore */ } }
    return s.me;
  }
  const yuan = (fen) => (Number(fen || 0) / 100).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  const BIZ_NAME = {
    CERT: '存款证明 / 资信证明', NCD: '通知·协定存款 / 对私大额存单', CREDIT: '信用卡分期·争议·调额',
    BILLER: '便民缴费类目中心', COMPLAINT: '咨询投诉工单', ACCT: '账户变更 / 销户', EWD: '个人定期提前支取'
  };
  const BIZ_ICON = { CERT: '📜', NCD: '💰', CREDIT: '💳', BILLER: '🧾', COMPLAINT: '🎫', ACCT: '🪪', EWD: '⏪' };
  const STATUS_CN = {
    PENDING: '待处理', ISSUED: '已开立', ACTIVE: '进行中', REVIEW: '审核中', RESOLVED: '已处理',
    REGISTERED: '已登记', PROCESSING: '处理中', CLOSED: '已完结', PAID: '已缴费',
    APPROVED: '已通过', REJECTED: '已驳回', SETTLED: '已结转', DRAFT: '待确认'
  };
  const SUB_CN = {
    TIME: '时点证明', PERIOD: '时段证明', CREDIT: '资信证明',
    NOTICE_1D: '1天通知存款', NOTICE_7D: '7天通知存款', CD_PERSONAL: '个人大额存单', AGREEMENT: '协定存款',
    INSTALL: '账单分期', DISPUTE: '交易争议', LIMIT: '额度调整',
    INFO: '信息变更', CLOSE: '销户', EARLY: '提前支取'
  };

  const FORMS = {
    CERT: [
      { k: 'account_id', label: '存款账户', type: 'account', req: 1 },
      { k: 'cert_type', label: '证明类型', type: 'select', val: 'TIME', opts: [['TIME', '时点证明'], ['PERIOD', '时段证明'], ['CREDIT', '资信证明']] },
      { k: 'amount', label: '证明金额(元)', type: 'number', req: 1, ph: '如 100000' },
      { k: 'copies', label: '份数', type: 'number', val: 1 },
      { k: 'period_from', label: '时段起(可选)', type: 'date' },
      { k: 'period_to', label: '时段止(可选)', type: 'date' },
      { k: 'purpose', label: '用途', type: 'text', ph: '如 签证 / 留学 / 资金证明' }
    ],
    NCD: [
      { k: 'sub_type', label: '存款品种', type: 'select', val: 'NOTICE_7D', opts: [['NOTICE_7D', '7天通知存款(5万起)'], ['NOTICE_1D', '1天通知存款(5万起)'], ['CD_PERSONAL', '个人大额存单(20万起)'], ['AGREEMENT', '对公协定存款']] },
      { k: 'account_id', label: '转出 / 签约账户', type: 'account', req: 1 },
      { k: 'amount', label: '存入金额(元)', type: 'number', req: 1, ph: '如 60000' },
      { k: 'term_months', label: '存期月数(大额存单)', type: 'number', val: 36 },
      { k: 'quota_amount', label: '协定基本额度(元,仅协定)', type: 'number' }
    ],
    CREDIT: [
      { k: 'sub_type', label: '业务类型', type: 'select', val: 'INSTALL', opts: [['INSTALL', '账单分期'], ['DISPUTE', '交易争议申诉'], ['LIMIT', '额度调整']] },
      { k: 'amount', label: '账单/交易金额(元,分期/争议)', type: 'number' },
      { k: 'periods', label: '分期期数', type: 'select', val: 12, opts: [3, 6, 12, 24] },
      { k: 'txn_no', label: '争议交易号(争议)', type: 'text' },
      { k: 'current_limit', label: '当前额度(元,调额)', type: 'number' },
      { k: 'new_limit', label: '申请额度(元,调额)', type: 'number' },
      { k: 'income', label: '月收入(元,调额)', type: 'number' },
      { k: 'reason', label: '争议原因 / 调额理由', type: 'textarea', full: 1 },
      { k: 'evidence', label: '证据说明(争议)', type: 'text', full: 1 }
    ],
    BILLER: [
      { k: 'biller_code', label: '缴费类目单位', type: 'biller', req: 1 },
      { k: 'account_id', label: '扣款账户', type: 'account', req: 1 },
      { k: 'sub_account', label: '缴费户号', type: 'text', req: 1, ph: '如 01010088' },
      { k: 'bill_period', label: '账期', type: 'text', ph: '如 2026-12' },
      { k: 'amount', label: '应缴金额(元)', type: 'number', req: 1, ph: '如 326.50' }
    ],
    COMPLAINT: [
      { k: 'channel', label: '受理渠道', type: 'select', val: 'COUNTER', opts: [['COUNTER', '柜面'], ['PHONE', '电话'], ['ONLINE', '线上'], ['VISIT', '来访']] },
      { k: 'level', label: '紧急程度', type: 'select', val: 'NORMAL', opts: [['NORMAL', '普通'], ['URGENT', '紧急'], ['IMPORTANT', '重大']] },
      { k: 'category', label: '类别', type: 'text', ph: '服务态度 / 等候时间 / 业务差错' },
      { k: 'customer_name', label: '客户姓名', type: 'text' },
      { k: 'phone', label: '联系电话', type: 'text' },
      { k: 'title', label: '工单标题', type: 'text', full: 1 },
      { k: 'content', label: '投诉 / 咨询内容', type: 'textarea', full: 1, req: 1, ph: '至少 5 个字，记录客户诉求与事实' }
    ],
    ACCT: [
      { k: 'sub_type', label: '业务类型', type: 'select', val: 'INFO', opts: [['INFO', '账户信息变更'], ['CLOSE', '账户销户']] },
      { k: 'account_id', label: '目标账户', type: 'account', req: 1 },
      { k: 'phone', label: '新手机号(变更)', type: 'text' },
      { k: 'address', label: '新地址(变更)', type: 'text', full: 1 },
      { k: 'id_no', label: '新证件号(变更)', type: 'text' },
      { k: 'transfer_account_id', label: '余额转入账户(销户)', type: 'account' }
    ],
    EWD: [
      { k: 'term_id', label: '个人定期 / 通知 / 存单', type: 'term', req: 1, full: 1 },
      { k: 'amount', label: '支取金额(元,留空为全额)', type: 'number', full: 1 }
    ]
  };

  const P0 = { biz: 'CERT', accounts: [], catalog: [], terms: [], meta: null, accLoaded: false };

  async function loadMeta() {
    if (P0.meta) return P0.meta;
    P0.meta = await api('/v24/p0/meta');
    P0.catalog = P0.meta.catalog || [];
    return P0.meta;
  }
  async function loadAccounts() {
    if (P0.accLoaded) return;
    try {
      const r = await api('/accounts?size=200');
      P0.accounts = (r.items || r.list || r || []).filter((x) => x && x.id);
    } catch (e) { P0.accounts = []; }
    P0.accLoaded = true;
  }
  async function loadTerms() {
    const r = await api('/v24/p0/terms');
    P0.terms = r.items || [];
  }
  async function fetchOrders(biz, all) {
    const q = new URLSearchParams();
    if (biz) q.set('biz_type', biz);
    q.set('size', '50');
    if (all) q.set('all', '1');
    const r = await api('/v24/p0/list?' + q.toString());
    return r.items || [];
  }

  function accountOptions(sel) {
    if (!P0.accounts.length) return '';
    return P0.accounts.map((a) => `<option value="${a.id}" ${String(a.id) === String(sel) ? 'selected' : ''}>${esc24(a.account_no || a.id)} · 余额¥${yuan(a.balance_fen)} · ${a.category || ''}</option>`).join('');
  }
  function fieldHTML(f) {
    const req = f.req ? ' required' : '';
    if (f.type === 'account') {
      if (P0.accounts.length) {
        return `<select data-k="${f.k}"${req}><option value="">请选择账户…</option>${accountOptions(f.val)}</select>`;
      }
      return `<input data-k="${f.k}" type="number" placeholder="账户ID（账户管理页可查）"${req}>`;
    }
    if (f.type === 'biller') {
      return `<select data-k="${f.k}"${req}><option value="">请选择缴费单位…</option>` +
        P0.catalog.map((b) => `<option value="${b.code}">${esc24(b.category)} · ${esc24(b.name)}</option>`).join('') + `</select>`;
    }
    if (f.type === 'term') {
      const opts = P0.terms.length
        ? P0.terms.map((t) => { const pcn = ({ NOTICE_1D: '1天通知存款', NOTICE_7D: '7天通知存款', CD_PERSONAL: '个人大额存单', PERSONAL_TERM: '个人整存整取定期' })[t.product] || t.product; const remain = (t.remain !== undefined && t.remain !== null) ? Number(t.remain) : Number((t.principal_fen - (t.withdrawn_fen || 0)) / 100); return `<option value="${t.id}">${esc24(t.cert_no)} · ${esc24(pcn)} · 剩余¥${money2(remain)} · 起息${esc24(t.start_date)}</option>`; }).join('')
        : '<option value="">暂无未结清个人存单</option>';
      return `<div style="display:flex;gap:8px"><select data-k="${f.k}" style="flex:1"${req}>${opts}</select>
        <button type="button" class="btn normal" data-act="reloadTerms">刷新存单</button></div>`;
    }
    if (f.type === 'select') {
      return `<select data-k="${f.k}">` + f.opts.map((o) => {
        const v = Array.isArray(o) ? o[0] : o; const l = Array.isArray(o) ? o[1] : o;
        return `<option value="${esc24(v)}" ${String(v) === String(f.val) ? 'selected' : ''}>${esc24(l)}</option>`;
      }).join('') + `</select>`;
    }
    if (f.type === 'textarea') return `<textarea data-k="${f.k}" placeholder="${esc24(f.ph || '')}"${req}>${esc24(f.val || '')}</textarea>`;
    return `<input data-k="${f.k}" type="${f.type || 'text'}" value="${esc24(f.val == null ? '' : f.val)}" placeholder="${esc24(f.ph || '')}"${req}>`;
  }
  function formHTML(biz) {
    const fs = FORMS[biz] || [];
    return `<div class="p0-form">` + fs.map((f) =>
      `<div class="p0-f ${f.full || f.type === 'textarea' ? 'full' : ''}"><label>${esc24(f.label)}${f.req ? ' <b>*</b>' : ''}</label>${fieldHTML(f)}</div>`
    ).join('') +
      `<div class="p0-submit"><button class="btn primary" data-act="submitCreate" data-biz="${biz}">提交办理</button>
       <span class="p0-tip">提交后自动生成业务单号并写入任务评分；如提示未开门，请先到「营业准备」开门签到。</span></div></div>`;
  }
  function collectForm(host) {
    const out = {};
    $$('[data-k]', host).forEach((el) => {
      let v = el.value;
      if (el.type === 'number') v = v === '' ? null : Number(v);
      if (v !== null && v !== '') out[el.dataset.k] = v;
    });
    return out;
  }
  function statusBadge(st) { return `<span class="p0-badge st-${esc24(st)}">${STATUS_CN[st] || st}</span>`; }
  // 后端 _order_dict 的 amount/fee 已经是“元”，amount_fen/fee_fen 才是“分”，此处只做千分位两位小数
  function money2(v) { const n = Number(v || 0); return n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function orderCard(o) {
    return `<div class="p0-order" data-act="openOrder" data-id="${o.id}">
      <div class="p0-o-top"><span class="p0-no">${esc24(o.order_no)}</span>${statusBadge(o.status)}</div>
      <div class="p0-o-title">${esc24(o.icon || BIZ_ICON[o.biz_type] || '📄')} ${esc24(o.title || o.biz_name)}</div>
      <div class="p0-o-meta">${SUB_CN[o.sub_type] ? esc24(SUB_CN[o.sub_type]) + ' · ' : ''}金额 ¥${money2(o.amount)}${o.fee ? ' · 费 ¥' + money2(o.fee) : ''} · ${esc24(o.operator_name || '')} · ${esc24((o.created_at || '').replace('T', ' ').slice(0, 16))}</div>
    </div>`;
  }
  function actionFieldsHTML(d) {
    const acts = (d.available_actions || []).map((a) => a.act);
    const need = [];
    if (acts.includes('ASSIGN')) need.push(`<div><label>承办人 / 部门</label><input data-af="assignee" placeholder="如 运营主管 / 大堂经理"></div>`);
    if (acts.includes('HANDLE')) need.push(`<div class="full"><label>处理措施与结果</label><textarea data-af="handle_note" placeholder="调查情况、处理方案、客户沟通结果（至少4字）"></textarea></div>`);
    if (acts.includes('VISIT')) need.push(`<div><label>回访满意度</label><select data-af="satisfaction"><option value="5">5 非常满意</option><option value="4">4 满意</option><option value="3">3 一般</option><option value="2">2 不满意</option><option value="1">1 很差</option></select></div>`);
    if (acts.includes('RESOLVE')) need.push(`<div><label>争议处理结果</label><select data-af="result_kind"><option value="CHARGEBACK">拒付 / 退回客户</option><option value="REJECT">证据不足驳回</option></select></div>
      <div><label>处理说明</label><input data-af="note" placeholder="处理依据 / 备注"></div>`);
    if (acts.includes('SETTLE')) need.push(`<div class="full"><label>余额转入账户</label><select data-af="transfer_account_id"><option value="">请选择本人/同名账户…</option>${accountOptions()}</select></div>`);
    if (acts.includes('REJECT')) need.push(`<div class="full"><label>驳回 / 不予通过原因</label><input data-af="note" placeholder="驳回原因将记录在单据流转中并反馈学生"></div>`);
    return need.length ? `<div class="p0-actfields">${need.join('')}</div>` : '';
  }
  function detailHTML(d, readonly) {
    const p = d.payload || {}, r = d.result || {};
    const kv = [];
    const add = (k, v) => { if (v !== undefined && v !== null && v !== '' && !(typeof v === 'object')) kv.push([k, v]); };
    const SUB_HIDE_IN_HEAD = { COMPLAINT: 1, BILLER: 1, EWD: 1 }; // 这三类的 sub_type 是渠道/单位代码/重复语义，详情已有专门中文字段
    const headSub = (!SUB_HIDE_IN_HEAD[d.biz_type] && d.sub_type) ? (SUB_CN[d.sub_type] || d.sub_type) : '';
    add('业务类型', d.biz_name + (headSub ? ' / ' + headSub : ''));
    add('业务单号', d.order_no); add('当前状态', STATUS_CN[d.status] || d.status);
    add('金额', '¥' + money2(d.amount)); if (d.fee) add('手续费', '¥' + money2(d.fee));
    add('经办', d.operator_name); add('营业日', d.business_date);
    const FIELD_CN = {
      cert_type: '证明类型', copies: '份数', period_from: '时段起', period_to: '时段止', purpose: '用途', cert_no: '证明编号',
      rate: '约定利率', term_months: '存期(月)', due_date: '到期日', notify_date: '通知支取日', quota_fen: '协定基本额度', agreement_no: '协议编号',
      periods: '分期期数', fee_rate: '每期费率', paid_periods: '已还期数', txn_no: '交易/凭证号', reason: '申请原因', evidence: '证据说明', contact_phone: '联系电话',
      current_limit_fen: '原额度', new_limit_fen: '申请额度', income: '月收入(元)',
      biller_code: '缴费单位代码', biller_name: '缴费单位', sub_account: '缴费户号', bill_period: '账期',
      channel: '受理渠道', level: '紧急程度', category: '类别', content: '工单内容', customer_name: '客户姓名',
      assignee: '承办人', assign_note: '分派备注', handle_note: '处理说明', satisfaction: '回访满意度',
      settled_fen: '结转金额', authorized: '已授权', days: '实际存期(天)', interest_fen: '利息', rate_used: '适用利率', mode: '计息方式', remain_fen: '剩余本金',
      freeze_fen: '冻结金额', this_interest_fen: '本次利息', term_status: '存单状态', voucher_no: '销账凭证号', paid_at: '缴费时间',
      result_kind: '处理结果', note: '备注', resolved_at: '处理时间', returned_at: '交回时间', terminated_at: '解约时间',
      audited_at: '审核时间', closed_at: '归档时间', approved_limit_fen: '批准额度', account_no: '账号', balance_fen: '账户余额'
    };
    const ENUM_CN = {
      cert_type: { TIME: '时点存款证明', PERIOD: '时段存款证明', CREDIT: '资信证明' },
      result_kind: { CHARGEBACK: '拒付 / 退回客户', REJECT: '证据不足驳回' },
      channel: { COUNTER: '柜面', PHONE: '电话银行', ONLINE: '网上银行', APP: '手机银行', VISIT: '来访' },
      level: { NORMAL: '普通', URGENT: '紧急', HIGH: '高', IMPORTANT: '重大' },
      term_status: { CLOSED: '已结清', PARTIAL: '部分支取', ACTIVE: '存续中' }
    };
    const SKIP_KEYS = new Set(['schedule', 'before', 'after', 'warns', 'term_id', 'txn_id', 'payee_account', 'biller_code', 'transfer_account_id', 'changed']);
    const seenKeys = new Set();
    function fmtVal(k, v) {
      if (v === null || v === undefined || v === '') return null;
      if (typeof v === 'boolean') return v ? '是' : '否';
      if (typeof v === 'object') return null;
      if (/_fen$/.test(k)) return '¥' + money2(Number(v) / 100);
      if (k === 'rate' || k === 'rate_used' || k === 'fee_rate') {
        return (Number(v) * 100).toFixed(4).replace(/0+$/, '').replace(/\.$/, '') + '%';
      }
      if (ENUM_CN[k] && ENUM_CN[k][v]) return ENUM_CN[k][v];
      return String(v);
    }
    function pushObj(obj, prefix) {
      Object.keys(obj || {}).forEach((k) => {
        if (SKIP_KEYS.has(k) || seenKeys.has(k)) return;
        const val = fmtVal(k, obj[k]);
        if (val === null || val === undefined || val === '') return;
        seenKeys.add(k);
        add(prefix + (FIELD_CN[k] || k), val);
      });
    }
    pushObj(p, ''); pushObj(r, '结果·');
    // 账户信息变更前后对照
    let acctChange = '';
    if (d.biz_type === 'ACCT' && p.after) {
      const b = p.before || {}, a = p.after || {};
      const rows = [['phone', '手机号'], ['address', '联系地址'], ['id_no', '证件号'], ['email', '邮箱']].filter((x) => a[x[0]]);
      if (rows.length) acctChange = `<div class="p0-readonly"><b>变更对照（审核通过后写入客户资料）</b><table class="p0-table" style="margin-top:6px"><thead><tr><th>项目</th><th>变更前</th><th>变更后</th></tr></thead><tbody>${rows.map(([k, cn]) => `<tr><td>${cn}</td><td>${esc24(b[k] || '—')}</td><td>${esc24(a[k])}</td></tr>`).join('')}</tbody></table></div>`;
    }
    // 销户前检查提示
    let warnBox = '';
    if (Array.isArray(p.warns) && p.warns.length) warnBox = `<div class="p0-readonly" style="border-color:#f59e0b;color:#92400e">⚠️ 销户前检查：${p.warns.map(esc24).join('；')}</div>`;
    // 信用卡分期计划明细
    let scheduleBox = '';
    if (p.schedule && p.schedule.length) {
      scheduleBox = `<div class="p0-readonly"><b>分期还款计划（${p.periods} 期 · 每期费率 ${(p.fee_rate * 100).toFixed(2)}% · 已还 ${p.paid_periods || 0} 期）</b>
        <div style="max-height:190px;overflow:auto;margin-top:6px"><table class="p0-table"><thead><tr><th>期次</th><th>本金(元)</th><th>手续费(元)</th><th>本期合计(元)</th><th>状态</th></tr></thead><tbody>
        ${p.schedule.map((s) => `<tr><td>第${s.period}期</td><td>${money2((s.principal || 0) / 100)}</td><td>${money2((s.fee || 0) / 100)}</td><td>${money2((s.total || 0) / 100)}</td><td>${s.paid ? '<span style="color:#16a34a">已还</span>' : '待还'}</td></tr>`).join('')}
        </tbody></table></div></div>`;
    }
    const extraHTML = acctChange + warnBox + scheduleBox;
    const events = (d.events || []).map((e) =>
      `<div class="p0-ev"><span class="t">${esc24((e.created_at || '').replace('T', ' ').slice(5, 16))}</span><b>${esc24(e.action)}</b> ${esc24(e.from_status || '')}→${esc24(e.to_status || '')} ${e.note ? '· ' + esc24(e.note) : ''}<span style="color:#94a3b8">（${esc24(e.operator_name || '')}）</span></div>`
    ).join('');
    const acts = (!readonly && d.available_actions && d.available_actions.length)
      ? actionFieldsHTML(d) + `<div class="p0-actions">` + d.available_actions.map((a) =>
        `<button class="btn ${a.kind || 'primary'}" data-act="orderAct" data-id="${d.id}" data-a="${a.act}">${esc24(a.label)}</button>`).join('') + `</div>`
      : (readonly ? '<div class="p0-readonly">教师/管理员只读视图：业务办理由学生岗位完成；自动评分与复核在「实训任务中心 / 开课包与成绩册」查看。</div>' : '');
    return `<h4><span>${esc24(d.icon || BIZ_ICON[d.biz_type] || '📄')} ${esc24(d.title || d.biz_name)}</span>
        <button class="btn normal" data-act="backList">返回列表</button></h4>
      <div class="p0-kv">${kv.map(([k, v]) => `<div class="k">${esc24(k)}</div><div class="v">${esc24(v)}</div>`).join('')}</div>
      ${extraHTML}
      <div class="p0-events">${events || '<div class="p0-ev">暂无流转记录</div>'}</div>${acts}`;
  }

  /* ============================================================ 学生办理中心 */
  PAGES.p0center = async (view) => {
    await ensureMe();
    P0.biz = P0.biz || 'CERT';
    view.innerHTML = `
      <div class="page-head"><div><h1>🆕 v2.4 柜面新业务中心</h1>
      <div class="sub">七项 P0 补缺业务：存款证明、通知/协定存款与对私大额存单、信用卡分期/争议/调额、便民缴费、投诉工单、账户变更销户、个人定期提前支取。每笔操作自动评分并写入教师成绩册（对应任务 E31–E36）。</div></div></div>
      <div class="p0-tabs">${Object.keys(BIZ_NAME).map((b) =>
        `<button class="p0-tab ${b === P0.biz ? 'on' : ''}" data-biztab="${b}">${BIZ_ICON[b]} ${BIZ_NAME[b]}</button>`).join('')}</div>
      <div class="p0-layout">
        <section class="p0-left" id="p0FormWrap"><div class="loading">加载中…</div></section>
        <section class="p0-right">
          <div class="p0-list-head"><h3>我的业务单据</h3><button class="btn normal" data-act="refresh">刷新</button></div>
          <div id="p0List"><div class="loading">加载中…</div></div>
          <div id="p0Detail"></div>
        </section>
      </div>`;
    view.onclick = async (e) => {
      const tab = e.target.closest('[data-biztab]');
      if (tab) { P0.biz = tab.dataset.biztab; $$('.p0-tab', view).forEach((t) => t.classList.toggle('on', t === tab)); await switchBiz(view); return; }
      const goBtn = e.target.closest('[data-go]');
      if (goBtn && window.go) { go(goBtn.dataset.go); return; }
      const el = e.target.closest('[data-act]');
      if (!el) return;
      try {
        if (el.dataset.act === 'refresh') { await refreshList(view); return; }
        if (el.dataset.act === 'reloadTerms') { await loadTerms(); const w = $('#p0FormWrap'); const biz = P0.biz; w.innerHTML = `<h3>${BIZ_NAME[biz]} · 办理</h3>` + formHTML(biz); toast('存单列表已刷新', 'ok'); return; }
        if (el.dataset.act === 'submitCreate') { await submitCreate(view, el.dataset.biz, el); return; }
        if (el.dataset.act === 'openOrder') { await openDetail(view, el.dataset.id); return; }
        if (el.dataset.act === 'backList') { $('#p0Detail').innerHTML = ''; return; }
        if (el.dataset.act === 'orderAct') { await doOrderAct(view, el.dataset.id, el.dataset.a); return; }
      } catch (err) { toast(err.message || '操作失败', 'err'); }
    };
    await loadMeta();
    await loadAccounts();
    await switchBiz(view);
  };

  async function switchBiz(view) {
    const biz = P0.biz;
    if (biz === 'EWD') { try { await loadTerms(); } catch (e) { /* ignore */ } }
    const w = $('#p0FormWrap');
    if (w) w.innerHTML = `<h3>${BIZ_ICON[biz]} ${BIZ_NAME[biz]} · 办理</h3>` + formHTML(biz);
    await refreshList(view);
  }
  async function refreshList(view) {
    const box = $('#p0List');
    if (!box) return;
    box.innerHTML = '<div class="loading">加载单据…</div>';
    try {
      const items = await fetchOrders(P0.biz, false);
      box.innerHTML = items.length ? items.map(orderCard).join('') : '<div class="p0-empty">该业务暂无单据，可在左侧发起第一笔办理</div>';
    } catch (e) { box.innerHTML = `<div class="p0-empty">加载失败：${esc24(e.message)}</div>`; }
  }
  async function submitCreate(view, biz, btn) {
    const host = $('#p0FormWrap');
    const body = collectForm(host);
    body.biz_type = biz;
    if (biz === 'EWD' && !body.term_id) { toast('请先选择要支取的定期存单（可点“刷新存单”）', 'err'); return; }
    if (btn) { btn.disabled = true; }
    try {
      const o = await api('/v24/p0/create', { method: 'POST', body });
      toast('办理成功：' + o.order_no, 'ok');
      await refreshList(view);
      const d = await api('/v24/p0/detail/' + o.id);
      $('#p0Detail').innerHTML = detailHTML(d, false);
      $('#p0Detail').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    } finally { if (btn) btn.disabled = false; }
  }
  async function openDetail(view, id) {
    const d = await api('/v24/p0/detail/' + id);
    $('#p0Detail').innerHTML = detailHTML(d, false);
    $('#p0Detail').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }
  async function doOrderAct(view, id, act) {
    const payload = { act };
    $$('#p0Detail [data-af]').forEach((el) => {
      let v = el.value;
      if (el.type === 'number') v = v === '' ? null : Number(v);
      if (v !== null && v !== '') payload[el.dataset.af] = v;
    });
    const d = await api('/v24/p0/act/' + id, { method: 'POST', body: payload });
    toast('操作成功：' + (STATUS_CN[d.status] || d.status), 'ok');
    $('#p0Detail').innerHTML = detailHTML(d, false);
    refreshList(view);
  }

  /* ============================================================ 教师 / 管理员监控 */
  PAGES.p0monitor = async (view) => {
    await ensureMe();
    view.innerHTML = `
      <div class="page-head"><div><h1>🆕 P0 新业务办理监控（只读）</h1>
      <div class="sub">查看全班/全网点七项 P0 业务单据与流转留痕；学生业务步骤由系统自动评分，教师可在成绩册复核、调分与写评语。</div></div></div>
      <div class="p0-sop">
        <h3>🧭 教师如何布置 v2.4 新内容（四条通道）</h3>
        <ol>
          <li><b>布置任务：</b>在「布置任务与评分」发布 E31–E36（存款证明与新品种 / 信用卡 / 缴费投诉 / 账户销户 / 信贷担保预览 / 外汇理财预览），布置到班并设为聚焦任务；学生办理即自动评分，教师在任务看板复核。
            <div><button class="btn primary" data-go="teacher">去布置任务与评分</button></div></li>
          <li><b>班级测验与竞赛：</b>用新增 48 题（Q2401–Q2448，覆盖七项业务与合规）组卷，或用题库导入 / 新建考试 / 上传整卷 / 线下录分。
            <div><button class="btn primary" data-go="classroom">去班级测验与竞赛</button><button class="btn normal" data-go="qimport">题库批量导入</button></div></li>
          <li><b>情景实训：</b>布置 12 个新分支情景（SC-CERT、SC-NOTICE-CD、SC-CREDIT-DISPUTE、SC-BILLER、SC-COMPLAINT、SC-INHERIT、SC-CORP-ACCT、SC-GUARANTEE、SC-MORTGAGE、SC-FX、SC-WEALTH、SC-CASH-POOL），及格自动回写 E31–E36。
            <div><button class="btn primary" data-go="scenarios">去情景实训</button></div></li>
          <li><b>一键开课包：</b>在「开课包与成绩册」应用《v2.4 P0柜面新业务实训开课包（七项补缺·教学三件套）》，一键发布 E31–E36。
            <div><button class="btn primary" data-go="gradebook">去开课包与成绩册</button><button class="btn normal" data-go="learn">学习内容预览（第17–26章）</button></div></li>
        </ol>
      </div>
      <div class="p0-filters">
        <label>业务类型</label><select id="mBiz"><option value="">全部</option>${Object.keys(BIZ_NAME).map((b) => `<option value="${b}">${BIZ_NAME[b]}</option>`).join('')}</select>
        <label>状态</label><select id="mStatus"><option value="">全部</option>${Object.keys(STATUS_CN).map((s) => `<option value="${s}">${STATUS_CN[s]}</option>`).join('')}</select>
        <button class="btn primary" id="mSearch">查询</button>
        <button class="btn normal" id="mReset">重置</button>
        <span style="flex:1"></span><button class="btn normal" id="mRefresh">刷新</button>
      </div>
      <div class="p0-stat" id="mStat"></div>
      <div id="mTableWrap"><div class="loading">加载中…</div></div>
      <div id="mDetail"></div>`;
    view.onclick = async (e) => {
      try {
        const g = e.target.closest('[data-go]');
        if (g && window.go) { go(g.dataset.go); return; }
        const row = e.target.closest('tr[data-id]');
        if (row) {
          const d = await api('/v24/p0/detail/' + row.dataset.id);
          $('#mDetail').innerHTML = detailHTML(d, true);
          $('#mDetail').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
      } catch (err) { toast(err.message || '详情加载失败', 'err'); }
    };
    $('#mSearch').onclick = () => monLoad(view);
    $('#mRefresh').onclick = () => monLoad(view);
    $('#mReset').onclick = () => { $('#mBiz').value = ''; $('#mStatus').value = ''; monLoad(view); };
    $('#mBiz').onchange = () => monLoad(view);
    $('#mStatus').onchange = () => monLoad(view);
    await monLoad(view);
  };

  async function monLoad(view) {
    const biz = $('#mBiz').value, status = $('#mStatus').value;
    const q = new URLSearchParams();
    if (biz) q.set('biz_type', biz);
    if (status) q.set('status', status);
    q.set('size', '200'); q.set('all', '1');
    const wrap = $('#mTableWrap');
    wrap.innerHTML = '<div class="loading">加载中…</div>';
    let items = [];
    try { items = (await api('/v24/p0/list?' + q.toString())).items || []; }
    catch (e) { wrap.innerHTML = `<div class="p0-empty">加载失败：${esc24(e.message)}</div>`; return; }
    const cnt = {};
    items.forEach((o) => { cnt[o.status] = (cnt[o.status] || 0) + 1; });
    $('#mStat').innerHTML = `<div class="c">单据总数<b>${items.length}</b></div>` +
      Object.keys(cnt).map((s) => `<div class="c">${STATUS_CN[s] || s}<b>${cnt[s]}</b></div>`).join('');
    if (!items.length) { wrap.innerHTML = '<div class="p0-empty">当前筛选下暂无单据</div>'; return; }
    wrap.innerHTML = `<table class="p0-table"><thead><tr>
      <th>单号</th><th>业务</th><th>摘要</th><th>金额</th><th>状态</th><th>经办学生</th><th>营业日</th><th>时间</th></tr></thead><tbody>` +
      items.map((o) => `<tr class="clickable" data-id="${o.id}">
        <td style="white-space:nowrap">${esc24(o.order_no)}</td>
        <td style="white-space:nowrap">${esc24(o.icon || BIZ_ICON[o.biz_type] || '')} ${esc24(o.biz_name)}${o.sub_type ? '<br><span style="color:#94a3b8">' + esc24(SUB_CN[o.sub_type] || o.sub_type) + '</span>' : ''}</td>
        <td>${esc24(o.title || '')}</td>
        <td style="white-space:nowrap">¥${money2(o.amount)}${o.fee ? '<br><span style="color:#94a3b8">费¥' + money2(o.fee) + '</span>' : ''}</td>
        <td>${statusBadge(o.status)}</td>
        <td style="white-space:nowrap">${esc24(o.operator_name || '')}</td>
        <td style="white-space:nowrap">${esc24(o.business_date || '')}</td>
        <td style="white-space:nowrap;color:#94a3b8">${esc24((o.created_at || '').replace('T', ' ').slice(5, 16))}</td>
      </tr>`).join('') + `</tbody></table>`;
  }

  /* ============================================================ 导航注入 */
  function injectNav() {
    if (typeof NAV === 'undefined' || !NAV) return;
    const stu = NAV.student.find((g) => g.group === '柜面业务');
    if (stu && !stu.items.some((i) => i[0] === 'p0center')) {
      stu.items.push(['p0center', 'v2.4 柜面新业务中心', '🆕']);
    }
    const tea = NAV.teacher.find((g) => g.group === '业务监控（只读）');
    if (tea && !tea.items.some((i) => i[0] === 'p0monitor')) {
      tea.items.push(['p0monitor', 'P0新业务办理监控', '🆕']);
    }
    const adm = NAV.admin.find((g) => g.group === '业务监控');
    if (adm && !adm.items.some((i) => i[0] === 'p0monitor')) {
      adm.items.push(['p0monitor', 'P0新业务监控', '🆕']);
    }
    NAV.student.forEach((g) => g.items.forEach((it) => {
      if (it[0] === 'learn') it[1] = '学习中心（26章）';
      if (it[0] === 'handbook') it[1] = '学习手册（26章查阅）';
    }));
    if (typeof ROUTE_TITLES !== 'undefined' && ROUTE_TITLES) Object.assign(ROUTE_TITLES, {
      p0center: 'v2.4 柜面新业务中心', p0monitor: 'P0 新业务办理监控'
    });
  }
  injectNav();
  setTimeout(() => { try { if (typeof buildNav === 'function' && typeof S !== 'undefined' && S && S.me) buildNav(); } catch (e) { /* ignore */ } }, 500);
})();
