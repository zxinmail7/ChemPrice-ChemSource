# -*- coding: utf-8 -*-
"""行情数据增量更新与热刷新脚本（项目 A）。

用法示例：
  python scripts/update_prices.py --input new_quotes.csv
  python scripts/update_prices.py --input new_quotes.csv --reload-url http://127.0.0.1:8010/api/admin/prices/reload --token 你的口令
  python scripts/update_prices.py --input new_quotes.csv --dry-run
"""
import argparse
import os
import shutil
import sys
import tempfile
from datetime import datetime

import httpx
import pandas as pd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)
DEFAULT_PRICES_CSV = os.path.join(ROOT_DIR, "data", "cleaned", "prices.csv")
PRICE_COLS = ["date", "material", "spec", "region", "unit", "price", "change_pct", "source"]


def _validate_date(raw, row_no):
    text = str(raw).strip()
    try:
        dt = datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"第 {row_no} 行日期格式非法（需 YYYY-MM-DD）：{text!r}") from exc
    return dt.strftime("%Y-%m-%d")


def _clean_text(val, default=""):
    if val is None or pd.isna(val):
        return default
    text = str(val).strip()
    return default if (not text or text.lower() == "nan") else text


def _build_defaults_map(base_df):
    """为每种原料记录最新一行的默认 spec/region/unit/source。"""
    defaults = {}
    if base_df.empty:
        return defaults
    ordered = base_df.sort_values("date")
    for _, row in ordered.iterrows():
        mat = _clean_text(row.get("material"))
        if not mat:
            continue
        defaults[mat] = {
            "spec": _clean_text(row.get("spec"), ""),
            "region": _clean_text(row.get("region"), "华东市场"),
            "unit": _clean_text(row.get("unit"), "元/吨"),
            "source": _clean_text(row.get("source"), "手动导入"),
        }
    return defaults


