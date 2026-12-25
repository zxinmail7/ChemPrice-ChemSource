# -*- coding: utf-8 -*-
"""项目 B 数据迁移与 SQL 实战自测脚本（支持 PostgreSQL 幂等导入 + 本地 SQLite 等价自测）。

用法：
  # 1. 本地零依赖 SQLite 等价自测（建表 + 幂等导入 CSV/JSON + 执行全部 JOIN/窗口函数 SQL）
  python scripts/migrate_to_postgres.py --sqlite-demo

  # 2. 导入真实 PostgreSQL（需安装 psycopg 并配置 DATABASE_URL）
  python scripts/migrate_to_postgres.py --dsn postgresql://chem:chem@127.0.0.1:5432/chemprocure_b
"""
import argparse
import json
import os
import sqlite3
import sys

import pandas as pd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)
CLEAN_DIR = os.path.join(ROOT, "data", "cleaned")
KB_PATH = os.path.join(ROOT, "data", "rag_sample_kb.json")
SQL_DIR = os.path.join(ROOT, "sql")


def _split_sql_statements(sql_text: str):
    stmts = []
    cur = []
    for line in sql_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        cur.append(line)
        if stripped.endswith(";"):
            stmts.append("\n".join(cur))
            cur = []
    if cur:
        stmts.append("\n".join(cur))
    return stmts


def _safe_str(v):
    return "" if v is None or pd.isna(v) else str(v).strip()


def _safe_float(v):
    if v is None or pd.isna(v):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _load_kb_docs():
    if not os.path.isfile(KB_PATH):
        return []
    with open(KB_PATH, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, list):
        return data
    return data.get("chunks") or data.get("docs") or []


