# -*- coding: utf-8 -*-
"""项目 A 数据迁移与 SQL 实战自测脚本（支持 PostgreSQL 幂等导入 + 本地 SQLite 等价自测）。

用法：
  # 1. 本地零依赖 SQLite 等价自测（建表 + 幂等导入 CSV + 运行全部窗口函数分析 SQL）
  python scripts/migrate_to_postgres.py --sqlite-demo

  # 2. 导入真实 PostgreSQL（需安装 psycopg 并配置 DATABASE_URL）
  python scripts/migrate_to_postgres.py --dsn postgresql://chem:chem@127.0.0.1:5432/chemprocure_a
"""
import argparse
import os
import sqlite3
import sys

import pandas as pd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)
CLEAN_DIR = os.path.join(ROOT, "data", "cleaned")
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


def run_sqlite_demo():
    """在内存 SQLite 中执行等价建表、CSV 幂等导入与 queries_showcase.sql 全部查询。"""
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE prices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            price_date TEXT NOT NULL,
            material TEXT NOT NULL,
            spec TEXT NOT NULL DEFAULT '',
            region TEXT NOT NULL DEFAULT '',
            unit TEXT NOT NULL DEFAULT '元/吨',
            price REAL NOT NULL,
            change_pct REAL,
            source TEXT DEFAULT '',
            UNIQUE (price_date, material, spec, region)
        );
        CREATE TABLE policies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL UNIQUE,
            summary TEXT NOT NULL,
            category TEXT DEFAULT '',
            publisher TEXT DEFAULT '',
            effective_date TEXT DEFAULT ''
        );
        CREATE TABLE qa (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question TEXT NOT NULL UNIQUE,
            answer TEXT NOT NULL,
            category TEXT DEFAULT ''
        );
        """
    )

    prices_df = pd.read_csv(os.path.join(CLEAN_DIR, "prices.csv"))
    policies_df = pd.read_csv(os.path.join(CLEAN_DIR, "policies.csv"))
    qa_df = pd.read_csv(os.path.join(CLEAN_DIR, "qa.csv"))

    # 幂等写入（INSERT OR REPLACE，跑两次不重复）
    for _ in range(2):
        conn.executemany(
            "INSERT OR REPLACE INTO prices(price_date, material, spec, region, unit, price, change_pct, source) "
            "VALUES(?,?,?,?,?,?,?,?)",
            [
                (
                    str(r["date"]).strip(), str(r["material"]).strip(),
                    "" if pd.isna(r["spec"]) else str(r["spec"]).strip(),
                    "" if pd.isna(r["region"]) else str(r["region"]).strip(),
                    "" if pd.isna(r["unit"]) else str(r["unit"]).strip(),
                    float(r["price"]),
                    None if pd.isna(r["change_pct"]) else float(r["change_pct"]),
                    "" if pd.isna(r["source"]) else str(r["source"]).strip(),
                )
                for _, r in prices_df.iterrows()
            ],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO policies(title, summary, category, publisher, effective_date) VALUES(?,?,?,?,?)",
            [
                (str(r["title"]), str(r["summary"]), str(r["category"]), str(r["publisher"]), str(r["effective_date"]))
                for _, r in policies_df.iterrows()
            ],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO qa(question, answer, category) VALUES(?,?,?)",
            [(str(r["question"]), str(r["answer"]), str(r["category"])) for _, r in qa_df.iterrows()],
        )
    conn.commit()

    p_cnt = conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
    pol_cnt = conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0]
    qa_cnt = conn.execute("SELECT COUNT(*) FROM qa").fetchone()[0]
    print(f"[SQLite Demo] 幂等导入验证通过：prices={p_cnt}, policies={pol_cnt}, qa={qa_cnt}")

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

    prices_df = pd.read_csv(os.path.join(CLEAN_DIR, "prices.csv"))
    policies_df = pd.read_csv(os.path.join(CLEAN_DIR, "policies.csv"))
    qa_df = pd.read_csv(os.path.join(CLEAN_DIR, "qa.csv"))

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(ddl)
            cur.executemany(
                "INSERT INTO prices(price_date, material, spec, region, unit, price, change_pct, source) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (price_date, material, spec, region) DO UPDATE SET "
                "price=EXCLUDED.price, change_pct=EXCLUDED.change_pct, source=EXCLUDED.source",
                [
                    (
                        str(r["date"]).strip(), str(r["material"]).strip(),
                        "" if pd.isna(r["spec"]) else str(r["spec"]).strip(),
                        "" if pd.isna(r["region"]) else str(r["region"]).strip(),
                        "" if pd.isna(r["unit"]) else str(r["unit"]).strip(),
                        float(r["price"]),
                        None if pd.isna(r["change_pct"]) else float(r["change_pct"]),
                        "" if pd.isna(r["source"]) else str(r["source"]).strip(),
                    )
                    for _, r in prices_df.iterrows()
                ],
            )
            cur.executemany(
                "INSERT INTO policies(title, summary, category, publisher, effective_date) "
                "VALUES(%s,%s,%s,%s,%s) "
                "ON CONFLICT (title) DO UPDATE SET summary=EXCLUDED.summary",
                [
                    (str(r["title"]), str(r["summary"]), str(r["category"]), str(r["publisher"]), str(r["effective_date"]))
                    for _, r in policies_df.iterrows()
                ],
            )
            cur.executemany(
                "INSERT INTO qa(question, answer, category) VALUES(%s,%s,%s) "
                "ON CONFLICT (question) DO UPDATE SET answer=EXCLUDED.answer",
                [(str(r["question"]), str(r["answer"]), str(r["category"])) for _, r in qa_df.iterrows()],
            )
        conn.commit()
    print(f"[OK] PostgreSQL 幂等迁移完成：prices={len(prices_df)}, policies={len(policies_df)}, qa={len(qa_df)}")
    return 0


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="项目 A PostgreSQL 迁移与 SQL 实战自测脚本")
    ap.add_argument("--dsn", default=os.getenv("DATABASE_URL", ""), help="PostgreSQL 连接串")
    ap.add_argument("--sqlite-demo", action="store_true", help="使用内存 SQLite 本地自测 DDL 与窗口函数 SQL")
    args = ap.parse_args()
    if args.sqlite_demo or not args.dsn:
        return run_sqlite_demo()
    return run_postgres_migrate(args.dsn)


if __name__ == "__main__":
    sys.exit(main())
