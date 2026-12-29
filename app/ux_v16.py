"""BPSP v1.6 师生双视角体验迭代支撑模块。

提供：数据库幂等迁移、全量合法步骤动作目录与岗位中文映射、内置任务课程/章节/步骤校准、
教师批量布置任务、全量进度看板（含未开始学生）、学生提交/重做、教师重置与上下架、
跟做助手与业务委托书预填参数。所有逻辑向后兼容旧版接口与旧测试。
"""
import json
import datetime
from . import db
from .core import BizError, require, can, audit, branch_day

ROLE_CN = {
    'TELLER': '普通柜员', 'TELLER_SUPER': '综合柜员', 'ACCOUNTANT': '会计记账员',
    'ACCOUNTANT_CHIEF': '会计主管', 'LOAN_OFFICER': '客户经理', 'RISK_MANAGER': '风险经理',
    'BRANCH_MANAGER': '支行行长', 'TEACHER': '教师', 'ADMIN': '系统管理员', 'ALL': '通用岗位',
}

STATUS_CN = {
    'PENDING': '已布置·待开始', 'IN_PROGRESS': '进行中', 'SUBMITTED': '待老师复核',
    'SCORED': '已评分', 'NOT_ASSIGNED': '未布置',
}

# 步骤动作目录：code -> (中文名, 跳转路由, 默认操作指引, 额外参数)
# 额外参数中 vm 用于前端凭证管理子页签直达，biz 用于 VOUCHER_USE 业务类型区分。
_CATALOG_ROWS = [
    ('CHECK_IN', '柜员签到', 'teller', '进入「营业准备」点击「柜员签到」（需网点已开门）。', {}),
    ('CASHBOX_TAKE', '领用现金箱', 'teller', '进入「营业准备」在「③ 现金箱」输入领用金额（如 100000 元）后点击「领用现金」。', {}),
    ('VOUCHER_TAKE', '领用凭证', 'teller', '进入「营业准备」在「凭证库存与领用」表格中选择所需凭证点击「领用」。', {}),
    ('CUSTOMER_QUERY', '查询客户与账户', 'customers', '进入「客户管理」，输入客户姓名或证件号点击「查询」（或点击客户所在行查看详情），即完成本步骤。', {}),
    ('CUSTOMER_CREATE', '新建客户资料', 'customers', '进入「客户管理」点击「新建客户」，填写客户姓名与证件号码后提交。', {}),
    ('ACCOUNT_OPEN', '开立活期账户', 'accounts', '进入「账户管理」点击「开立账户」，选择客户和账户类型后提交。', {}),
    ('DEPOSIT', '办理现金存款', 'deposit', '进入「现金存款」，选择委托账号、核对金额并提交存款（需已签到并领用现金箱）。', {'biz': 'DEPOSIT'}),
    ('WITHDRAW', '办理现金取款', 'withdraw', '进入「现金取款」，选择委托账号、输入金额并提交取款（注意账户可用余额）。', {'biz': 'WITHDRAW'}),
    ('TRANSFER', '办理账户转账', 'transfer', '进入「账户转账」，录入付款账号、收款账号和金额后提交。', {'biz': 'TRANSFER'}),
    ('VOUCHER_USE', '使用业务凭条/凭证', 'deposit', '在对应业务办理成功后自动核销柜员领用的对应凭条（可在电子回单查看凭条号）。', {}),
    ('CASH_COUNT', '日终现金盘点', 'dayend', '进入「日终轧账」，在「现金盘点」核对或录入实点金额后点击「提交盘点结果」。', {}),
    ('DAYEND', '柜员日终结账', 'dayend', '进入「日终轧账」完成盘点后点击「执行班后结账/日终结账」。', {}),
    ('CARD_APPLY', '申领借记卡', 'accounts', '进入「账户管理」点击一个正常活期账户所在行打开账户详情弹窗，点击「申领借记卡」按钮。', {}),
    ('CARD_LOSS', '银行卡挂失（兼容码）', 'voucherMgmt', '进入「凭证管理→银行卡与密码→卡挂失」或旧卡务挂失页办理卡片挂失。', {'vm': {'group': 'card', 'action': 'LOSS'}}),
    ('CARD_REPLACE', '换卡/解挂（兼容码）', 'voucherMgmt', '进入「凭证管理→银行卡与密码→挂失补卡」办理换卡解挂（或正常换卡）。', {'vm': {'group': 'card', 'action': 'UNLOSS_REPLACE'}}),
    ('LOAN_APPLY', '贷款申请受理', 'loans', '进入「贷款业务」点击新增贷款申请，录入借款客户、金额与期限后提交（经办岗位为客户经理）。', {}),
    ('LOAN_APPROVE', '贷款四眼审批', 'loans', '贷款申请后需由会计主管（演示账号 chief01）在「贷款业务」审批通过。您可用主管账号登录或请同桌/老师协助审批。', {}),
    ('LOAN_ISSUE', '贷款放款', 'loans', '进入「贷款业务」对状态为「已审批（待放款）」的借据点击「放款」，贷款资金划入客户账户。', {}),
    ('LOAN_REPAY', '贷款还款（归还首期）', 'loans', '进入「贷款业务」在还款计划中找到已放款借据，点击「还款」归还首期本息。', {}),
    ('AML_REVIEW', '核查大额可疑交易报告', 'compliance', '进入「合规与对账」反洗钱模块，打开待核查的大额/可疑交易报告，填写核查意见并提交核查（岗位：风险经理/风险合规）。', {}),
    ('AML_EXPORT', '导出反洗钱报告', 'compliance', '进入「合规与对账」反洗钱模块点击导出按钮，或访问导出接口下载反洗钱报告 CSV。', {}),
    ('BILL_ISSUE', '票据开票申请', 'trade', '进入「票据与信用卡」办理银行承兑汇票开票。', {}),
    ('BILL_ACCEPT', '票据承兑（收保证金）', 'trade', '进入「票据与信用卡」对已开票票据办理承兑确认。', {}),
    ('BILL_DISCOUNT', '票据贴现', 'trade', '进入「票据与信用卡」对已承兑票据办理贴现。', {}),
    ('CARD_CREDIT_APPLY', '贷记卡申请受理', 'trade', '进入「票据与信用卡」贷记卡模块提交贷记卡申请（受理岗位：柜员）。', {}),
    ('CARD_CREDIT_CONSUME', '贷记卡消费', 'trade', '贷记卡须先经会计主管（chief01，演示密码 Bank@123）审批激活后才能消费。激活后进入「票据与信用卡」办理刷卡消费。', {}),
    ('CARD_CREDIT_REPAY', '贷记卡还款', 'trade', '贷记卡产生消费欠款后，进入「票据与信用卡」贷记卡模块办理还款。', {}),
    ('AGENT_PAYROLL', '代发工资批量处理', 'trade', '进入「票据与信用卡」代理业务模块办理企业代发工资批量业务。', {}),
    ('VOUCHER_VOID', '凭证作废', 'ops', '进入「运营内控」凭证管理功能，对已领用未使用的凭证办理作废登记。', {}),
    ('CASH_HANDOVER_CONFIRM', '尾箱交接确认', 'ops', '进入「运营内控」尾箱交接模块确认交接。', {}),
    ('MARKET_RANK', '查看上市银行指标排名', 'market', '进入「上市银行分析」选择指标（如 ROA）与年份（如 2025）查看排名表。', {}),
    ('MARKET_EXPORT', '导出上市银行分析数据', 'market', '进入「上市银行分析」点击页面上的数据导出 CSV 按钮。', {}),
    # v1.5 凭证管理模块
    ('VM_QUERY', '核验账户与客户信息', 'voucherMgmt', '在「凭证管理」顶部搜索框输入委托账号（或点击上方示例账户），点击查询客户账户与重空持有情况。', {'vm': {'group': 'chq', 'action': 'SELL'}}),
    ('PREOPEN_ACTIVATE', '预开户账户激活', 'voucherMgmt', '在「凭证管理」查询预开户账号 629000000000000001，点击「办理预开户激活」。', {'vm': {'group': 'chq', 'action': 'SELL'}}),
    ('CHQ_SELL', '支票领用出售', 'voucherMgmt', '进入「凭证管理→支票管理→支票出售」，核对身份证/印鉴勾选后提交出售并保留回单。', {'vm': {'group': 'chq', 'action': 'SELL'}}),
    ('CHQ_SELL_CANCEL', '主管授权取消出售', 'voucherMgmt', '进入「凭证管理→支票管理→取消出售」，在下拉框选中刚出售的流水，填写取消原因、勾选收回全部实物支票，输入主管授权账号 chief01 和密码（演示默认 Bank@123）提交。注意：须当日原批次未单独挂失才能取消！', {'vm': {'group': 'chq', 'action': 'SELL_CANCEL'}}),
    ('CHQ_OFF_BALANCE', '核对表外付出登记', 'voucherMgmt', '出售支票成功后系统自动登记表外付出；可到「重空台账与盘点→9011 表外登记簿」查看付出记录核对。', {'vm': {'group': 'ledger', 'ledgerTab': 'off-balance'}}),
    ('CHQ_LOSS', '支票挂失止付登记', 'voucherMgmt', '进入「凭证管理→支票管理→支票挂失」，填写客户在外未销的支票号码办理挂失，记下行号供下一步试算。', {'vm': {'group': 'chq', 'action': 'LOSS'}}),
    ('CHQ_STOP_PAY', '试算核验止付拦截效果', 'voucherMgmt', '进入「凭证管理→重空台账与盘点」，找到底部「支票提示付款 / 兑付资格试算」，输入刚才挂失的支票号码点击「试算是否可兑付」，确认系统提示拒付拦截。', {'vm': {'group': 'ledger', 'ledgerTab': 'stock'}}),
    ('CHQ_UNLOSS', '支票解除挂失', 'voucherMgmt', '进入「凭证管理→支票管理→支票解挂」对挂失中支票办理解挂。', {'vm': {'group': 'chq', 'action': 'UNLOSS'}}),
    ('CHQ_VERIFY', '支票核销登记（支持特殊核销）', 'voucherMgmt', '在「凭证管理→支票管理→支票核销」办理核销：对普通在外支票选「正常兑付/缴回作废」原因；对刚才已挂失的支票需先把核销原因选为「销户缴回（ACCOUNT_CLOSE）」或「法院裁定注销（COURT_VOID）」才能提交（也可先在「支票解挂」解挂后再正常核销）。', {'vm': {'group': 'chq', 'action': 'VERIFY'}}),
    ('CHQ_VERIFY_CANCEL', '取消支票核销', 'voucherMgmt', '进入「凭证管理→支票管理→取消核销」撤销原核销并主管授权。', {'vm': {'group': 'chq', 'action': 'VERIFY_CANCEL'}}),
    ('MEDIA_LOSS', '存折/存单介质挂失', 'voucherMgmt', '进入「凭证管理→存折与存单→介质挂失」，确认当前介质与证件核验后提交挂失。', {'vm': {'group': 'media', 'action': 'LOSS'}}),
    ('MEDIA_UNLOSS_KEEP', '解挂保留原介质', 'voucherMgmt', '进入「凭证管理→存折与存单→保留原介质解挂」办理。', {'vm': {'group': 'media', 'action': 'UNLOSS_KEEP'}}),
    ('MEDIA_UNLOSS_REPLACE', '解挂换发新介质', 'voucherMgmt', '在介质已挂失状态下进入「凭证管理→存折与存单→解挂换发」提交换发，系统生成新介质号码。', {'vm': {'group': 'media', 'action': 'UNLOSS_REPLACE'}}),
    ('MEDIA_INHERIT_CHECK', '查询核对新介质要素继承', 'voucherMgmt', '换发成功后回到凭证管理顶部，重新点击「查询」加载账户信息，核对新介质号、余额未翻倍、定期利率与起息日已继承。', {'vm': {'group': 'media', 'action': 'UNLOSS_REPLACE'}}),
    ('CERT_CHANGE', '定期存单换发', 'voucherMgmt', '进入「凭证管理→存折与存单→换存单」办理存单更换。', {'vm': {'group': 'media', 'action': 'CHANGE_CERT'}}),
    ('VM_RECEIPT', '核对并留存业务回单', 'voucherMgmt', '凭证业务提交成功后系统自动生成电子回单弹窗；点击查看/关闭回单即完成本步（可在业务日志核对台账记录）。', {}),
    ('CARD_LOSS_V2', '银行卡挂失（凭证管理）', 'voucherMgmt', '进入「凭证管理→银行卡与密码→卡挂失」提交卡片挂失。', {'vm': {'group': 'card', 'action': 'LOSS'}}),
    ('CARD_UNLOSS_OR_REPLACE', '不换号解挂或挂失补卡', 'voucherMgmt', '挂失后找到原卡选「不换号解挂」（输入交易密码；新卡初始密码为 111111），未找到原卡选「挂失补卡」（换发新卡号）。', {'vm': {'group': 'card', 'action': 'UNLOSS_KEEP'}}),
    ('CARD_PWD_SAFE', '银行卡密码修改/重置安全', 'voucherMgmt', '进入「凭证管理→银行卡与密码→密码管理」办理密码修改（输入原交易密码，新卡初始密码 111111，新密码需避开弱密码）或授权密码重置。', {'vm': {'group': 'card', 'action': 'PWD'}}),
    ('CARD_PWD_RESET', '主管授权密码重置', 'voucherMgmt', '进入「密码管理→密码重置」，设置符合强规则的新密码并由主管 chief01 授权提交。', {'vm': {'group': 'card', 'action': 'PWD'}}),
    # ---- v1.7 P0：信贷尽调/审查工作台与分支情景 ----
    ('DD_ACCEPT', '尽调①受理与准入初判', 'practical', '打开「信贷尽调工作台」，核对申请资料完整性与主体准入，完成受理初判。', {'practical': 'DD', 'stage': 1}),
    ('DD_BASIC', '尽调②企业基本信息采集', 'practical', '在尽调工作台采集经营场所、股权、实际控制人、证照征信等基本信息。', {'practical': 'DD', 'stage': 2}),
    ('DD_FINANCE', '尽调③财务与现金流核查', 'practical', '录入/核对资产负债、银行流水、销售匹配与现金流覆盖情况。', {'practical': 'DD', 'stage': 3}),
    ('DD_SIDE', '尽调④经营与侧面调查', 'practical', '记录现场调查与周边商户/市场/上下游等侧面验证信息。', {'practical': 'DD', 'stage': 4}),
    ('DD_GUARANTEE', '尽调⑤担保调查', 'practical', '完成保证人独立访谈与抵质押物权属、价值、登记调查。', {'practical': 'DD', 'stage': 5}),
    ('DD_JUDGE', '尽调⑥风险判断', 'practical', '归纳四类风险，形成准入、额度、期限、利率建议。', {'practical': 'DD', 'stage': 6}),
    ('DD_REPORT', '尽调⑦提交尽调报告', 'practical', '完善尽调报告结论并正式提交，等待教师评分。', {'practical': 'DD', 'stage': 7}),
    ('LR_INTAKE', '审查①完整性合规性初审', 'practical', '打开「贷款审查审批工作台」，核对资料齐全性、表内勾稽与准入政策。', {'practical': 'LR', 'stage': 1}),
    ('LR_RISK', '审查②四类风险审查', 'practical', '完成非财务、财务、现金流、担保四类风险分析。', {'practical': 'LR', 'stage': 2}),
    ('LR_REPORT', '审查③撰写审查报告', 'practical', '形成风险评价与额度/利率/期限/放款条件建议。', {'practical': 'LR', 'stage': 3}),
    ('LR_DECIDE', '审查④审批结论与授权', 'practical', '作出同意/有条件同意/否决结论并记录审批层级。', {'practical': 'LR', 'stage': 4}),
    ('SC_CASH_DONE', '完成现金假币差错情景', 'scenarios', '进入「情景实训」完成《现金收付与假币差错处置》分支情景并达到及格分。', {'scenario': 'CASH'}),
    ('SC_KYC_DONE', '完成开户身份识别情景', 'scenarios', '进入「情景实训」完成《个人开户与身份识别合规》分支情景并达到及格分。', {'scenario': 'KYC'}),
    # ---- v1.8 P1：贷后/不良/信用卡/营销情景 + 行业全景 ----
    ('SC_POSTLOAN_DONE', '完成贷后检查与预警情景', 'scenarios', '进入「情景实训」完成《贷后检查与风险预警处置》分支情景并达到及格分。', {'scenario': 'POSTLOAN'}),
    ('SC_NPL_DONE', '完成不良贷款处置情景', 'scenarios', '进入「情景实训」完成《不良贷款认定与处置决策》分支情景并达到及格分。', {'scenario': 'NPL'}),
    ('SC_CARD_DONE', '完成信用卡业务情景', 'scenarios', '进入「情景实训」完成《信用卡受理、分期与用卡风险》分支情景并达到及格分。', {'scenario': 'CARD'}),
    ('SC_MKT_DONE', '完成柜面营销与投诉情景', 'scenarios', '进入「情景实训」完成《柜面合规营销、适当性与投诉处理》分支情景并达到及格分。', {'scenario': 'MKT'}),
    ('PANORAMA_VIEW', '查阅行业全景与指标词典', 'panorama', '进入「行业全景分析」，查看 120 家分层样本、分组/年度对比与指标词典。', {'panorama': 'view'}),
    ('PANORAMA_REPORT', '提交行业全景分析报告', 'panorama', '在「行业全景分析」结合数据对比撰写不少于 30 字的分析报告并提交。', {'panorama': 'report'}),
    # ---- v1.9 P2：服务/账户情景 + 学习中心阅读 ----
    ('SC_SVC_DONE', '完成服务礼仪与投诉处理情景', 'scenarios', '进入「情景实训」完成《柜面服务礼仪、沟通与投诉处理》分支情景并达到及格分。', {'scenario': 'SVC'}),
    ('SC_ACCT_DONE', '完成单位结算账户与支付结算情景', 'scenarios', '进入「情景实训」完成《单位结算账户与支付结算综合实训》分支情景并达到及格分。', {'scenario': 'ACCT'}),
    ('LEARN_READ_SVC', '学习服务礼仪与投诉处理专题', 'learn', '进入「学习中心」阅读《第13章 柜面服务礼仪、沟通与投诉处理》并点击“标记本章已学”。', {'learn': 'hb-svc'}),
    ('LEARN_READ_ACCT', '学习单位结算账户专题', 'learn', '进入「学习中心」阅读《第14章 单位结算账户、支付结算与协助执行》并点击“标记本章已学”。', {'learn': 'hb-acct'}),
    # ---- v2.0 P3：企业综合营销 N-MKT-02 + 全员活动策划 ----
    ('SC_MKT2_DONE', '完成企业客户综合金融服务方案情景', 'scenarios', '进入「情景实训」完成《企业客户综合金融服务方案实训（广电网络·脱敏案例）》分支情景并达到及格分。', {'scenario': 'MKT2'}),
    ('LEARN_READ_MKT2', '学习企业综合营销与方案撰写专题', 'learn', '进入「学习中心」阅读《第15章 企业客户综合营销与金融服务方案》并点击“标记本章已学”。', {'learn': 'hb-mkt2'}),
    ('LEARN_READ_EVENT', '学习全员营销活动策划与客户经营专题', 'learn', '进入「学习中心」阅读《第16章 网点营销活动策划与客户经营（全员适用）》并点击“标记本章已学”。', {'learn': 'hb-event'}),
]

