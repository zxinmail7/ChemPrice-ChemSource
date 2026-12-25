# -*- coding: utf-8 -*-
"""主力大宗化工品实时行情同步脚本（项目 A · 混合方案 C）。

设计思路：
  1. 11 种主力大宗化工品接入新浪财经免费公开期货主力连续合约接口（郑商所 / 大商所，免注册、单次批量请求），
     实时获取最新交易日真实成交价与涨跌幅；
  2. 其余 43 种无对应期货的精细化工品保留原有本地历史价格库（生意社100ppi），不做模拟伪造；
  3. 复用 scripts/update_prices.py 的校验与增量合并能力写入 data/cleaned/prices.csv，
     并在来源字段如实标明真实交易所合约名称与更新日期；
  4. 可选调用 POST /api/admin/prices/reload 实现后端免重启热刷新。

用法示例：
  python scripts/sync_live_prices.py
  python scripts/sync_live_prices.py --dry-run
  python scripts/sync_live_prices.py --reload-url http://127.0.0.1:8010/api/admin/prices/reload --token 你的口令
"""
import argparse
import os
import re
import sys
import tempfile

import httpx
import pandas as pd

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from update_prices import DEFAULT_PRICES_CSV, merge_price_csv, trigger_reload  # noqa: E402

# 主力大宗化工品 -> 新浪财经免费公开国内期货连续合约映射（单位均为 元/吨）
LIVE_FUTURES_MAP = [
    {"symbol": "nf_MA0", "material": "甲醇", "exchange": "郑商所", "contract": "MA0", "region": "华东市场"},
    {"symbol": "nf_SA0", "material": "纯碱", "exchange": "郑商所", "contract": "SA0", "region": "华东市场"},
    {"symbol": "nf_UR0", "material": "尿素", "exchange": "郑商所", "contract": "UR0", "region": "华东市场"},
    {"symbol": "nf_TA0", "material": "精对苯二甲酸", "exchange": "郑商所", "contract": "TA0", "region": "华东市场"},
    {"symbol": "nf_V0", "material": "聚氯乙烯", "exchange": "大商所", "contract": "V0", "region": "华东市场"},
    {"symbol": "nf_L0", "material": "聚乙烯", "exchange": "大商所", "contract": "L0", "region": "华东市场"},
    {"symbol": "nf_PP0", "material": "聚丙烯", "exchange": "大商所", "contract": "PP0", "region": "华东市场"},
    {"symbol": "nf_EG0", "material": "乙二醇", "exchange": "大商所", "contract": "EG0", "region": "华东市场"},
    {"symbol": "nf_EB0", "material": "苯乙烯", "exchange": "大商所", "contract": "EB0", "region": "华东市场"},
    {"symbol": "nf_BZ0", "material": "纯苯", "exchange": "大商所", "contract": "BZ0", "region": "华东市场"},
    {"symbol": "nf_PR0", "material": "聚酯切片", "exchange": "郑商所", "contract": "PR0", "region": "华东市场"},
]

SINA_BATCH_URL = "https://hq.sinajs.cn/list={symbols}"
_LINE_RE = re.compile(r'var\s+hq_str_(nf_[A-Za-z0-9]+)\s*=\s*"([^"]*)"')


def parse_sina_futures_response(text: str):
    """解析新浪国内期货批量行情文本，返回可直接合入 prices.csv 的记录列表。"""
    meta_by_sym = {item["symbol"]: item for item in LIVE_FUTURES_MAP}
    records = []

    for line in (text or "").splitlines():
        m = _LINE_RE.search(line.strip())
        if not m:
            continue
        sym, payload = m.group(1), m.group(2)
        if not payload or sym not in meta_by_sym:
            continue
        fields = payload.split(",")
        if len(fields) < 18:
            continue

        # 新浪国内期货字段：8=最新价, 9=结算价, 10=昨结算, 17=交易日期(YYYY-MM-DD)
        try:
            latest = float(fields[8] or 0)
            if latest <= 0:
                latest = float(fields[9] or 0)
            prev_settle = float(fields[10] or 0)
        except ValueError:
            continue

        trade_date = (fields[17] or "").strip()
        if latest <= 0 or not re.match(r"^\d{4}-\d{2}-\d{2}$", trade_date):
            continue

        change_pct = (
            round((latest - prev_settle) / prev_settle * 100.0, 2)
            if prev_settle > 0
            else float("nan")
        )
        meta = meta_by_sym[sym]
        records.append({
            "date": trade_date,
            "material": meta["material"],
            "region": meta["region"],
            "unit": "元/吨",
            "price": round(latest, 2),
            "change_pct": change_pct,
            "source": f"{meta['exchange']}主力期货实时行情({meta['contract']})",
        })

    return records


