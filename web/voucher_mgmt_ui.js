/* 商业银行综合业务仿真实训平台 v1.5 — 凭证管理前端模块（原生 JS，挂载到全局 PAGES） */
'use strict';

const VM = {
  group: 'chq', action: 'SELL', pwdMode: 'PWD_CHANGE',
  info: null, features: [], accItems: [],
  idem: '', keepMediaId: '', keepCardId: '',
  idVerified: true, sealVerified: false,
  ledgerTab: 'reconcile', busy: false,
};

const VM_GROUPS = [
  {
    key: 'media', title: '存折与存单', badge: '4 项业务', items: [
      { action: 'LOSS', label: '存折/存单挂失', short: '介质挂失' },
      { action: 'UNLOSS_KEEP', label: '解挂（保留原介质）', short: '保留原介质解挂' },
      { action: 'UNLOSS_REPLACE', label: '解挂并换发新介质', short: '解挂换发' },
      { action: 'CHANGE_CERT', label: '更换存单（破损/信息不清）', short: '换存单' },
    ],
  },
  {
    key: 'chq', title: '支票管理', badge: '6 项业务', items: [
      { action: 'SELL', label: '支票领用出售', short: '支票出售' },
      { action: 'SELL_CANCEL', label: '取消出售（冲正退费）', short: '取消出售' },
      { action: 'LOSS', label: '支票挂失止付', short: '支票挂失' },
      { action: 'UNLOSS', label: '支票解除挂失', short: '支票解挂' },
      { action: 'VERIFY', label: '支票核销 / 缴回作废', short: '支票核销' },
      { action: 'VERIFY_CANCEL', label: '取消核销（核销撤销）', short: '取消核销' },
    ],
  },
  {
    key: 'card', title: '银行卡与密码', badge: '5 项业务', items: [
      { action: 'CHANGE', label: '正常换卡（换发新卡）', short: '正常换卡' },
      { action: 'LOSS', label: '银行卡挂失', short: '卡挂失' },
      { action: 'UNLOSS_KEEP', label: '不换号解挂（验原密码）', short: '不换号解挂' },
      { action: 'UNLOSS_REPLACE', label: '挂失补卡（解挂换号）', short: '挂失补卡' },
      { action: 'PWD', label: '交易密码管理（改密/重置）', short: '密码管理' },
    ],
  },
  { key: 'ledger', title: '重空台账与盘点', badge: '9011 表外', items: [] },
];

const VM_VT_NAMES = { CHQ_CASH: '现金支票', CHQ_TRANS: '转账支票', PASSBOOK: '存折', DEP_CERT: '定期存单', DEBIT_CARD: '借记卡成品卡' };
const VM_STATUS_CN = {
  NORMAL: '正常', LOST: '挂失中', VOID: '已作废', SOLD: '在外未销', LOST_HOLD: '挂失止付中',
  VERIFIED: '已核销', RETURNED_VOID: '已退回/注销', INACTIVE: '未激活', CANCELLED: '已作废/销卡',
  FROZEN: '冻结', PRE_OPEN: '预开户（未激活）', CLOSED: '已销户', ACTIVE: '有效挂失中', UNLOSS_KEEP: '已解挂', REPLACED: '已换发', UNLOSS: '已解挂',
};

function vmIdem() {
  try { return crypto.randomUUID(); } catch (e) { return 'vm-' + Date.now() + '-' + Math.random().toString(36).slice(2, 10); }
}
function vmSt(v) { return `<span class="tag ${v === 'NORMAL' || v === 'SOLD' ? 'ok' : (v === 'LOST' || v === 'LOST_HOLD' || v === 'FROZEN' ? 'warn' : (v === 'VOID' || v === 'VERIFIED' || v === 'CANCELLED' ? '' : 'info'))}">${esc(VM_STATUS_CN[v] || v || '—')}</span>`; }
function vmGroupObj() { return VM_GROUPS.find((g) => g.key === VM.group) || VM_GROUPS[1]; }
function vmCurrentAction() {
  if (VM.group === 'card' && VM.action === 'PWD') return VM.pwdMode;
  return VM.action;
}
function vmIsTeacher() { return ((S.me && (S.me.scope || '').toUpperCase()) === 'TEACHER') || (S.me && S.me.role === 'TEACHER'); }

async function vmLoadAccount(query) {
  const params = new URLSearchParams(query || {});
  const info = await api('/voucher-mgmt/account-info?' + params.toString());
  VM.info = info;
  VM.idem = vmIdem();
  VM.idVerified = true;
  VM.sealVerified = false;
  return info;
}

function vmPickDefaultQuery() {
  if (VM.info && VM.info.account_no) return { account_no: VM.info.account_no };
  const f = (VM.features || []).find((x) => x.label.includes('个人活期')) || (VM.features || [])[0];
  return { account_no: f ? f.account_no : '629000000000000001' };
}

PAGES.voucherMgmt = async (view) => {
  if (!VM.features.length || !VM.accItems.length) {
    const al = await api('/voucher-mgmt/account-list');
    VM.features = al.features || [];
    VM.accItems = al.items || [];
  }
  if (!VM.info) await vmLoadAccount(vmPickDefaultQuery());

  view.innerHTML = `
    <div class="page-head">
      <div><h1>凭证管理 <span class="vm-ver">v1.5</span></h1>
        <div class="sub">存折存单 · 支票领用/出售/挂失/核销 · 银行卡与交易密码 · 9011 表外台账与盘点勾稽（独立模块，不影响原菜单与流水）</div></div>
      <span class="spacer"></span>
      <span class="vm-stamp-mini">模拟教学专用</span>
    </div>
    ${vmIsTeacher() ? '<div class="alert warn vm-teacher-banner">教师只读模式：您可以查询账户、客户介质、卡状态、台账与勾稽结果；按教学规则，教师身份不能提交任何柜面业务（服务端同步强制 403 拦截）。</div>' : ''}
    <div class="card vm-quickbar">
      <div class="inline wrap gap8">
        <span class="small muted" style="font-weight:600">示例账户一键载入：</span>
        ${VM.features.map((f) => `<button class="btn sm ${VM.info && VM.info.account_no === f.account_no ? 'primary' : ''}" data-vmquick="${esc(f.account_no)}">${esc(f.label)}</button>`).join('')}
        <button class="btn sm" data-vmquick="629000000000000001">预开户演示账号（6290…0001）</button>
      </div>
      <form class="inline mt8" id="vmSearchForm">
        <input id="vmSearchInput" list="vmAccDatalist" placeholder="输入账号 / 银行卡号 / 客户号查询（如 C900001）" style="width:340px;max-width:100%">
        <datalist id="vmAccDatalist">${VM.accItems.map((a) => `<option value="${esc(a.account_no)}">${esc(a.customer_name)} · ${esc(a.status_label)} · 余额 ${money(a.balance)}</option>`).join('')}</datalist>
        <button class="btn primary sm" type="submit">查询账户与凭证</button>
        <button class="btn sm" type="button" id="vmReloadBtn">刷新当前账户</button>
      </form>
    </div>
    <div class="vm-layout">
      <div id="vmSide"></div>
      <div id="vmMain"></div>
    </div>`;

  view.querySelectorAll('[data-vmquick]').forEach((b) => {
    b.onclick = async () => {
      try { await vmLoadAccount({ account_no: b.dataset.vmquick }); renderVmSide(); renderVmMain(); }
      catch (e) { toast(e.message, 'err'); }
    };
  });
  $('#vmSearchForm').onsubmit = async (e) => {
    e.preventDefault();
    const q = $('#vmSearchInput').value.trim();
    if (!q) return toast('请输入账号、卡号或客户号', 'err');
    try { await vmLoadAccount({ account_no: q }); renderVmSide(); renderVmMain(); }
    catch (e2) {
      try { await vmLoadAccount({ card_no: q }); renderVmSide(); renderVmMain(); }
      catch (e3) {
        try { await vmLoadAccount({ customer_no: q }); renderVmSide(); renderVmMain(); }
        catch (e4) { toast(e.message, 'err'); }
      }
    }
  };
  $('#vmReloadBtn').onclick = async () => {
    try { await vmLoadAccount({ account_id: String(VM.info.account_id) }); renderVmSide(); renderVmMain(); toast('已刷新最新账户与凭证状态'); }
    catch (e) { toast(e.message, 'err'); }
  };

  renderVmSide();
  renderVmMain();
};