STEP_CATALOG = []
_STEP_MAP = {}
for _c, _n, _r, _h, _extra in _CATALOG_ROWS:
    _d = {'code': _c, 'name': _n, 'route': _r, 'hint': _h}
    _d.update(_extra)
    STEP_CATALOG.append(_d)
    _STEP_MAP[_c] = _d

# 历史等价动作码：查询步骤完成时两组码互相认可（兼容老任务和老日志）
CODE_EQUIV = {
    'LOAN_ISSUE': ['LOAN_ISSUE', 'LOAN_DISBURSE'],
    'LOAN_DISBURSE': ['LOAN_DISBURSE', 'LOAN_ISSUE'],
    'CARD_LOSS': ['CARD_LOSS', 'CARD_LOSS_V2'],
    'CARD_LOSS_V2': ['CARD_LOSS_V2', 'CARD_LOSS'],
    'CARD_REPLACE': ['CARD_REPLACE', 'CARD_UNLOSS_OR_REPLACE'],
    'CARD_UNLOSS_OR_REPLACE': ['CARD_UNLOSS_OR_REPLACE', 'CARD_REPLACE'],
}

# create_task 可接受的别名规范化（老师按旧文档填 LOAN_DISBURSE 也能存成正确的 LOAN_ISSUE）
CODE_NORMALIZE = {
    'LOAN_DISBURSE': 'LOAN_ISSUE',
}