def fetch_live_quotes(timeout: float = 10.0):
    """单次批量拉取全部主力化工品真实行情（免注册、无额外依赖）。"""
    symbols = ",".join(item["symbol"] for item in LIVE_FUTURES_MAP)
    url = SINA_BATCH_URL.format(symbols=symbols)
    headers = {
        "Referer": "https://finance.sina.com.cn/",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    }
    resp = httpx.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    records = parse_sina_futures_response(resp.text)
    if not records:
        raise RuntimeError("未能从公开行情接口解析出任何有效报价，请检查网络连通性")
    return records


def sync_live_prices(
    target_csv: str = DEFAULT_PRICES_CSV,
    dry_run: bool = False,
    reload_url: str = "",
    token: str = "",
    timeout: float = 10.0,
):
    records = fetch_live_quotes(timeout=timeout)
    df_new = pd.DataFrame(records)

    fd, tmp_csv = tempfile.mkstemp(prefix="live_quotes_", suffix=".csv")
    os.close(fd)
    try:
        df_new.to_csv(tmp_csv, index=False, encoding="utf-8")
        summary = merge_price_csv(
            base_csv=target_csv,
            incoming_csv=tmp_csv,
            dry_run=dry_run,
        )
    finally:
        if os.path.exists(tmp_csv):
            os.remove(tmp_csv)

    summary["fetched_records"] = records
    if reload_url and not dry_run:
        summary["reload_response"] = trigger_reload(reload_url, token=token)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="拉取 11 种主力大宗化工品免费公开实时行情并增量更新 prices.csv"
    )
    parser.add_argument(
        "--target",
        default=DEFAULT_PRICES_CSV,
        help="目标行情 CSV 路径（默认 data/cleaned/prices.csv）",
    )
    parser.add_argument("--dry-run", action="store_true", help="仅拉取并预览，不写盘")
    parser.add_argument(
        "--reload-url",
        default="",
        help="可选：同步完成后热刷新后端缓存的 URL（如 http://127.0.0.1:8010/api/admin/prices/reload）",
    )
    parser.add_argument(
        "--token",
        default=os.getenv("API_TOKEN", ""),
        help="可选：热刷新接口访问口令（默认读取环境变量 API_TOKEN）",
    )
    args = parser.parse_args(argv)

    try:
        summary = sync_live_prices(
            target_csv=args.target,
            dry_run=args.dry_run,
            reload_url=args.reload_url,
            token=args.token,
        )
    except Exception as exc:
        print(f"[ERROR] 实时行情同步失败：{exc}", file=sys.stderr)
        return 1

    action = "演练预检（未写盘）" if args.dry_run else "已增量写入"
    print(
        f"[OK] {action}：成功拉取 {len(summary['fetched_records'])} 个主力品种真实行情，"
        f"合计 {summary['total_rows']} 条（覆盖 {summary['materials']} 种原料，"
        f"最新日期 {summary['latest_date']}）"
    )
    for r in summary["fetched_records"]:
        chg = f"{r['change_pct']:+.2f}%" if pd.notna(r["change_pct"]) else "—"
        print(
            f"  - {r['material']:<8} ¥{r['price']:>8.2f}/吨  ({chg:>7})  "
            f"{r['date']}  [{r['source']}]"
        )
    if summary.get("backup_path"):
        print(f"[BACKUP] 已备份原行情文件：{summary['backup_path']}")
    if summary.get("reload_response"):
        print(f"[RELOAD] 后端热刷新完成：{summary['reload_response']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