function renderVmSide() {
  const host = $('#vmSide');
  if (!host || !VM.info) return;
  const a = VM.info;
  const cp = a.cheque_params || {};
  const cs = a.cheque_summary || {};
  host.innerHTML = `
    <div class="card">
      <div class="hd"><h3>客户与账户信息</h3>${vmSt(a.status)}</div>
      <div class="bd">
        <div class="vm-cust-name">${esc(a.customer_name || '—')} <span class="small muted">${esc(a.customer_code || '')}</span></div>
        <div class="small muted mb8">${esc(a.customer_type === 'ENTERPRISE' || a.customer_type === 'CORPORATE' ? '对公客户' : '个人客户')} · 证件 ${esc(a.cert_no_masked || '—')} · 风险 ${esc(a.risk_level || '—')}</div>
        <dl class="kv vm-kv">
          <dt>账号</dt><dd class="mono">${esc(a.account_no)}</dd>
          <dt>账户类型</dt><dd>${esc(a.type_label || a.type)} · ${esc(a.class_label || '')}</dd>
          <dt>账户余额</dt><dd><b class="vm-money">${money(a.balance)}</b> 元</dd>
          <dt>可用 / 冻结</dt><dd>${money(a.available)} / ${money(a.frozen)} 元</dd>
          ${a.type === 'TIME' ? `<dt>年利率 / 起息日</dt><dd>${Number(a.rate_percent || 0).toFixed(2)}% / ${esc(a.value_date || a.open_date || '—')}</dd>` : ''}
          <dt>开户日期</dt><dd>${esc(a.open_date || '—')}</dd>
        </dl>
        ${a.status === 'PRE_OPEN' ? `<div class="alert warn small mt8">当前为<b>预开户（PRE_OPEN）</b>账户：直接出售支票会被系统拦截并记步骤失分，请先点击右侧“预开户激活”办理正式启用。</div>
          ${vmIsTeacher() ? '' : '<button class="btn primary mt8 w100" id="vmActivateBtn">办理预开户激活（转 NORMAL）</button>'}` : ''}
      </div>
    </div>
    <div class="card mt12">
      <div class="hd"><h3>存折 / 存单介质</h3><span class="spacer"></span><span class="small muted">${(a.media || []).length} 件</span></div>
      <div class="bd tight">${table([
        { title: '介质号', render: (r) => `<span class="mono">${esc(r.media_no)}</span>` },
        { title: '类型', render: (r) => esc(r.media_type_label || r.media_type) },
        { title: '状态', render: (r) => `${vmSt(r.status)}${r.pledged ? '<br><span class="tag bad">已质押</span>' : ''}` },
      ], a.media || [], { empty: '暂无介质记录' })}</div>
    </div>
    <div class="card mt12">
      <div class="hd"><h3>银行卡（密码哈希已脱敏）</h3><span class="spacer"></span><span class="small muted">${(a.cards || []).length} 张</span></div>
      <div class="bd tight">${table([
        { title: '卡号', render: (r) => esc(r.card_masked || r.card_no) },
        { title: '状态 / 密码锁', render: (r) => `${vmSt(r.status)}${r.pwd_locked ? '<br><span class="tag bad">密码已锁定</span>' : `<br><span class="small muted">错${r.fail_count || 0}次</span>`}` },
      ], a.cards || [], { empty: '该账户暂无银行卡' })}</div>
    </div>
    <div class="card mt12">
      <div class="hd"><h3>客户支票持有汇总</h3></div>
      <div class="bd small">
        <div class="flex vm-sumrow"><span>在外未销</span><b>${Object.values(cs).reduce((s, x) => s + (x.outstanding || 0), 0)} 份</b><span>挂失止付</span><b>${Object.values(cs).reduce((s, x) => s + (x.lost_hold || 0), 0)} 份</b></div>
        <div class="small muted mt8">提示：预留印鉴核验通过后，在本账户查询结果中有效；支票出售与密码重置均需现场核验标识。</div>
      </div>
    </div>`;
  const actBtn = $('#vmActivateBtn', host);
  if (actBtn) actBtn.onclick = async () => {
    if (actBtn.disabled) return;
    actBtn.disabled = true;
    try {
      const r = await api('/voucher-mgmt/account-activate', { method: 'POST', body: { account_id: a.account_id, idem_key: vmIdem(), reason: '预开户资料审核通过，正式激活' } });
      openVmReceipt(r);
      await vmLoadAccount({ account_id: String(a.account_id) });
      renderVmSide(); renderVmMain();
    } catch (e) { toast(e.message, 'err'); actBtn.disabled = false; }
  };
}

function renderVmMain() {
  const host = $('#vmMain');
  if (!host) return;
  host.innerHTML = `
    <div class="card">
      <div class="vm-group-tabs">
        ${VM_GROUPS.map((g) => `<button type="button" class="vm-gtab ${VM.group === g.key ? 'active' : ''}" data-vmgroup="${g.key}">${esc(g.title)}<span class="vm-gbadge">${esc(g.badge)}</span></button>`).join('')}
      </div>
      ${VM.group !== 'ledger' ? `<div class="vm-sub-tabs">
        ${vmGroupObj().items.map((it) => `<button type="button" class="vm-stab ${VM.action === it.action ? 'active' : ''}" data-vmaction="${it.action}">${esc(it.label)}</button>`).join('')}
      </div>` : ''}
      <div class="bd" id="vmBody"></div>
    </div>`;
  host.querySelectorAll('[data-vmgroup]').forEach((b) => {
    b.onclick = () => {
      VM.group = b.dataset.vmgroup;
      VM.action = vmGroupObj().items[0] ? vmGroupObj().items[0].action : 'SELL';
      VM.idem = vmIdem();
      renderVmMain();
    };
  });
  host.querySelectorAll('[data-vmaction]').forEach((b) => {
    b.onclick = () => {
      VM.action = b.dataset.vmaction;
      VM.idem = vmIdem();
      renderVmForm();
    };
  });
  if (VM.group === 'ledger') renderVmLedger();
  else renderVmForm();
}