def code_variants(code):
    return CODE_EQUIV.get(code, [code])


def role_cn(code):
    return ROLE_CN.get(code, code or '—')


def step_meta_for(code, biz=None):
    base = _STEP_MAP.get(code)
    if base:
        d = dict(base)
        if code == 'VOUCHER_USE' and biz:
            d['hint'] = {
                'DEPOSIT': '在「现金存款」完成一笔符合要求金额的存款后，系统自动核销存款凭条（DEP_SLIP），回单中可查看凭条号。',
                'WITHDRAW': '在「现金取款」完成一笔符合要求金额的取款后，系统自动核销取款凭条（WD_SLIP），回单中可查看凭条号。',
                'TRANSFER': '在「账户转账」完成一笔转账后，系统自动核销转账凭证（TRF_VOUCHER），回单中可查看凭证号。',
            }.get(biz, d['hint'])
            d['route'] = {'DEPOSIT': 'deposit', 'WITHDRAW': 'withdraw', 'TRANSFER': 'transfer'}.get(biz, d['route'])
        return d
    return {'code': code, 'name': code, 'route': 'tasks', 'hint': '按业务要求办理对应操作。'}


# 内置任务课程章节归组
BUILTIN_CHAPTER = {
    'E01': ('商业银行柜面业务实训', '第 1 章 · 营业准备与柜员职责'),
    'E02': ('商业银行柜面业务实训', '第 2 章 · 客户开户与账户管理'),
    'E03': ('商业银行柜面业务实训', '第 3 章 · 现金存取款与转账'),
    'E04': ('商业银行柜面业务实训', '第 3 章 · 现金存取款与转账'),
    'E05': ('商业银行柜面业务实训', '第 3 章 · 现金存取款与转账'),
    'E06': ('银行卡与凭证实训', '第 1 章 · 银行卡挂失与换卡'),
    'E07': ('商业银行柜面业务实训', '第 4 章 · 柜员日终轧账'),
    'E08': ('上市银行财务分析', '上市银行同业指标分析'),
    'E09': ('信贷与票据实训', '第 1 章 · 贷款申请与四眼审批'),
    'E10': ('信贷与票据实训', '第 2 章 · 贷款放款与还款'),
    'E11': ('风险合规与反洗钱实训', '反洗钱大额可疑交易核查'),
    'E12': ('信贷与票据实训', '第 3 章 · 票据承兑与贴现'),
    'E13': ('银行卡与凭证实训', '第 2 章 · 贷记卡发卡与用卡'),
    'E14': ('商业银行柜面业务实训', '第 5 章 · 代理业务与凭证缴回'),
    'E15': ('银行卡与凭证实训', '第 3 章 · 支票出售与取消出售闭环'),
    'E16': ('银行卡与凭证实训', '第 4 章 · 存折存单挂失换发全周期'),
    'E17': ('银行卡与凭证实训', '第 5 章 · 支票挂失止付与核销'),
    'E18': ('银行卡与凭证实训', '第 6 章 · 银行卡密码安全与重置'),
    'E19': ('信贷与票据实训', '第 4 章 · 小微企业贷前尽职调查（七步法）'),
    'E20': ('信贷与票据实训', '第 5 章 · 贷款审查审批与担保'),
    'E21': ('情景实训', '现金收付与假币差错处置情景'),
    'E22': ('情景实训', '个人开户与身份识别合规情景'),
    'E23': ('情景实训', '贷后检查预警与不良资产处置情景'),
    'E24': ('情景实训', '信用卡受理分期与用卡风险情景'),
    'E25': ('情景实训', '柜面合规营销与投诉处理情景'),
    'E26': ('行业全景分析', '120 家银行控制变量数据分析'),
    'E27': ('情景实训', '柜面服务礼仪与投诉处理情景'),
    'E28': ('情景实训', '单位结算账户与支付结算情景'),
    'E29': ('学习中心', '服务与账户专题阅读'),
    'E30': ('营销实训', '企业客户综合金融服务方案实训（N-MKT-02）'),
}