def _validate_and_normalize_incoming(incoming_df, defaults):
    req = ("date", "material", "price")
    missing = [c for c in req if c not in incoming_df.columns]
    if missing:
        raise ValueError(f"待导入 CSV 缺少必需列：{', '.join(missing)}")

    rows = []
    for idx, row in incoming_df.iterrows():
        row_no = idx + 2  # CSV 行号（含表头）
        date_str = _validate_date(row.get("date"), row_no)
        material = _clean_text(row.get("material"))
        if not material:
            raise ValueError(f"第 {row_no} 行原料名称为空")
        try:
            price = float(row.get("price"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"第 {row_no} 行价格不是数字：{row.get('price')!r}") from exc
        if pd.isna(price) or price <= 0:
            raise ValueError(f"第 {row_no} 行价格必须大于 0：{price!r}")

        fallback = defaults.get(material, {})
        raw_chg = row.get("change_pct") if "change_pct" in incoming_df.columns else None
        chg = pd.to_numeric(raw_chg, errors="coerce") if raw_chg is not None else float("nan")
        rows.append({
            "date": date_str,
            "material": material,
            "spec": _clean_text(row.get("spec") if "spec" in incoming_df.columns else None, fallback.get("spec", "")),
            "region": _clean_text(row.get("region") if "region" in incoming_df.columns else None, fallback.get("region", "华东市场")),
            "unit": _clean_text(row.get("unit") if "unit" in incoming_df.columns else None, fallback.get("unit", "元/吨")),
            "price": round(price, 2),
            "change_pct": float(chg) if not pd.isna(chg) else float("nan"),
            "source": _clean_text(row.get("source") if "source" in incoming_df.columns else None, fallback.get("source", "手动导入")),
        })
    return pd.DataFrame(rows, columns=PRICE_COLS)


def merge_price_csv(base_csv, incoming_csv, out_csv=None, backup_dir=None, dry_run=False):
    """校验并增量合并行情 CSV（按 date+material+spec+region 去重，缺涨跌幅自动计算）。"""
    target = out_csv or base_csv
    if os.path.exists(base_csv):
        base_df = pd.read_csv(base_csv)
    else:
        base_df = pd.DataFrame(columns=PRICE_COLS)
    incoming_raw = pd.read_csv(incoming_csv)
    if incoming_raw.empty:
        raise ValueError("待导入 CSV 为空，未做任何改动")

    defaults = _build_defaults_map(base_df)
    inc_df = _validate_and_normalize_incoming(incoming_raw, defaults)

    for col in PRICE_COLS:
        if col not in base_df.columns:
            base_df[col] = float("nan") if col in ("price", "change_pct") else ""
    base_df = base_df[PRICE_COLS].copy()
    base_df["date"] = base_df["date"].astype(str).str.strip()
    base_df["material"] = base_df["material"].astype(str).str.strip()
    base_df["spec"] = base_df["spec"].fillna("").astype(str).str.strip()
    base_df["region"] = base_df["region"].fillna("").astype(str).str.strip()
    base_df["price"] = pd.to_numeric(base_df["price"], errors="coerce")
    base_df["change_pct"] = pd.to_numeric(base_df["change_pct"], errors="coerce")

    combined = pd.concat([base_df, inc_df], ignore_index=True)
    combined = combined.drop_duplicates(
        subset=["date", "material", "spec", "region"],
        keep="last",
    )
    combined = combined.sort_values(["material", "spec", "region", "date"]).reset_index(drop=True)

    # 缺失 change_pct 时按同组上一交易日自动补算
    prev_price = combined.groupby(["material", "spec", "region"])["price"].shift(1)
    calc_chg = ((combined["price"] - prev_price) / prev_price * 100.0).round(2)
    need_calc = combined["change_pct"].isna()
    combined.loc[need_calc & prev_price.notna() & (prev_price > 0), "change_pct"] = calc_chg[
        need_calc & prev_price.notna() & (prev_price > 0)
    ]
    combined.loc[combined["change_pct"].isna(), "change_pct"] = 0.0
    combined["change_pct"] = combined["change_pct"].round(2)
    combined = combined.sort_values(["material", "date"]).reset_index(drop=True)

    backup_path = None
    if not dry_run:
        target_dir = os.path.dirname(os.path.abspath(target))
        os.makedirs(target_dir, exist_ok=True)
        if os.path.exists(target):
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            b_dir = backup_dir or target_dir
            os.makedirs(b_dir, exist_ok=True)
            backup_path = os.path.join(b_dir, f"{os.path.basename(target)}.bak.{stamp}")
            shutil.copy2(target, backup_path)
        fd, tmp_path = tempfile.mkstemp(prefix="prices_", suffix=".tmp", dir=target_dir)
        os.close(fd)
        try:
            combined.to_csv(tmp_path, index=False, encoding="utf-8")
            os.replace(tmp_path, target)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    return {
        "added_or_updated": int(len(inc_df)),
        "total_rows": int(len(combined)),
        "materials": int(combined["material"].nunique()) if not combined.empty else 0,
        "latest_date": str(combined["date"].max()) if not combined.empty else "",
        "backup_path": backup_path,
        "dry_run": bool(dry_run),
    }


def trigger_reload(reload_url, token=""):
    """通知运行中的项目 A 后端热刷新行情缓存。"""
    headers = {"X-API-Token": token.strip()} if token and token.strip() else {}
    with httpx.Client(timeout=10.0, trust_env=False) as client:
        resp = client.post(reload_url, headers=headers)
        resp.raise_for_status()
        return resp.json()


def main():
    ap = argparse.ArgumentParser(description="增量更新项目 A 行情数据并可选触发热刷新")
    ap.add_argument("--base", default=DEFAULT_PRICES_CSV, help="基础 prices.csv 路径")
    ap.add_argument("--input", required=True, help="待合并的新报价 CSV 路径")
    ap.add_argument("--out", default=None, help="输出路径（默认原地原子替换 --base）")
    ap.add_argument("--backup-dir", default=None, help="备份文件存放目录")
    ap.add_argument("--dry-run", action="store_true", help="仅校验和演练，不写盘")
    ap.add_argument("--reload-url", default="", help="可选：如 http://127.0.0.1:8010/api/admin/prices/reload")
    ap.add_argument("--token", default="", help="可选：访问热刷新接口的 API_TOKEN")
    args = ap.parse_args()

    summary = merge_price_csv(
        args.base,
        args.input,
        out_csv=args.out,
        backup_dir=args.backup_dir,
        dry_run=args.dry_run,
    )
    print(
        f"[OK] 处理 {summary['added_or_updated']} 条新报价 | "
        f"合并后总行数={summary['total_rows']} | 原料={summary['materials']} 种 | "
        f"最新日期={summary['latest_date']} | dry_run={summary['dry_run']}"
    )
    if summary["backup_path"]:
        print(f"[BACKUP] 已备份旧文件：{summary['backup_path']}")
    if args.reload_url and not args.dry_run:
        r = trigger_reload(args.reload_url, token=args.token)
        print(f"[RELOAD] 热刷新成功：{r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