function vmFeeOptions(defFee, showFee = true) {
  return `
    <div class="field"><label>收费方式</label><select id="vf_fee_method" class="vf-inp" data-k="fee_method">
      <option value="ACCOUNT">扣客户账户（ACCOUNT）</option><option value="CASH">收客户现金（CASH）</option></select></div>
    ${showFee ? `<div class="field"><label>手续费/工本费（元，留空按默认）</label><input id="vf_fee" class="vf-inp" data-k="fee" type="number" min="0" step="0.01" placeholder="默认 ${money(defFee)} 元"></div>` : ''}`;
}

function renderVmForm() {
  const box = $('#vmBody');
  if (!box || !VM.info) return;
  const a = VM.info;
  const cp = a.cheque_params || {};
  const act = vmCurrentAction();
  const isCardPwd = VM.group === 'card' && VM.action === 'PWD';
  let title = '', desc = '';
  const items = vmGroupObj().items;
  const cur = items.find((it) => it.action === VM.action);
  title = isCardPwd ? (VM.pwdMode === 'PWD_CHANGE' ? '交易密码修改（验原密码）' : '密码挂失重置（主管授权）') : (cur ? cur.label : '');
  const descMap = {
    SELL: '默认按整本（每本 ' + (cp.per_book || 25) + ' 份）出售；号段自动联动起讫号，强制身份证核验与预留印鉴核验，全程幂等防重复提交。',
    SELL_CANCEL: '仅当日已入账、且号段内全部支票均保持“在外未销”状态的原出售可撤销；一旦部分支票已挂失/兑付/核销，整笔拒绝取消。须主管授权（授权人≠经办人）。',
    UNLOSS_KEEP: '仅解除挂失状态，保留原存折/存单号码与原介质效力，不消耗新库存。',
    UNLOSS_REPLACE: '原介质作废，从可用库存领用新介质；继承原起息日、利率、存期、到期日，账户本金余额不变。',
    CHANGE_CERT: '适用于正常未质押的定期/储蓄存单；存折不可走本项，质押存单禁止换发。',
    UNLOSS: '解挂后恢复“在外未销（SOLD）”或按选择作废，绝不退回银行可用库存（STOCK）。司法挂失/法院止付解挂必须选择法院裁定并填写生效法律文书号。',
    VERIFY: '正常兑付销号或缴回作废只减少客户“在外未销”台账，不增加柜员可用库存、不产生本金会计分录。',
    VERIFY_CANCEL: '恢复该笔核销对应支票为核销前状态；须同日、原状态已入账、主管授权并填写不少于 5 字原因（不冲减客户本金）。',
    PWD_CHANGE: '输入原 6 位交易密码核验通过后改密；新密码须为 6 位非弱密码数字，成功后错误计数清零。密码连续错 3 次将锁定。',
    PWD_RESET: '原密码遗忘或被锁定时的唯一解锁途径：需本人证件核验 + 主管授权（chief01 / Bank@123）+ 新强密码；不解除卡片挂失或账户冻结。',
  };
  desc = descMap[act] || '银行卡换卡/补卡/挂失业务，原卡与换发记录全程可追溯；密码仅加盐哈希保存。';

  const mediaOpts = (filterFn) => (a.media || []).filter(filterFn || (() => true)).map((m) =>
    `<option value="${m.id}" data-no="${esc(m.media_no)}" ${String(VM.keepMediaId || '') === String(m.id) ? 'selected' : ''}>${esc(m.media_no)} · ${esc(m.media_type_label)} · ${esc(m.status_label)}</option>`).join('');
  const cardOpts = (a.cards || []).filter((c) => c.status !== 'CANCELLED').map((c) =>
    `<option value="${c.id}" ${String(VM.keepCardId || '') === String(c.id) ? 'selected' : ''}>${esc(c.card_masked || c.card_no)} · ${esc(c.status_label)}${c.pwd_locked ? ' · 密码锁定' : ''}</option>`).join('');

  let html = '';
  if (isCardPwd) {
    html += `<div class="inline mb12"><label class="radio-pill"><input type="radio" name="vmPwdMode" value="PWD_CHANGE" ${VM.pwdMode === 'PWD_CHANGE' ? 'checked' : ''}> 密码修改（验原密码）</label>
      <label class="radio-pill"><input type="radio" name="vmPwdMode" value="PWD_RESET" ${VM.pwdMode === 'PWD_RESET' ? 'checked' : ''}> 密码挂失重置（主管授权解锁）</label></div>`;
  }
  html += `<div class="vm-form-head"><h3 style="margin:0">${esc(title)}</h3><span class="tag info">${esc(a.account_no)} · ${esc(a.customer_name)}</span></div>
    <div class="alert info small mt8 mb14">${esc(desc)}</div>`;

  const F = (label, inner, full) => `<div class="field ${full ? 'full' : ''}"><label>${label}</label>${inner}</div>`;
  let fields = '';

  if (VM.group === 'media') {
    const fns = {
      LOSS: (m) => m.status === 'NORMAL',
      UNLOSS_KEEP: (m) => m.status === 'LOST',
      UNLOSS_REPLACE: (m) => m.status === 'LOST',
      CHANGE_CERT: (m) => (m.media_type === 'DEPOSIT_CERT' || m.media_type === 'SAVING_CERT') && m.status === 'NORMAL',
    };
    fields += F('选择办理介质（存折/存单）', `<select id="vf_media_id" data-k="media_id">${mediaOpts(fns[act]) || '<option value="">无符合当前操作的介质</option>'}</select>`);
    if (act === 'LOSS') {
      fields += F('挂失范围', '<select id="vf_loss_scope" data-k="loss_scope"><option value="MEDIA">仅介质挂失</option><option value="MEDIA_AND_PASSWORD">介质挂失 + 同步锁定交易密码</option></select>')
        + F('挂失原因', '<input data-k="reason" value="客户存折/存单遗失">');
    } else if (act === 'UNLOSS_REPLACE' || act === 'CHANGE_CERT') {
      fields += F('指定新介质号（留空自动取库存首份）', `<input data-k="new_media_no" placeholder="留空自动分配 ${esc(a.stock_suggestions && a.stock_suggestions.PASSBOOK ? a.stock_suggestions.PASSBOOK.start_no : '库存')} 等可用库存">`)
        + (act === 'CHANGE_CERT' ? F('换存单原因 *', '<select id="vf_change_reason" data-k="change_reason"><option value="存单破损换发">存单破损换发</option><option value="票面信息不清换发">票面信息不清换发</option><option value="银行凭证改版换发">银行凭证改版换发</option></select>') : '');
    }
    if (act === 'LOSS') {
      fields += `<div class="field full"><label class="chk"><input type="checkbox" id="vf_is_proxy"> 代理人代办挂失（须登记代理人证件与授权委托书）</label></div>
        <div class="field" id="vmProxyNo" style="display:none"><label>代理人证件号码</label><input data-k="proxy_cert_no"></div>
        <div class="field full" id="vmProxyL" style="display:none"><label class="chk"><input type="checkbox" id="vf_proxy_letter" data-k="proxy_letter_confirmed"> 已收到客户授权委托书</label></div>`;
    }
  } else if (VM.group === 'chq') {
    if (act === 'SELL') {
      fields += F('支票种类', `<select id="vf_type_code" data-k="type_code"><option value="CHQ_CASH">现金支票（CHQ_CASH）${a.category === 'CORPORATE' && (a.account_class || 'GENERAL') !== 'BASIC' ? '——对公非基本户禁售' : ''}</option><option value="CHQ_TRANS">转账支票（CHQ_TRANS）</option></select>`)
        + F('起号（start_no）', `<input data-k="start_no" id="vf_start_no" value="${esc((a.stock_suggestions.CHQ_CASH || {}).start_no || '')}" class="mono">`)
        + F('讫号（end_no）', `<input data-k="end_no" id="vf_end_no" value="${esc((a.stock_suggestions.CHQ_CASH || {}).end_no || '')}" class="mono">`)
        + F('份数（qty，联动计算）', `<input data-k="qty" id="vf_qty" type="number" min="1" value="${(a.stock_suggestions.CHQ_CASH || {}).qty || cp.per_book || 25}">`)
        + F('工本费（元/笔）', `<input data-k="cost" id="vf_cost" type="number" min="0" step="0.01" value="${cp.cost_per_book || 1}">`)
        + F('手续费（元/笔）', `<input data-k="fee" id="vf_fee_only" type="number" min="0" step="0.01" value="${cp.fee_per_book || 1}">`)
        + F('收费方式', '<select data-k="fee_method"><option value="ACCOUNT">扣客户账户</option><option value="CASH">收客户现金</option></select>');
    } else if (act === 'SELL_CANCEL') {
      const sells = (a.sell_history || []).filter((t) => t.type === 'VCH_CHQ_SELL');
      fields += F('选择原出售交易流水 *', `<select data-k="original_txn_id">${sells.map((t) => `<option value="${t.id}">${esc(t.txn_no)} · ${esc(t.business_date)} · 手续费 ${money(t.fee)} 元 · ${t.status === 'POSTED' ? '已入账' : t.status}</option>`).join('') || '<option value="">暂无可撤销的原出售流水（请先在“支票出售”办理一笔）</option>'}</select>`, true)
        + F('取消原因 *', '<input data-k="reason" placeholder="例如：客户填错领购数量申请撤销出售">')
        + F('退回支票处理方式', '<select data-k="disposition"><option value="STOCK">收回实物并退回可用库存（STOCK）</option><option value="VOID">收回实物并直接作废（VOID）</option></select>')
        + `<div class="field full"><label class="chk"><input type="checkbox" id="vf_paper_returned" data-k="paper_returned" checked> 已确认收回客户手中该批全部空白支票实物（必核）</label></div>`;
    } else if (act === 'LOSS') {
      fields += F('支票号码（多张用逗号/空格分隔）', '<input data-k="voucher_nos_text" id="vf_chq_nos" class="mono" placeholder="例如 10000001 或 10000001,10000002">')
        + F('票面金额（元，选填）', '<input data-k="face_amount" type="number" min="0" step="0.01" placeholder="0.00">')
        + F('收款人（选填）', '<input data-k="payee_name" placeholder="可留空">')
        + F('挂失原因', '<input data-k="reason" value="客户遗失空白支票">')
        + F('手续费（元）', `<input data-k="fee" type="number" min="0" step="0.01" placeholder="默认 ${cp.loss_fee || 10}">`);
    } else if (act === 'UNLOSS') {
      fields += F('挂失止付单号（优先，或填下方支票号）', `<select data-k="loss_no" id="vf_loss_no"><option value="">按支票号码选择</option>${(a.losses || []).filter((l) => l.biz_kind === 'CHEQUE' && l.status === 'ACTIVE').map((l) => `<option value="${esc(l.loss_no)}">${esc(l.loss_no)}（${esc(l.voucher_no)}）</option>`).join('')}</select>`)
        + F('或填写支票号码', '<input data-k="voucher_nos_text" class="mono" placeholder="多个用逗号分隔">')
        + F('解挂依据', '<select id="vf_basis" data-k="basis"><option value="RECOVER">客户找回原票申请解挂</option><option value="COURT">法院裁定解除（司法/法院止付必选）</option></select>')
        + F('生效法律文书号（法院裁定时必填）', '<input data-k="court_doc_no" placeholder="如 （2026）陕01民初123号">')
        + F('解挂后处理', '<select data-k="after_action"><option value="RESTORE">恢复在外未销（SOLD，不回库）</option><option value="VOID">直接作废处理（不回库）</option></select>');
    } else if (act === 'VERIFY') {
      fields += F('核销支票号码 *（多张逗号分隔）', '<input data-k="voucher_nos_text" class="mono" placeholder="输入在外未销的支票号码">')
        + F('核销原因', '<select data-k="verify_reason"><option value="PAYMENT">正常兑付销号</option><option value="RETURN_VOID">客户缴回未用作废</option><option value="ACCOUNT_CLOSE">销户缴回注销</option><option value="COURT_VOID">法院裁定失效注销</option><option value="OTHER_VOID">其他经审批作废</option></select>')
        + F('关联付款交易号/ID（正常兑付选填）', '<input data-k="ref_payment_txn_id" placeholder="已入账付款流水号，校验存在且已入账">');
    } else if (act === 'VERIFY_CANCEL') {
      const vs = (a.verify_history || []).filter((t) => t.type === 'VCH_CHQ_VERIFY');
      fields += F('选择原核销流水 *', `<select data-k="original_txn_id">${vs.map((t) => `<option value="${t.id}">${esc(t.txn_no)} · ${esc(t.business_date)} · 费用 ${money(t.fee)} 元</option>`).join('') || '<option value="">暂无历史核销流水（请先在“支票核销”办理一笔）</option>'}</select>`, true)
        + F('取消核销原因（不少于 5 字）', '<input data-k="reason" value="核销录入错误，申请撤销该笔核销">');
    }
    if (act !== 'SELL') {
      fields += vmFeeOptions(act === 'LOSS' ? (cp.loss_fee || 10) : 0, act === 'LOSS').replace('id="vf_fee_method"', 'id="vf_fee_method"');
      // 移除重复的 SELL 专用控件无影响
    }
  } else if (VM.group === 'card') {
    fields += F('选择银行卡', `<select id="vf_card_id" data-k="card_id">${cardOpts || '<option value="">该账户暂无可用银行卡</option>'}</select>`);
    if (act === 'CHANGE' || act === 'UNLOSS_REPLACE') {
      fields += F('指定新卡号（16 位数字，留空自动领用）', '<input data-k="new_card_no" class="mono" placeholder="留空自动从成品卡库存领用">')
        + F('新卡激活方式', '<select data-k="activation_mode"><option value="IMMEDIATE">即时激活可用（NORMAL）</option><option value="SELF">客户自激活（INACTIVE）</option></select>')
        + vmFeeOptions(cp.card_change_cost || 10, true);
    } else if (act === 'LOSS') {
      fields += vmFeeOptions(cp.card_loss_fee || 5, true) + F('挂失原因', '<input data-k="reason" value="客户银行卡遗失">');
    } else if (act === 'UNLOSS_KEEP') {
      fields += F('原交易密码 *', '<input type="password" inputmode="numeric" maxlength="6" autocomplete="off" data-k="old_password" placeholder="6 位数字原密码">')
        + vmFeeOptions(0, true);
    }
  }

  // 密码类专属输入
  if (act === 'PWD_CHANGE' || act === 'PWD_RESET' || act === 'PWD') {
    if (act === 'PWD_CHANGE') fields += F('原交易密码 *', '<input type="password" inputmode="numeric" maxlength="6" autocomplete="off" data-k="old_password">');
    fields += F('新交易密码（6 位强密码）*', '<input type="password" inputmode="numeric" maxlength="6" autocomplete="off" data-k="new_password" placeholder="如 258369，不能 123456/111111">')
      + F('确认新交易密码 *', '<input type="password" inputmode="numeric" maxlength="6" autocomplete="off" data-k="confirm_password">');
  }

  // 授权框
  if (act === 'SELL_CANCEL' || act === 'VERIFY_CANCEL' || act === 'PWD_RESET') {
    fields += `<div class="field full"><div class="vm-auth-box"><b>主管现场授权（授权人≠经办人）</b><div class="small muted">课堂演示可填：会计主管账号 chief01，密码 Bank@123（若当前经办人就是 chief01，请换 teller01 经办或换其他主管）。</div></div></div>`
      + F('主管授权账号 *', '<input data-k="supervisor_username" placeholder="chief01" autocomplete="off">')
      + F('主管授权密码 *', '<input type="password" data-k="supervisor_password" placeholder="Bank@123" autocomplete="off">');
  }

  // 核验复选框
  if (act === 'LOSS' || act === 'SELL' || act === 'PWD_RESET') {
    fields += `<div class="field full"><div class="vm-verify-row">
      <label class="chk"><input type="checkbox" id="vf_id_verified" checked> 已核验客户本人有效身份证件</label>
      ${act === 'SELL' ? '<label class="chk"><input type="checkbox" id="vf_seal_verified"> 已完成预留印鉴/密码器核验</label><button type="button" class="btn sm" id="vfSealBtn">预留印鉴核验</button>' : ''}
    </div></div>`;
  }

  html += `<div class="vm-form-grid">${fields}</div>`;

  // 实时业务预览面板
  html += `<div class="vm-preview" id="vmLivePreview"></div>`;

  if (!vmIsTeacher()) {
    html += `<div class="vm-submit-bar">
      <button type="button" class="btn primary lg" id="vmSubmitBtn">提交办理</button>
      <button type="button" class="btn" id="vmResetFormBtn">重置本表单</button>
      <span class="small muted">提交幂等键：${esc(VM.idem.slice(0, 18))}…（防连点、防重复扣费）</span>
    </div>`;
  } else {
    html += `<div class="alert info mt12">教师只读：提交入口已隐藏。若直接调用接口提交，后端会返回 403 READONLY_ROLE。</div>`;
  }

  box.innerHTML = html;

  // 事件绑定
  box.querySelectorAll('input[name="vmPwdMode"]').forEach((r) => {
    r.onchange = () => { VM.pwdMode = r.value; VM.idem = vmIdem(); renderVmForm(); };
  });
  const proxyChk = $('#vf_is_proxy', box);
  if (proxyChk) proxyChk.onchange = () => {
    $('#vmProxyNo', box).style.display = proxyChk.checked ? '' : 'none';
    $('#vmProxyL', box).style.display = proxyChk.checked ? '' : 'none';
  };
  const sealBtn = $('#vfSealBtn', box);
  if (sealBtn) sealBtn.onclick = () => {
    VM.sealVerified = true;
    $('#vf_seal_verified', box).checked = true;
    toast('预留印鉴核验通过：印模比对一致（模拟教学核验），核验记录已就绪');
    updateVmPreview();
  };
  const tc = $('#vf_type_code', box);
  if (tc) tc.onchange = () => {
    const sug = (a.stock_suggestions || {})[tc.value] || {};
    $('#vf_start_no', box).value = sug.start_no || '';
    $('#vf_end_no', box).value = sug.end_no || '';
    $('#vf_qty', box).value = sug.qty || cp.per_book || 25;
    updateVmPreview();
  };
  const sInp = $('#vf_start_no', box), eInp = $('#vf_end_no', box), qInp = $('#vf_qty', box);
  const qtyCalc = (s, e) => {
    const si = parseInt(s, 10), ei = parseInt(e, 10);
    if (!isNaN(si) && !isNaN(ei) && ei >= si) return String(ei - si + 1);
    return '';
  };
  if (sInp && eInp) {
    sInp.oninput = () => { if (eInp.value && qInp) qInp.value = qtyCalc(sInp.value, eInp.value); updateVmPreview(); };
    eInp.oninput = () => { if (sInp.value && qInp) qInp.value = qtyCalc(sInp.value, eInp.value); updateVmPreview(); };
    if (qInp) qInp.oninput = () => {
      const q = parseInt(qInp.value, 10);
      if (!isNaN(q) && q > 0 && sInp.value) {
        eInp.value = String(parseInt(sInp.value, 10) + q - 1);
      }
      updateVmPreview();
    };
  }
  box.querySelectorAll('.vf-inp, [data-k]').forEach((el) => { el.addEventListener('input', updateVmPreview); el.addEventListener('change', updateVmPreview); });
  updateVmPreview();

  const submitBtn = $('#vmSubmitBtn', box);
  if (submitBtn) submitBtn.onclick = () => submitVmAction(act, submitBtn);
  const resetBtn = $('#vmResetFormBtn', box);
  if (resetBtn) resetBtn.onclick = () => { VM.idem = vmIdem(); renderVmForm(); };
}