def _ensure_column(conn, table, col, ddl):
    cols = [r[1] for r in conn.execute('PRAGMA table_info(%s)' % table).fetchall()]
    if col not in cols:
        conn.execute('ALTER TABLE %s ADD COLUMN %s' % (table, ddl))


def enrich_builtin_steps(task_code, steps):
    """在内置任务原始 steps 上做受控增量校准（保留原步骤权重与编号）。"""
    out = []
    for s in steps:
        s = dict(s)
        if task_code == 'E10' and s.get('code') == 'LOAN_DISBURSE':
            s['code'] = 'LOAN_ISSUE'
        biz = s.get('biz')
        if task_code in ('E03', 'E04', 'E05'):
            if s.get('code') in ('DEPOSIT', 'WITHDRAW', 'TRANSFER'):
                s['min_amount'] = 100  # 单笔不少于 100 元，杜绝 0.01 元敷衍拿分
            if s.get('code') == 'VOUCHER_USE':
                s['min_amount'] = 100
                biz = {'E03': 'DEPOSIT', 'E04': 'WITHDRAW', 'E05': 'TRANSFER'}[task_code]
                s['biz'] = biz
                s['title'] = {'E03': '使用存款凭条（核销 DEP_SLIP）', 'E04': '使用取款凭条（核销 WD_SLIP）',
                              'E05': '生成并使用转账凭证（TRF_VOUCHER）'}.get(task_code, s.get('title'))
        meta = step_meta_for(s.get('code'), biz=biz)
        s['route'] = meta['route']
        s['hint'] = meta['hint']
        if 'vm' in meta:
            s['vm'] = meta['vm']
        out.append(s)
    return out


