# -*- coding: utf-8 -*-
"""BPSP v2.1 体验驱动迭代迁移（幂等）。

主要修复（对应《v2.1 双角色体验走查诊断与迭代计划》P0-S2）：
- 干净/历史库中凭证实例 vouchers 只给部分网点、部分种类建了 STOCK 号码段，
  导致营业准备页“凭证库存与领用”按 voucher_types 全局聚合显示有货，
  而领用接口按“当前网点 + STOCK”查询时报“当前可领用 0 张”。
- 本迁移为 institutions 中每个网点、voucher_types 中每一种凭证幂等补足
  目标数量的 STOCK 单张凭证（连续、全局唯一号码段，自动避开已占用号码）。
- 不删除、不覆盖任何已有凭证（含 ISSUED/USED/VOID 等业务记录）。
"""
from . import db

# 每个网点每类凭证的目标保有量（按教学常用度设置；已有任意状态凭证计入总数）
TARGET_STOCK = {
    'ACC_VOUCHER': 200,   # 会计记账凭证 PZ
    'CASH_PAY_IN': 200,   # 现金缴款单 CJ
    'DEP_SLIP': 200,      # 个人存款凭条 CK
    'WD_SLIP': 200,       # 个人取款凭条 QK
    'TRF_VOUCHER': 200,   # 转账凭证 ZF
    'RECEIPT': 300,       # 业务回单 HT
    'CHQ_CASH': 100,      # 现金支票 XZ
    'CHQ_TRANS': 100,     # 转账支票 ZZ
    'DEBIT_CARD': 200,    # 借记卡成品卡（表外）
    'DEP_CERT': 120,      # 定期/储蓄存单 CD
    'PASSBOOK': 120,      # 活期存折 PB
    'LOAN_NOTE': 100,     # 贷款借据 JJ
    'LOSS_APP': 100,      # 挂失申请书 GS
    'OPEN_APP': 100,      # 开户申请书 KH
}
DEFAULT_TARGET = 100


def _unique_voucher_no(conn, prefix, branch_id, seq):
    """生成全局唯一凭证号；撞号（历史号码段）时向后递增跳过。"""
    base = '%s%02d' % (prefix, branch_id)
    while True:
        no = '%s%06d' % (base, seq)
        if not conn.execute('SELECT 1 FROM vouchers WHERE voucher_no=?', (no,)).fetchone():
            return no, seq
        seq += 1


def ensure_voucher_stock(conn):
    """为每个网点 × 每种凭证补足 STOCK 实例，返回补齐条数。幂等。"""
    inst_ids = [r[0] for r in conn.execute('SELECT id FROM institutions ORDER BY id').fetchall()]
    if not inst_ids:
        # 极端情况下机构尚未播种：至少覆盖教学主网点 5 与默认网点 1
        inst_ids = [1, 5]
    types = conn.execute('SELECT code, prefix FROM voucher_types ORDER BY code').fetchall()
    if not types:
        return 0
    ts = db.now()
    created = 0
    for bid in inst_ids:
        for t in types:
            code, prefix = t['code'], t['prefix']
            target = TARGET_STOCK.get(code, DEFAULT_TARGET)
            total = conn.execute(
                'SELECT COUNT(*) FROM vouchers WHERE branch_id=? AND type_code=?',
                (bid, code)).fetchone()[0]
            need = target - total
            if need <= 0:
                continue
            # 以该网点该类现有最大序号为起点，避免大量撞号循环
            seq = total + 1
            for _ in range(need):
                no, seq = _unique_voucher_no(conn, prefix, bid, seq)
                conn.execute(
                    'INSERT INTO vouchers(voucher_no,type_code,status,branch_id,batch_no,created_at,updated_at) '
                    'VALUES(?,?,?,?,?,?,?)',
                    (no, code, 'STOCK', bid, 'INIT-V21', ts, ts))
                created += 1
                seq += 1
    return created


def _write_version(conn):
    try:
        conn.execute(
            "INSERT INTO params(key,value) VALUES('schema_version','2.1.0') "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value")
    except Exception:
        try:
            conn.execute("INSERT OR REPLACE INTO params(key,value) VALUES('schema_version','2.1.0')")
        except Exception:
            pass


def migrate_v21(conn):
    created = ensure_voucher_stock(conn)
    _write_version(conn)
    try:
        conn.commit()
    except Exception:
        pass
    print('[v2.1] 凭证库存幂等补齐完成，新增 STOCK 凭证 %d 张（已存在的业务凭证未改动）' % created)
    return {'vouchers_created': created}


def register(routes):  # 与 v17-v20 挂载范式保持一致；v2.1 暂无独立 HTTP 路由
    return routes