function updateVmPreview() {
  const box = $('#vmLivePreview');
  if (!box || !VM.info) return;
  const act = vmCurrentAction();
  const cp = VM.info.cheque_params || {};
  let lines = [];
  if (act === 'SELL') {
    const vt = ($('#vf_type_code') || {}).value || 'CHQ_CASH';
    const st = (($('#vf_start_no') || {}).value || '').trim(), en = (($('#vf_end_no') || {}).value || '').trim();
    const q = parseInt((($('#vf_qty') || {}).value) || '0', 10) || 0;
    const cost = parseFloat((($('#vf_cost') || {}).value) || cp.cost_per_book || 0) || 0;
    const fee = parseFloat((($('#vf_fee_only') || {}).value) || cp.fee_per_book || 0) || 0;
    const books = (q / (cp.per_book || 25)).toFixed(2);
    lines = [`凭证种类：<b>${esc(VM_VT_NAMES[vt] || vt)}</b>`, `出售号段：<span class="mono">${esc(st)} ~ ${esc(en)}</span>`,
      `数量：<b>${q}</b> 份（折合约 ${books} 本，每本 ${cp.per_book || 25} 份）`, `预计收费：工本 ${money(cost)} + 手续费 ${money(fee)} = <b>${money(cost + fee)} 元</b>`,
      `表外影响：9011 表外付出 ${q} 份（借记表外科目），实物库存 SOLD ${q} 份`];
  } else {
    lines = [`当前业务：<b>${esc(act)}</b>`, `客户账号：${esc(VM.info.account_no)}（当前余额 ${money(VM.info.balance)} 元）`,
      `规则提示：fee=0 时不产生空会计分录；核销与密码重置不动客户本金；解挂不换发不耗库存。`];
  }
  box.innerHTML = `<div class="vm-pv-title">业务预览</div>` + lines.map((l) => `<div>${l}</div>`).join('');
}