BUILTIN_OBJ_UPDATE = {
    'E06': '通过新版「凭证管理→银行卡」或原卡务功能办理借记卡挂失与换卡解挂，核对卡片状态恢复正常可用。',
    'E10': '完成已审批贷款的放款、核对还款计划并完成首期还款，理解贷款资金发放与回收会计处理（需综合柜员岗位权限）。',
    'E13': '受理贷记卡申请，由会计主管（演示账号 chief01）完成审批激活后办理消费与还款，理解额度与最低还款（跨岗位协作任务）。',
    'E15': '完成账户信息核验、支票出售（工本手续费计收与表外付出自动登记），并在会计主管双人授权下取消出售、核对退费回单与库存退回（须当日办理且批次未单独挂失）。',
    'E16': '依次办理介质挂失、解挂换发新介质，随后重新查询核对新介质继承账户要素且余额不重复，核对业务回单。',
    'E17': '练习支票挂失止付登记，在「兑付资格试算」中验证挂失支票被拦截拒付，再办理支票核销/缴回作废并核对台账回单。',
    'E18': '掌握银行卡挂失、不换号解挂或挂失补卡的边界，办理符合强密码规则的密码修改，核对脱敏回单且不泄露明文密码。',
}

BUILTIN_TITLE_FIX = {
    ('E15', 'VM_QUERY'): '查询委托账户状态与可售凭证信息',
    ('E15', 'VM_RECEIPT'): '核对取消出售回单、退费分录与库存退回',
    ('E16', 'MEDIA_INHERIT_CHECK'): '换发后重新查询核对介质继承要素与余额',
    ('E16', 'VM_RECEIPT'): '核对挂失与换发电子回单并留存台账',
    ('E17', 'CHQ_STOP_PAY'): '通过兑付试算验证挂失支票被拒付拦截',
    ('E17', 'VM_RECEIPT'): '核对挂失/核销电子回单与客户台账勾稽',
}


def migrate_v16(conn):
    """幂等迁移：老便携库、全新种子库、租户库通用，绝不抹掉已有 task_step_logs。"""
    conn.executescript('''
CREATE TABLE IF NOT EXISTS teller_day_closes (
  id INTEGER PRIMARY KEY,
  teller_id INTEGER NOT NULL,
  branch_id INTEGER,
  business_date TEXT NOT NULL,
  closed_at TEXT,
  UNIQUE(teller_id, business_date)
);
CREATE TABLE IF NOT EXISTS task_score_reviews (
  id INTEGER PRIMARY KEY,
  assignment_id INTEGER NOT NULL,
  reviewer_id INTEGER,
  reviewer_name TEXT,
  prev_score REAL,
  new_score REAL,
  adjust REAL,
  comment TEXT,
  created_at TEXT
);
''')
    _ensure_column(conn, 'task_assignments', 'is_focus', 'is_focus INTEGER DEFAULT 0')
    _ensure_column(conn, 'task_assignments', 'submitted_at', 'submitted_at TEXT')
    _ensure_column(conn, 'task_assignments', 'reviewed_at', 'reviewed_at TEXT')
    _ensure_column(conn, 'task_assignments', 'source', "source TEXT DEFAULT 'SELF'")
    _ensure_column(conn, 'task_assignments', 'assign_note', 'assign_note TEXT')
    _ensure_column(conn, 'task_step_logs', 'meta', 'meta TEXT')
    _ensure_column(conn, 'tasks', 'chapter', "chapter TEXT DEFAULT ''")
    _ensure_column(conn, 'tasks', 'builtin', 'builtin INTEGER DEFAULT 0')
    _ensure_column(conn, 'task_assignments', 'assigned_at', 'assigned_at TEXT')

    conn.execute('UPDATE task_assignments SET auto_score=0 WHERE auto_score IS NULL')
    # 老库历史进行中任务聚焦归一：每位学生保留最近开始的一条 IN_PROGRESS 为聚焦任务，避免一笔业务同时勾多个任务
    stus = conn.execute("SELECT DISTINCT student_id FROM task_assignments WHERE status='IN_PROGRESS'").fetchall()
    for s in stus:
        rows = conn.execute("SELECT id FROM task_assignments WHERE student_id=? AND status='IN_PROGRESS' "
                            'ORDER BY COALESCE(started_at,\'\') DESC, id DESC', (s['student_id'],)).fetchall()
        for i, r in enumerate(rows):
            conn.execute('UPDATE task_assignments SET is_focus=? WHERE id=?', (1 if i == 0 else 0, r['id']))

    # 内置 E01–E18 章节、课程与步骤校准（只针对内置编号，不碰老师自建任务）
    for code, (course, chapter) in BUILTIN_CHAPTER.items():
        row = conn.execute('SELECT id, steps, objective FROM tasks WHERE code=?', (code,)).fetchone()
        if not row:
            continue
        try:
            steps = json.loads(row['steps'])
        except Exception:
            continue
        steps = enrich_builtin_steps(code, steps)
        for st in steps:
            nt = BUILTIN_TITLE_FIX.get((code, st['code']))
            if nt:
                st['title'] = nt
        obj = BUILTIN_OBJ_UPDATE.get(code, row['objective'])
        conn.execute('UPDATE tasks SET course=?, chapter=?, builtin=1, steps=?, objective=? WHERE id=?',
                     (course, chapter, json.dumps(steps, ensure_ascii=False), obj, row['id']))
    # 若学生已有 E10 步骤日志以旧码 LOAN_DISBURSE 记录，recompute 通过等价码自动认可，无需删改
    conn.commit()