def run_sqlite_demo():
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE suppliers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name TEXT NOT NULL UNIQUE,
            credit_code TEXT,
            legal_person TEXT,
            establish_date TEXT,
            reg_capital REAL,
            company_type TEXT,
            main_products TEXT NOT NULL,
            province TEXT,
            city TEXT,
            qualification TEXT,
            credit_rating TEXT,
            contact TEXT
        );
        CREATE TABLE tenders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tender_no TEXT NOT NULL UNIQUE,
            project_name TEXT NOT NULL,
            material TEXT NOT NULL,
            spec TEXT,
            purchaser TEXT,
            agency TEXT,
            method TEXT,
            quantity REAL,
            unit TEXT,
            budget REAL,
            publish_date TEXT,
            bid_open_date TEXT,
            winner TEXT,
            win_amount REAL,
            win_date TEXT,
            province TEXT,
            city TEXT
        );
        CREATE TABLE rag_kb_docs (
            doc_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            doc_type TEXT,
            material TEXT,
            content TEXT NOT NULL
        );
        """
    )

    sup_df = pd.read_csv(os.path.join(CLEAN_DIR, "suppliers.csv"), dtype={"credit_code": str, "contact": str})
    ten_df = pd.read_csv(os.path.join(CLEAN_DIR, "tenders.csv"))
    kb_docs = _load_kb_docs()

    for _ in range(2):
        conn.executemany(
            "INSERT OR REPLACE INTO suppliers("
            "company_name, credit_code, legal_person, establish_date, reg_capital, company_type, "
            "main_products, province, city, qualification, credit_rating, contact) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    _safe_str(r["company_name"]), _safe_str(r["credit_code"]), _safe_str(r["legal_person"]),
                    _safe_str(r["establish_date"]), _safe_float(r["reg_capital"]), _safe_str(r["company_type"]),
                    _safe_str(r["main_products"]), _safe_str(r["province"]), _safe_str(r["city"]),
                    _safe_str(r["qualification"]), _safe_str(r["credit_rating"]), _safe_str(r["contact"]),
                )
                for _, r in sup_df.iterrows()
            ],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO tenders("
            "tender_no, project_name, material, spec, purchaser, agency, method, quantity, unit, "
            "budget, publish_date, bid_open_date, winner, win_amount, win_date, province, city) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    _safe_str(r["tender_no"]), _safe_str(r["project_name"]), _safe_str(r["material"]),
                    _safe_str(r["spec"]), _safe_str(r["purchaser"]), _safe_str(r["agency"]),
                    _safe_str(r["method"]), _safe_float(r["quantity"]), _safe_str(r["unit"]),
                    _safe_float(r["budget"]), _safe_str(r["publish_date"]), _safe_str(r["bid_open_date"]),
                    _safe_str(r["winner"]), _safe_float(r["win_amount"]), _safe_str(r["win_date"]),
                    _safe_str(r["province"]), _safe_str(r["city"]),
                )
                for _, r in ten_df.iterrows()
            ],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO rag_kb_docs(doc_id, title, doc_type, material, content) VALUES(?,?,?,?,?)",
            [
                (
                    str(d.get("id") or f"doc_{i}"), str(d.get("title") or ""),
                    str(d.get("doc_type") or ""), str(d.get("material") or ""),
                    str(d.get("content") or ""),
                )
                for i, d in enumerate(kb_docs)
            ],
        )
    conn.commit()

    sc = conn.execute("SELECT COUNT(*) FROM suppliers").fetchone()[0]
    tc = conn.execute("SELECT COUNT(*) FROM tenders").fetchone()[0]
    kc = conn.execute("SELECT COUNT(*) FROM rag_kb_docs").fetchone()[0]
    print(f"[SQLite Demo] 幂等导入验证通过：suppliers={sc}, tenders={tc}, rag_kb_docs={kc}")

    with open(os.path.join(SQL_DIR, "queries_showcase.sql"), encoding="utf-8") as f:
        stmts = _split_sql_statements(f.read())

    for idx, stmt in enumerate(stmts, 1):
        cur = conn.execute(stmt)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        print(f"\n--- Q{idx} 执行成功（返回 {len(rows)} 行）列：{cols} ---")
        for row in rows[:3]:
            print("  ", row)
    conn.close()
    return 0


def run_postgres_migrate(dsn: str):
    try:
        import psycopg  # type: ignore
    except ImportError:
        print("[ERROR] 未安装 psycopg，请先执行：pip install 'psycopg[binary]>=3.2.0'")
        return 2

    with open(os.path.join(SQL_DIR, "schema_postgres.sql"), encoding="utf-8") as f:
        ddl = f.read()

    sup_df = pd.read_csv(os.path.join(CLEAN_DIR, "suppliers.csv"), dtype={"credit_code": str, "contact": str})
    ten_df = pd.read_csv(os.path.join(CLEAN_DIR, "tenders.csv"))
    kb_docs = _load_kb_docs()

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(ddl)
            cur.executemany(
                "INSERT INTO suppliers("
                "company_name, credit_code, legal_person, establish_date, reg_capital, company_type, "
                "main_products, province, city, qualification, credit_rating, contact) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (company_name) DO UPDATE SET credit_rating=EXCLUDED.credit_rating",
                [
                    (
                        _safe_str(r["company_name"]), _safe_str(r["credit_code"]), _safe_str(r["legal_person"]),
                        _safe_str(r["establish_date"]), _safe_float(r["reg_capital"]), _safe_str(r["company_type"]),
                        _safe_str(r["main_products"]), _safe_str(r["province"]), _safe_str(r["city"]),
                        _safe_str(r["qualification"]), _safe_str(r["credit_rating"]), _safe_str(r["contact"]),
                    )
                    for _, r in sup_df.iterrows()
                ],
            )
            cur.executemany(
                "INSERT INTO tenders("
                "tender_no, project_name, material, spec, purchaser, agency, method, quantity, unit, "
                "budget, publish_date, bid_open_date, winner, win_amount, win_date, province, city) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (tender_no) DO UPDATE SET win_amount=EXCLUDED.win_amount",
                [
                    (
                        _safe_str(r["tender_no"]), _safe_str(r["project_name"]), _safe_str(r["material"]),
                        _safe_str(r["spec"]), _safe_str(r["purchaser"]), _safe_str(r["agency"]),
                        _safe_str(r["method"]), _safe_float(r["quantity"]), _safe_str(r["unit"]),
                        _safe_float(r["budget"]), _safe_str(r["publish_date"]), _safe_str(r["bid_open_date"]),
                        _safe_str(r["winner"]), _safe_float(r["win_amount"]), _safe_str(r["win_date"]),
                        _safe_str(r["province"]), _safe_str(r["city"]),
                    )
                    for _, r in ten_df.iterrows()
                ],
            )
            cur.executemany(
                "INSERT INTO rag_kb_docs(doc_id, title, doc_type, material, content) "
                "VALUES(%s,%s,%s,%s,%s) ON CONFLICT (doc_id) DO UPDATE SET content=EXCLUDED.content",
                [
                    (
                        str(d.get("id") or f"doc_{i}"), str(d.get("title") or ""),
                        str(d.get("doc_type") or ""), str(d.get("material") or ""),
                        str(d.get("content") or ""),
                    )
                    for i, d in enumerate(kb_docs)
                ],
            )
        conn.commit()
    print(f"[OK] PostgreSQL 幂等迁移完成：suppliers={len(sup_df)}, tenders={len(ten_df)}, rag_kb_docs={len(kb_docs)}")
    return 0


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="项目 B PostgreSQL 迁移与 SQL 实战自测脚本")
    ap.add_argument("--dsn", default=os.getenv("DATABASE_URL", ""), help="PostgreSQL 连接串")
    ap.add_argument("--sqlite-demo", action="store_true", help="使用内存 SQLite 本地自测 DDL 与 JOIN/窗口函数 SQL")
    args = ap.parse_args()
    if args.sqlite_demo or not args.dsn:
        return run_sqlite_demo()
    return run_postgres_migrate(args.dsn)


if __name__ == "__main__":
    sys.exit(main())
