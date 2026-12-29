# -*- coding: utf-8 -*-
"""命令行导入上市银行面板数据（也可在平台“上市银行分析→数据导入”中执行）。"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import db, market


def main():
    if len(sys.argv) < 2:
        print('用法: python tools/import_panel.py <xlsx路径> [version]')
        sys.exit(1)
    path = sys.argv[1]
    version = sys.argv[2] if len(sys.argv) > 2 else 'v1.0'
    db.init_db()
    conn = db.connect()
    try:
        rep = market.import_panel(conn, path, 8, version)
    finally:
        conn.close()
    print(json.dumps({k: v for k, v in rep.items() if k != 'errors'}, ensure_ascii=False, indent=2))
    if rep.get('errors'):
        print('前 5 条错误：')
        for e in rep['errors'][:5]:
            print(' ', e)


if __name__ == '__main__':
    main()