def catalog_payload(conn, user):
    teacher_like = can(conn, user, 'task.assign') or can(conn, user, 'score.*')
    classes = [dict(r) for r in conn.execute(
        'SELECT c.id, c.code, c.name, (SELECT COUNT(*) FROM enrollments e WHERE e.class_id=c.id) AS student_count '
        'FROM classes c ORDER BY c.id').fetchall()]
    roles = [{'code': k, 'name': v} for k, v in ROLE_CN.items() if k not in ('ALL', 'TEACHER', 'ADMIN')]
    out = {'steps': STEP_CATALOG, 'roles': roles, 'role_cn': ROLE_CN, 'status_cn': STATUS_CN}
    if teacher_like:
        stus = conn.execute("SELECT u.id, u.username, u.real_name, u.role, u.branch_id, "
                            "(SELECT GROUP_CONCAT(e.class_id) FROM enrollments e WHERE e.student_id=u.id) AS class_ids "
                            "FROM users u WHERE u.role IN ('TELLER','TELLER_SUPER','ACCOUNTANT','ACCOUNTANT_CHIEF','LOAN_OFFICER','RISK_MANAGER','BRANCH_MANAGER') "
                            "ORDER BY u.id").fetchall()
        out['students'] = [dict(r) for r in stus]
    out['classes'] = classes
    return out


def assign_tasks(conn, user, data):
    require(conn, user, 'task.assign')
    task_ids = data.get('task_ids') or ([data['task_id']] if data.get('task_id') else [])
    task_ids = [int(x) for x in task_ids]
    if not task_ids:
        raise BizError('请至少选择一个要布置的任务')
    student_ids = [int(x) for x in (data.get('student_ids') or [])]
    class_id = data.get('class_id')
    if class_id:
        class_id = int(class_id)
        for r in conn.execute('SELECT student_id FROM enrollments WHERE class_id=?', (class_id,)).fetchall():
            if r['student_id'] not in student_ids:
                student_ids.append(r['student_id'])
    if data.get('all_branch'):
        branch_id = data.get('branch_id') or user['branch_id']
        q = ("SELECT id FROM users WHERE branch_id=? AND role IN ('TELLER','TELLER_SUPER','ACCOUNTANT',"
             "'ACCOUNTANT_CHIEF','LOAN_OFFICER','RISK_MANAGER','BRANCH_MANAGER')")
        for r in conn.execute(q, (branch_id,)).fetchall():
            if r['id'] not in student_ids:
                student_ids.append(r['id'])
    if not student_ids:
        raise BizError('请选择接收任务的学生或班级')

    now = db.now()
    note = (data.get('note') or '').strip()
    created, updated, unchanged = 0, 0, 0
    for tid in task_ids:
        t = conn.execute('SELECT id, code, published FROM tasks WHERE id=?', (tid,)).fetchone()
        if not t:
            raise BizError('任务不存在：%s' % tid, 'NO_TASK', 404)
        conn.execute('UPDATE tasks SET published=1 WHERE id=?', (tid,))
        for sid in student_ids:
            stu = conn.execute('SELECT id FROM users WHERE id=?', (sid,)).fetchone()
            if not stu:
                continue
            sc = conn.execute('SELECT class_id FROM enrollments WHERE student_id=? ORDER BY id LIMIT 1', (sid,)).fetchone()
            cid = sc['class_id'] if sc else class_id
            ex = conn.execute('SELECT id, status FROM task_assignments WHERE task_id=? AND student_id=?', (tid, sid)).fetchone()
            if not ex:
                conn.execute("INSERT INTO task_assignments(task_id,student_id,class_id,status,auto_score,source,assign_note,assigned_at) "
                             "VALUES(?,?,?,'PENDING',0,'TEACHER',?,?)", (tid, sid, cid, note, now))
                created += 1
            elif ex['status'] == 'PENDING':
                conn.execute("UPDATE task_assignments SET source='TEACHER', assign_note=?, class_id=COALESCE(class_id,?) WHERE id=?",
                             (note, cid, ex['id']))
                updated += 1
            else:
                unchanged += 1
    audit(conn, user, 'TASK_ASSIGN', 'tasks:%s' % ','.join(map(str, task_ids)),
          '布置给学生 %d 人：新建 %d / 更新 %d / 已有进度保留 %d' % (len(student_ids), created, updated, unchanged))
    return {'assigned': created + updated, 'created': created, 'updated': updated,
            'kept': unchanged, 'student_count': len(student_ids), 'task_count': len(task_ids)}