function collectVmPayload(act) {
  const root = $('#vmBody');
  const body = { idem_key: VM.idem };
  if (VM.info) body.account_id = VM.info.account_id;
  if (act === 'PWD_CHANGE' || act === 'PWD_RESET') {
    body.action = act;
  } else {
    body.action = act;
  }
  root.querySelectorAll('[data-k]').forEach((el) => {
    const k = el.dataset.k;
    if (k === 'proxy_letter_confirmed') { body[k] = !!el.checked; return; }
    if (el.type === 'checkbox') { body[k] = !!el.checked; return; }
    const v = (el.value || '').trim();
    if (v !== '') body[k] = v;
  });
  if (body.voucher_nos_text) {
    body.voucher_nos = body.voucher_nos_text.split(/[\s,，、]+/).map((s) => s.trim()).filter(Boolean);
    delete body.voucher_nos_text;
  }
  if (body.account_id) body.account_id = parseInt(body.account_id, 10);
  if (body.media_id) body.media_id = parseInt(body.media_id, 10);
  if (body.card_id) body.card_id = parseInt(body.card_id, 10);
  if (body.original_txn_id) body.original_txn_id = parseInt(body.original_txn_id, 10);
  if (act === 'SELL' && !$('#vf_id_verified', root).checked) body.id_verified = false; else if (act === 'SELL') body.id_verified = true;
  if (act === 'SELL') body.seal_verified = !!($('#vf_seal_verified', root) && $('#vf_seal_verified', root).checked);
  if (act === 'SELL_CANCEL' || act === 'VERIFY_CANCEL') {
    body.cancel_reason = body.reason;
  }
  const iv = $('#vf_id_verified', root);
  if (iv) body.id_verified = iv.checked;
  return body;
}

function vmEndpointFor(group, act) {
  if (group === 'media') return '/voucher-mgmt/media-action';
  if (group === 'chq') return '/voucher-mgmt/chq-action';
  if (group === 'card') {
    if (act === 'PWD') return '/voucher-mgmt/card-action';
    return '/voucher-mgmt/card-action';
  }
  return '/voucher-mgmt/chq-action';
}

async function submitVmAction(act, btn) {
  if (VM.busy || vmIsTeacher()) return;
  if (!VM.info) return toast('请先查询并选择客户账户', 'err');
  const group = VM.group;
  const body = collectVmPayload(act);
  VM.busy = true;
  btn.disabled = true;
  const oldText = btn.textContent;
  btn.textContent = '正在提交办理…';
  try {
    const r = await api(vmEndpointFor(group, act), { method: 'POST', body });
    if (group === 'chq' && act === 'LOSS') {
      VM.lastLossNo = body.voucher_no || (body.voucher_nos && body.voucher_nos[0]) || body.loss_no || VM.lastLossNo || '';
    }
    openVmReceipt(r);
    try {
      await vmLoadAccount({ account_id: String(body.account_id || VM.info.account_id) });
      renderVmSide();
      renderVmForm();
    } catch (e2) { /* 刷新失败不影响已出回单 */ }
  } catch (e) {
    toast(e.message, 'err');
  } finally {
    VM.busy = false;
    try { btn.disabled = false; btn.textContent = oldText; } catch (e) {}
  }
}