def task_board(conn, user, query):
    require(conn, user, 'task.assign')
    f_status = (query.get('status') or '').strip()
    f_task = (query.get('task_id') or '').strip()
    f_role = (query.get('role') or '').strip()
    f_only_teacher = (query.get('only_teacher') or '') in ('1', 'true', True)
    f_search = (query.get('q') or '').strip().lower()

    # 目标学生池（可排重）
    stus = [dict(r) for r in conn.execute(
        "SELECT id, username, real_name, role, branch_id FROM users WHERE role IN "
        "('TELLER','TELLER_SUPER','ACCOUNTANT','ACCOUNTANT_CHIEF','LOAN_OFFICER','RISK_MANAGER','BRANCH_MANAGER') ORDER BY id").fetchall()]
    if f_role:
        stus = [s for s in stus if s['role'] == f_role]
    if f_search:
        stus = [s for s in stus if f_search in s['username'].lower() or f_search in s['real_name'].lower()]
    stu_map = {s['id']: s for s in stus}

    args = []
    where = []
    if f_task and f_task.isdigit():
        where.append('t.id=?')
        args.append(int(f_task))
    if f_only_teacher:
        where.append("a.source='TEACHER'")
    rows = conn.execute(
        'SELECT a.*, t.code AS task_code, t.name AS task_name, t.course, t.chapter, t.role AS task_role, t.steps AS task_steps '
        'FROM task_assignments a JOIN tasks t ON t.id=a.task_id ' + ('WHERE ' + ' AND '.join(where) if where else '')
        + ' ORDER BY a.student_id, t.code', args).fetchall()

    items = []
    seen_pairs = set()
    for a in rows:
        if a['student_id'] not in stu_map:
            continue
        s = stu_map[a['student_id']]
        st = a['status']
        total_steps = len(json.loads(a['task_steps']))
        done_steps = conn.execute("SELECT COUNT(DISTINCT step_code) c FROM task_step_logs WHERE assignment_id=? AND ok=1",
                                  (a['id'],)).fetchone()['c']
        # 只看包含学生岗位或通用任务，除非老师按任务筛选
        items.append({
            'assignment_id': a['id'], 'student_id': s['id'], 'username': s['username'], 'real_name': s['real_name'],
            'role': s['role'], 'role_name': role_cn(s['role']), 'task_id': a['task_id'], 'code': a['task_code'],
            'task_name': a['task_name'], 'course': a['course'], 'chapter': a['chapter'], 'task_role': a['task_role'],
            'task_role_name': role_cn(a['task_role']), 'status': st, 'status_name': STATUS_CN.get(st, st),
            'auto_score': round(a['auto_score'] or 0, 1), 'manual_adjust': a['manual_adjust'] or 0,
            'score': a['score'], 'source': a['source'] or 'SELF', 'assign_note': a['assign_note'] or '',
            'started_at': a['started_at'], 'submitted_at': a['submitted_at'], 'finished_at': a['finished_at'],
            'reviewed_at': a['reviewed_at'], 'teacher_comment': a['teacher_comment'], 'assigned_at': a['assigned_at'],
            'done_steps': min(done_steps, total_steps), 'total_steps': total_steps,
        })
        seen_pairs.add((s['id'], a['task_id']))

    # 未开始但未布置的学生也可见（仅在查看「全部/未开始」且未开启「只看老师布置」时）
    if not f_only_teacher and f_status in ('', 'NOT_ASSIGNED', 'ALL_UNASSIGNED'):
        trows = conn.execute('SELECT id, code, name, course, chapter, role, steps FROM tasks WHERE published=1 ORDER BY code').fetchall()
        if f_task and f_task.isdigit():
            trows = [t for t in trows if t['id'] == int(f_task)]
        # 避免矩阵过大：未开始虚拟行仅在筛选了具体任务时生成，否则只显示有真实记录的行 + 老师布置未开始记录
        if f_task and f_task.isdigit():
            for s in stus:
                for t in trows:
                    if (s['id'], t['id']) in seen_pairs:
                        continue
                    items.append({
                        'assignment_id': None, 'student_id': s['id'], 'username': s['username'], 'real_name': s['real_name'],
                        'role': s['role'], 'role_name': role_cn(s['role']), 'task_id': t['id'], 'code': t['code'],
                        'task_name': t['name'], 'course': t['course'], 'chapter': t['chapter'], 'task_role': t['role'],
                        'task_role_name': role_cn(t['role']), 'status': 'NOT_ASSIGNED', 'status_name': '未开始（未布置）',
                        'auto_score': 0, 'manual_adjust': 0, 'score': None, 'source': '', 'assign_note': '',
                        'started_at': None, 'submitted_at': None, 'finished_at': None, 'reviewed_at': None,
                        'teacher_comment': None, 'done_steps': 0, 'total_steps': len(json.loads(t['steps'])),
                    })

    if f_status and f_status != 'ALL':
        if f_status == 'NOT_ASSIGNED':
            items = [x for x in items if x['status'] == 'NOT_ASSIGNED' or x['status'] == 'PENDING']
        else:
            items = [x for x in items if x['status'] == f_status]
    items.sort(key=lambda x: (x['code'], x['student_id']))
    summary = {
        'total_rows': len(items),
        'in_progress': sum(1 for x in items if x['status'] == 'IN_PROGRESS'),
        'submitted': sum(1 for x in items if x['status'] == 'SUBMITTED'),
        'scored': sum(1 for x in items if x['status'] == 'SCORED'),
        'pending': sum(1 for x in items if x['status'] == 'PENDING'),
        'student_count': len(stus),
    }
    return {'items': items[:800], 'summary': summary}


def submit_assignment(conn, user, assignment_id):
    row = conn.execute('SELECT * FROM task_assignments WHERE id=?', (assignment_id,)).fetchone()
    if not row or row['student_id'] != user['id']:
        raise BizError('任务记录不存在或不属于您', 'NO_ASSIGNMENT', 404)
    if row['status'] == 'SCORED':
        raise BizError('该任务老师已评分，如需再练请点击「重新挑战」')
    from .engine import recompute_score
    recompute_score(conn, assignment_id)
    # recompute 已可能置 SUBMITTED；对未完成步骤主动提交也置为 SUBMITTED 等待老师复核
    now = db.now()
    conn.execute("UPDATE task_assignments SET status='SUBMITTED', submitted_at=?, finished_at=COALESCE(finished_at,?) WHERE id=?",
                 (now, now, assignment_id))
    a = conn.execute('SELECT score, auto_score, status FROM task_assignments WHERE id=?', (assignment_id,)).fetchone()
    return {'assignment_id': assignment_id, 'status': a['status'], 'score': a['score'], 'auto_score': a['auto_score']}