function openVmReceipt(r) {
  if (!r) return;
  const feeMethod = r.fee_method_label || (r.fee_method === 'CASH' ? '现金缴费' : (r.fee_method === 'ACCOUNT' ? '账户扣款' : '—'));
  const jCols = [
    { title: '会计科目', render: (x) => `${esc(x.subject_code)} ${esc(x.subject_name || '')}` },
    { title: '借 / 贷', render: (x) => (x.direction === 'DEBIT' ? '<span style="color:#b91c1c;font-weight:700">借</span>' : '<span style="color:#1d4ed8;font-weight:700">贷</span>') },
    { title: '金额(元)', cls: 'num', render: (x) => money(x.amount != null ? x.amount : (Number(x.amount_fen || 0) / 100)) },
  ];
  const itemCols = [
    { title: '起号/介质号', render: (x) => esc(x.start_no || x.media_no || x.old_media_no || x.voucher_no || x.old_card_masked || '—') },
    { title: '讫号/新介质/卡', render: (x) => esc(x.end_no || (x.old_media_no && x.media_no !== x.old_media_no ? x.media_no : '') || x.new_card_masked || x.loss_no || x.status || '—') },
    { title: '数量', cls: 'num', render: (x) => (x.qty != null ? x.qty : 1) },
  ];
  const bodyHtml = `
    <div class="vm-receipt" id="vmReceiptPaper">
      <div class="vm-r-head">
        <div class="vm-r-bank">星河模拟银行 · 柜面业务电子回单</div>
        <div class="vm-r-title">${esc(r.title || r.action_label || '业务回单')}</div>
        <div class="small muted">回单编号：${esc(r.receipt_no || '—')} ｜ 交易流水号：${esc(r.txn_no || '—')}</div>
      </div>
      <dl class="kv vm-r-kv">
        <dt>交易日期</dt><dd>${esc(r.business_date || '—')}</dd>
        <dt>经办柜员</dt><dd>${esc(r.teller_name || (S.me && S.me.real_name) || '—')}${r.teller_no ? '（' + esc(r.teller_no) + '）' : ''}</dd>
        <dt>客户户名</dt><dd>${esc(r.customer_name || (VM.info && VM.info.customer_name) || '—')}</dd>
        <dt>客户账号</dt><dd class="mono">${esc(r.account_no || (VM.info && VM.info.account_no) || '—')}</dd>
        <dt>收费方式</dt><dd>${esc(feeMethod)}</dd>
        <dt>费用合计</dt><dd><b>${money(r.fee_total != null ? r.fee_total : r.fee)} 元</b></dd>
        ${r.balance_after != null ? `<dt>交易后余额</dt><dd>${money(r.balance_after)} 元</dd>` : ''}
      </dl>
      <div class="mt8"><b>业务明细</b></div>
      <div class="mt8">${table(itemCols, r.items || [], { empty: r.message || '见下方业务说明' })}</div>
      <div class="mt12"><b>会计分录（表内借贷记账）</b><span class="small muted ml8">${r.journal_summary ? esc(r.journal_summary) : ((r.journal_lines || []).length ? '' : '本笔业务不涉及表内资金分录')}</span></div>
      <div class="mt8">${table(jCols, r.journal_lines || [], { empty: '无会计分录（非资金类或零费用业务）' })}</div>
      ${(r.off_balance && r.off_balance.length) ? `<div class="mt12"><b>表外科目登记（9011 重要空白凭证，不进表内总账）</b></div>
        <div class="mt8">${table([
          { title: '方向', render: (o) => esc(o.direction_label || (o.direction === 'IN' ? '收入' : '付出')) },
          { title: '凭证种类', render: (o) => esc(VM_VT_NAMES[o.voucher_type] || o.voucher_type || '') },
          { title: '数量', cls: 'num', render: (o) => esc(o.qty) },
          { title: '说明', render: (o) => esc(o.memo || o.summary || '—') },
        ], r.off_balance)}</div>` : ''}
      ${(r.notes && r.notes.length) ? `<ul class="vm-notes">${r.notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}
      <div class="vm-stamp-circle"><span>模拟教学<br>专用</span></div>
      <div class="small muted vm-r-foot">本回单为教学仿真实训系统生成，仅用于课堂实训与考核，不具备真实银行票据效力。密码及敏感信息已脱敏处理。</div>
    </div>`;
  openModal('业务办理成功 · 电子回单', bodyHtml,
    '<button class="btn" data-close>关闭回单</button><button class="btn primary" id="vmPrintR">打印回单</button>',
    (host, close) => {
      host.querySelector('.modal').style.maxWidth = '820px';
      const pb = $('#vmPrintR', host);
      if (pb) pb.onclick = () => {
        document.body.classList.add('printing-vm');
        window.print();
        setTimeout(() => document.body.classList.remove('printing-vm'), 500);
      };
    });
}

// ---------------------------------------------------------------- 台账与盘点
function renderVmLedger() {
  const body = $('#vmBody');
  if (!body) return;
  const tabs = [
    ['reconcile', '一键勾稽盘点'], ['off-balance', '9011 表外登记簿'], ['holdings', '客户持有台账'],
    ['media', '账户介质台账'], ['loss', '挂失解挂登记'], ['actions', '业务操作日志'], ['stock', '机构入库/柜员领缴与兑付检查'],
  ];
  body.innerHTML = `
    <div class="vm-sub-tabs ledger-tabs" style="margin:0 0 12px 0;padding:0;border:none;background:transparent">
      ${tabs.map(([k, t]) => `<button type="button" class="vm-stab ${VM.ledgerTab === k ? 'active' : ''}" data-vmlt="${k}">${esc(t)}</button>`).join('')}
    </div>
    <div id="vmLedgerContent"><div class="loading">加载中…</div></div>`;
  body.querySelectorAll('[data-vmlt]').forEach((b) => {
    b.onclick = () => { VM.ledgerTab = b.dataset.vmlt; renderVmLedger(); };
  });
  const c = $('#vmLedgerContent', body);
  const task = {
    'reconcile': vmLedgerReconcile,
    'off-balance': vmLedgerOffBalance,
    'holdings': vmLedgerHoldings,
    'media': vmLedgerMedia,
    'loss': vmLedgerLoss,
    'actions': vmLedgerActions,
    'stock': vmLedgerStock,
  }[VM.ledgerTab] || vmLedgerReconcile;
  task(c).catch((e) => { c.innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; });
}

async function vmLedgerReconcile(c) {
  const r = await api('/voucher-mgmt/reconcile');
  c.innerHTML = `
    <div class="grid cols-3">
      <div class="card vm-kpi ${r.balanced ? 'ok' : 'bad'}"><div class="label">表内借贷试算平衡</div>
        <div class="val">${r.balanced ? '相符 ✓' : '不符 ✗'}</div>
        <div class="small muted">借 ${money(r.trial_balance.debit)} = 贷 ${money(r.trial_balance.credit)}；表外误入总账分录 ${r.off_balance_posted_in_gl_count} 笔</div></div>
      <div class="card vm-kpi ${r.physical_all_synced ? 'ok' : 'bad'}"><div class="label">实物库存 = 表外 9011</div>
        <div class="val">${r.physical_all_synced ? '全部相符 ✓' : '存在差异 ✗'}</div>
        <div class="small muted">5 类重空 STOCK+ISSUED 与表外收入净额逐一勾稽</div></div>
      <div class="card vm-kpi ${r.customer_all_ok ? 'ok' : 'bad'}"><div class="label">客户在外未销公式</div>
        <div class="val">${r.customer_all_ok ? '全部相符 ✓' : '存在差异 ✗'}</div>
        <div class="small muted">累计出售 − 取消退回 − 兑付核销 − 作废核销</div></div>
    </div>
    <div class="mt8 mb8 small muted">${esc(r.unit_price_note || '')}</div>
    <h3 class="vm-sec-h">表一：实物与表外 9011 数量勾稽</h3>
    ${table([
      { title: '重空种类', render: (x) => `${esc(x.name)}（${esc(x.voucher_type)}）` },
      { title: '机构/可用库存 STOCK', cls: 'num', key: 'stock_qty' },
      { title: '柜员已领 ISSUED', cls: 'num', key: 'issued_qty' },
      { title: '实物合计', cls: 'num', key: 'physical_teller_qty' },
      { title: '表外 9011 净额', cls: 'num', key: 'off_balance_qty' },
      { title: '差异', cls: 'num', key: 'qty_diff' },
      { title: '勾稽', render: (x) => vmSt(x.in_sync ? 'NORMAL' : 'LOST').replace('正常', '相符') },
      { title: '已售/已耗在外', cls: 'num', key: 'sold_outside_qty' },
    ], r.physical_vs_off_balance || [])}
    <h3 class="vm-sec-h mt14">表二：客户支票持有台账公式核对</h3>
    ${table([
      { title: '支票种类', key: 'name' },
      { title: '累计出售', cls: 'num', key: 'cum_sold_events' },
      { title: '取消退回', cls: 'num', key: 'cancel_return_events' },
      { title: '正常兑付', cls: 'num', key: 'verified_payment_rows' },
      { title: '缴回作废', cls: 'num', key: 'voided_rows' },
      { title: '当前在外未销', cls: 'num', key: 'current_outstanding' },
      { title: '公式', render: (x) => (x.formula_ok ? '<span class="tag ok">闭合 ✓</span>' : '<span class="tag bad">不符</span>') },
    ], r.customer_formula || [])}`;
}

async function vmLedgerOffBalance(c) {
  const r = await api('/voucher-mgmt/off-balance?size=50');
  c.innerHTML = `${table([
    { title: '业务日期', key: 'business_date' },
    { title: '方向', render: (x) => (x.direction === 'IN' ? '<span class="tag ok">收入/增加</span>' : '<span class="tag warn">付出/减少</span>') },
    { title: '凭证种类', render: (x) => esc(VM_VT_NAMES[x.voucher_type] || x.voucher_type) },
    { title: '数量', cls: 'num', key: 'qty' },
    { title: '金额(教学假定)', cls: 'num', render: (x) => money(x.amount != null ? x.amount : (x.amount_fen || 0) / 100) },
    { title: '摘要/用途', render: (x) => esc(x.memo || x.summary || x.ref_type || '') },
    { title: '经办', render: (x) => esc(x.operator_name || x.operator_id || '—') },
  ], r.items || [])}`;
}

async function vmLedgerHoldings(c) {
  const r = await api('/voucher-mgmt/holdings?size=60');
  c.innerHTML = `<div class="small muted mb8">仅展示每个支票号码最新状态（历史流转记录可在“业务操作日志”追溯）。</div>` + table([
    { title: '支票号码', key: 'voucher_no', cls: 'mono' },
    { title: '类型', key: 'type_name' },
    { title: '客户 / 账号', render: (x) => `${esc(x.customer_name || '')}<br><span class="small muted">${esc(x.account_no || '')}</span>` },
    { title: '状态', render: (x) => vmSt(x.status) },
    { title: '出票/签发日', key: 'issue_date' },
    { title: '收款人', render: (x) => esc(x.payee_name || '—') },
  ], r.items || []);
}

async function vmLedgerMedia(c) {
  const r = await api('/voucher-mgmt/media-list?status=');
  c.innerHTML = table([
    { title: '介质号码', key: 'media_no', cls: 'mono' },
    { title: '介质类型', key: 'media_type_label' },
    { title: '账号 / 客户', render: (x) => `${esc(x.account_no || '')}<br><span class="small muted">${esc(x.customer_name || '')}</span>` },
    { title: '状态', render: (x) => vmSt(x.status) },
    { title: '利率 / 起息日', render: (x) => `${x.rate != null ? (Number(x.rate) * 100).toFixed(2) + '%' : '—'} / ${esc(x.value_date || '—')}` },
  ], r.items || []);
}

async function vmLedgerLoss(c) {
  const r = await api('/voucher-mgmt/loss-list');
  c.innerHTML = table([
    { title: '挂失编号', key: 'loss_no' },
    { title: '类别 / 号码', render: (x) => `${esc(x.biz_kind)} / ${esc(x.voucher_no || x.media_type || '')}` },
    { title: '状态', render: (x) => vmSt(x.status) },
    { title: '申请日', key: 'apply_date' },
    { title: '费用(元)', cls: 'num', render: (x) => money((x.fee_fen || 0) / 100) },
    { title: '原因', render: (x) => esc(x.reason || '') },
  ], r.items || []);
}

async function vmLedgerActions(c) {
  const r = await api('/voucher-mgmt/actions');
  c.innerHTML = table([
    { title: '流水号', render: (x) => esc(x.txn_no || ('#' + (x.txn_id || ''))) },
    { title: '业务动作', render: (x) => esc(x.biz_type || '') + ' / ' + esc(x.action || '') },
    { title: '账号', key: 'account_no' },
    { title: '状态', render: (x) => vmSt(x.status) },
    { title: '日期', key: 'business_date' },
    { title: '', render: (x, i) => (x.receipt ? `<button class="btn sm" data-rp="${i}">查看回单</button>` : '') },
  ], r.items || []);
  c.querySelectorAll('[data-rp]').forEach((b) => { b.onclick = () => openVmReceipt(r.items[Number(b.dataset.rp)].receipt); });
}

async function vmLedgerStock(c) {
  c.innerHTML = `
    <div class="grid cols-2">
      <div class="card"><div class="hd"><h3>机构重空领用入库（增加实物库存 + 表外 9011 收入）</h3></div>
        <div class="bd"><div class="form-grid">
          <div class="field full"><label>凭证种类</label><select id="vs_vtype">${Object.entries(VM_VT_NAMES).map(([k, v]) => `<option value="${k}">${v}（${k}）</option>`).join('')}</select></div>
          <div class="field"><label>指定起号（留空自动顺延）</label><input id="vs_start" class="mono"></div>
          <div class="field"><label>入库数量（份）</label><input id="vs_qty" type="number" min="1" max="1000" value="25"></div>
        </div>${vmIsTeacher() ? '' : '<button class="btn primary mt14" id="vsInBtn">确认机构入库</button>'}</div></div>
      <div class="card"><div class="hd"><h3>柜员领用 / 缴回（STOCK ↔ ISSUED，表外总量不变）</h3></div>
        <div class="bd"><div class="form-grid">
          <div class="field"><label>凭证种类</label><select id="vt_vtype">${Object.entries(VM_VT_NAMES).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></div>
          <div class="field"><label>数量（份）</label><input id="vt_qty" type="number" min="1" max="100" value="25"></div>
        </div><div class="small muted mt8">领用进入本人尾箱 ISSUED；缴回将本人未使用凭证退回 STOCK。换发/出售消耗的库存已在对应业务自动扣减。</div>
        ${vmIsTeacher() ? '' : '<div class="inline mt14"><button class="btn primary" id="vtTakeBtn">柜员领用</button><button class="btn" id="vtRetBtn">缴回库存</button></div>'}</div></div>
    </div>
    <div class="card mt14"><div class="hd"><h3>支票提示付款 / 兑付资格试算（挂失、超期、非本户拦截演练）</h3></div>
      <div class="bd"><div class="inline"><input id="vc_no" class="mono" placeholder="输入待检查的支票号码（如 10000001）" style="width:260px" value="${esc(VM.prefillVoucherNo || VM.lastLossNo || '')}"><button class="btn" id="vcBtn">试算是否可兑付</button></div>
      <div id="vcOut" class="mt12"></div>
      <div class="small muted mt8">正式资金结算仍请到「支付结算」办理并填写凭证号（voucher_no）；支付结算对已挂失止付支票会在资金扣减前直接拒付拦截。</div></div></div>`;
  const b1 = $('#vsInBtn');
  if (b1) b1.onclick = async () => {
    b1.disabled = true;
    try {
      const st = $('#vs_start').value.trim();
      const body = { voucher_type: $('#vs_vtype').value, qty: parseInt($('#vs_qty').value || '25', 10), idem_key: vmIdem() };
      if (st) body.start_no = st;
      const r = await api('/voucher-mgmt/stock-in', { method: 'POST', body });
      openVmReceipt(r);
      toast('机构重空入库成功');
    } catch (e) { toast(e.message, 'err'); } finally { b1.disabled = false; }
  };
  const tBtn = (act, btn) => async () => {
    btn.disabled = true;
    try {
      const r = await api('/voucher-mgmt/stock-teller', { method: 'POST', body: { action: act, voucher_type: $('#vt_vtype').value, qty: parseInt($('#vt_qty').value || '25', 10), idem_key: vmIdem() } });
      toast(r.message || '办理成功');
      vmLedgerReconcilePrefetch();
    } catch (e) { toast(e.message, 'err'); } finally { btn.disabled = false; }
  };
  const bt1 = $('#vtTakeBtn'), bt2 = $('#vtRetBtn');
  if (bt1) bt1.onclick = tBtn('TAKE', bt1);
  if (bt2) bt2.onclick = tBtn('RETURN', bt2);
  $('#vcBtn').onclick = async () => {
    const no = $('#vc_no').value.trim();
    if (!no) return toast('请输入支票号码', 'err');
    try {
      const r = await api('/voucher-mgmt/cheque-check', { method: 'POST', body: { voucher_no: no, drawer_account_id: VM.info ? VM.info.account_id : null } });
      $('#vcOut').innerHTML = `<div class="alert ${r.payable ? 'ok' : 'bad'}"><b>${r.payable ? '✓ 可以办理提示付款' : '✗ 拒付 / 不可兑付'}</b>（状态：${esc(r.status_label || r.status || '')}）<br>${(r.reasons || []).map(esc).join('<br>') || esc(r.message || '')}</div>`;
    } catch (e) { $('#vcOut').innerHTML = `<div class="alert bad">${esc(e.message)}</div>`; }
  };
}

function vmLedgerReconcilePrefetch() { /* 下一次切回勾稽页自动拉取最新 */ }