def retry_assignment(conn, user, assignment_id, is_teacher=False):
    row = conn.execute('SELECT * FROM task_assignments WHERE id=?', (assignment_id,)).fetchone()
    if not row:
        raise BizError('任务记录不存在', 'NO_ASSIGNMENT', 404)
    if not is_teacher and row['student_id'] != user['id']:
        raise BizError('只能重做自己的任务', 'FORBIDDEN', 403)
    t = conn.execute('SELECT allow_retry FROM tasks WHERE id=?', (row['task_id'],)).fetchone()
    if not is_teacher and t and not t['allow_retry']:
        raise BizError('该任务不允许重做')
    conn.execute('DELETE FROM task_step_logs WHERE assignment_id=?', (assignment_id,))
    conn.execute('DELETE FROM score_details WHERE assignment_id=?', (assignment_id,))
    now = db.now()
    st = 'IN_PROGRESS' if not is_teacher else ('PENDING' if row['source'] == 'TEACHER' else 'IN_PROGRESS')
    conn.execute("UPDATE task_assignments SET status=?, auto_score=0, score=0, manual_adjust=0, teacher_comment=NULL, "
                 "started_at=?, finished_at=NULL, submitted_at=NULL, reviewed_at=NULL, is_focus=1 WHERE id=?",
                 (st, now if st == 'IN_PROGRESS' else None, assignment_id))
    if not is_teacher:
        conn.execute('UPDATE task_assignments SET is_focus=0 WHERE student_id=? AND id<>?', (user['id'], assignment_id))
    from .engine import recompute_score
    recompute_score(conn, assignment_id)
    return {'assignment_id': assignment_id, 'status': st, 'score': 0, 'auto_score': 0}


def publish_task(conn, user, task_id, published):
    require(conn, user, 'task.assign')
    t = conn.execute('SELECT id FROM tasks WHERE id=?', (task_id,)).fetchone()
    if not t:
        raise BizError('任务不存在', 'NO_TASK', 404)
    conn.execute('UPDATE tasks SET published=? WHERE id=?', (1 if published else 0, task_id))
    return {'id': task_id, 'published': 1 if published else 0}


def update_task(conn, user, task_id, data):
    """更新老师自建任务；若编辑内置任务则另存为新副本，避免破坏系统内置模板。"""
    require(conn, user, 'task.assign')
    from .engine import create_task
    t = conn.execute('SELECT * FROM tasks WHERE id=?', (task_id,)).fetchone()
    if not t:
        raise BizError('任务不存在', 'NO_TASK', 404)
    builtin = bool(t['builtin']) if 'builtin' in t.keys() else (t['code'] in BUILTIN_CHAPTER)
    payload = dict(data)
    if builtin and not data.get('force_builtin'):
        new_code = (payload.get('code') or '').strip().upper()
        if not new_code or new_code == t['code']:
            new_code = 'T%s' % str(int(datetime.datetime.now().timestamp()))[-5:]
        payload['code'] = new_code
        r = create_task(conn, user, payload)
        return dict(r, copied_from=t['code'], message='内置任务受保护，已另存为您的自定义副本 ' + new_code)
    # 自建任务就地更新
    steps = payload.get('steps')
    if isinstance(steps, str):
        try:
            steps = json.loads(steps)
        except json.JSONDecodeError:
            raise BizError('步骤定义必须是合法 JSON 数组')
    clean_steps = validate_steps(steps)
    wsum = sum(float(s['weight']) for s in clean_steps) or 100.0
    clean_steps = [dict(s, weight=round(float(s['weight']) * 100.0 / wsum, 2)) for s in clean_steps]
    name = (payload.get('name') or t['name']).strip()
    conn.execute('UPDATE tasks SET name=?, course=?, chapter=?, role=?, objective=?, steps=? WHERE id=?',
                 (name, payload.get('course') or t['course'], payload.get('chapter') or t['chapter'] or '',
                  payload.get('role') or t['role'], payload.get('objective') or t['objective'],
                  json.dumps(clean_steps, ensure_ascii=False), task_id))
    return {'id': task_id, 'code': t['code'], 'updated': True}


def validate_steps(steps):
    if not isinstance(steps, list) or not steps:
        raise BizError('至少需要一个评分步骤')
    clean = []
    for i, s in enumerate(steps):
        if not isinstance(s, dict):
            raise BizError('第 %d 个步骤格式不正确' % (i + 1))
        code = (s.get('code') or '').strip().upper()
        code = CODE_NORMALIZE.get(code, code)
        if code not in _STEP_MAP:
            near = [c for c in list(_STEP_MAP.keys()) if code and (code in c or c in code)][:5]
            raise BizError('步骤「%s」的动作码「%s」系统不支持，无法自动评分。相近可用码：%s（请在动作下拉框中直接选择中文业务动作）'
                           % (s.get('title') or (i + 1), code, '、'.join(near) or 'DEPOSIT/WITHDRAW 等'))
        try:
            w = float(s.get('weight') or 0)
        except (TypeError, ValueError):
            raise BizError('步骤权重必须是数字')
        if w <= 0:
            raise BizError('步骤「%s」的权重必须大于 0' % code)
        item = {'code': code, 'title': (s.get('title') or _STEP_MAP[code]['name']).strip(), 'weight': round(w, 2)}
        meta = _STEP_MAP[code]
        item['route'] = s.get('route') or meta['route']
        item['hint'] = s.get('hint') or meta['hint']
        if s.get('vm') or meta.get('vm'):
            item['vm'] = s.get('vm') or meta['vm']
        if s.get('biz') or (code == 'VOUCHER_USE' and meta.get('biz')):
            item['biz'] = s.get('biz') or meta['biz']
        if s.get('min_amount'):
            try:
                item['min_amount'] = float(s['min_amount'])
            except (TypeError, ValueError):
                pass
        clean.append(item)
    return clean


def task_detail_extra(conn, user, task_id):
    """为学生任务详情提供业务委托书参考数据（演示账号与推荐金额），无需老师预先配置。"""
    t = conn.execute('SELECT code, role FROM tasks WHERE id=?', (task_id,)).fetchone()
    accounts = [dict(r) for r in conn.execute(
        "SELECT a.id, a.account_no, a.balance_fen, c.name AS customer_name FROM accounts a "
        "JOIN customers c ON c.id=a.customer_id WHERE a.type IN ('DEMAND_TIME','CORP_DEMAND') "
        "AND a.status='NORMAL' AND a.category='PERSONAL' ORDER BY a.id LIMIT 6").fetchall()]
    for a in accounts:
        a['balance'] = round(a['balance_fen'] / 100.0, 2)
        del a['balance_fen']
    # 确定性建议金额：按学生与任务散列落在 1000~9000 之间整百金额
    base_amt = ((user['id'] * 7 + task_id * 13) % 17 + 10) * 100
    return {
        'accounts': accounts, 'suggest_amount': base_amt,
        'role_name': role_cn(t['role']) if t else '', 'task_role': t['role'] if t else '',
    }
