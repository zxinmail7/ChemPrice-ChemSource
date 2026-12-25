# -*- coding: utf-8 -*-
"""ChemProcure 干净发布包 / 作品包一键打包脚本。

功能：
  - 扫描整个工作区，自动剔除所有敏感配置（.env / .env.prod / certs）、运行态日志与追踪（logs / data/trace）、
    SQLite 数据库（*.db）、前端构建产物（frontend/dist）、遗留旧前端（frontend_legacy / _archive）、
    依赖与缓存目录（.venv / node_modules / __pycache__ / .pytest_cache / .ruff_cache）、
    本地大模型权重（models / *.gguf）及历史压缩包（*.zip）。
  - 支持 --dry-run 演练模式：不生成 zip，仅打印包含与剔除明细、预计体积。
  - 支持 --out 指定输出路径，默认输出到 dist_release/ChemProcure_clean_YYYYMMDD.zip。

用法示例：
  python scripts/package_clean.py --dry-run
  python scripts/package_clean.py --out dist_release/ChemProcure_clean.zip
"""
import argparse
from collections import defaultdict
from datetime import datetime
import os
import sys
import zipfile

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 按目录名整目录跳过（不再递归进入，极大提速）
EXCLUDED_DIR_NAMES = {
    ".git": "版本控制目录 (.git)",
    ".venv": "Python 虚拟环境 (.venv)",
    "venv": "Python 虚拟环境 (venv)",
    "node_modules": "前端依赖 (node_modules)",
    "__pycache__": "Python 字节码缓存 (__pycache__)",
    ".pytest_cache": "Pytest 缓存 (.pytest_cache)",
    ".ruff_cache": "Ruff 缓存 (.ruff_cache)",
    ".mypy_cache": "Mypy 缓存 (.mypy_cache)",
    "logs": "运行态日志目录 (logs/)",
    "models": "本地大模型与二进制 (models/)",
    "frontend_legacy": "遗留旧版 Vue 前端 (frontend_legacy/)",
    "_archive": "历史归档目录 (_archive/)",
    "dist_release": "打包输出目录 (dist_release/)",
    "certs": "TLS 私钥证书目录 (certs/)",
    "pgdata": "数据库数据目录 (pgdata/)",
    ".vscode": "编辑器配置 (.vscode)",
    ".idea": "编辑器配置 (.idea)",
}

# 按相对路径片段跳过
EXCLUDED_REL_SUBDIRS = {
    "data/trace": "运行态追踪日志 (data/trace/)",
    "data/runtime": "运行态持久化目录 (data/runtime/)",
    "frontend/dist": "前端构建产物 (frontend/dist/)",
}

ALLOWED_ENV_EXAMPLES = {".env.example", ".env.prod.example"}


def _human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{size:.2f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{size:.2f} GB"


def _classify_excluded_file(rel_posix: str, filename: str):
    lower = filename.lower()
    if filename in ALLOWED_ENV_EXAMPLES:
        return None
    if filename == ".env" or filename.startswith(".env."):
        return "敏感环境文件 (.env*)"
    if lower.endswith((".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3")):
        return "运行态数据库 (*.db)"
    if lower.endswith((".pyc", ".pyo")):
        return "Python 字节码 (*.pyc)"
    if lower.endswith(".gguf"):
        return "本地模型权重 (*.gguf)"
    if lower.endswith(".zip"):
        return "历史压缩包 (*.zip)"
    if ".bak." in lower:
        return "备份文件 (*.bak.*)"
    if lower.endswith((".pem", ".key")):
        return "证书与私钥 (*.pem/*.key)"
    if lower in (".ds_store", "thumbs.db"):
        return "系统垃圾文件"
    return None


def _dir_size(path: str) -> int:
    total = 0
    for cur, _, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(cur, fn))
            except OSError:
                pass
    return total


def scan_workspace(root_dir: str):
    """扫描目录，返回 (included_files, excluded_stats)。"""
    included = []
    excluded = defaultdict(lambda: {"count": 0, "bytes": 0, "samples": []})

    for cur_dir, dirnames, filenames in os.walk(root_dir):
        rel_dir = os.path.relpath(cur_dir, root_dir).replace("\\", "/")
        if rel_dir == ".":
            rel_dir = ""

        # 过滤子目录（原地修改 dirnames 阻止 os.walk 深入）
        kept_dirs = []
        for d in sorted(dirnames):
            rel_child = f"{rel_dir}/{d}" if rel_dir else d
            full_child = os.path.join(cur_dir, d)
            reason = EXCLUDED_DIR_NAMES.get(d)
            if not reason:
                for sub_key, sub_reason in EXCLUDED_REL_SUBDIRS.items():
                    if rel_child == sub_key or rel_child.endswith("/" + sub_key):
                        reason = sub_reason
                        break
            if reason:
                sz = _dir_size(full_child)
                rec = excluded[reason]
                rec["count"] += 1
                rec["bytes"] += sz
                if len(rec["samples"]) < 4:
                    rec["samples"].append(rel_child + "/")
            else:
                kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fn in sorted(filenames):
            rel_file = f"{rel_dir}/{fn}" if rel_dir else fn
            full_file = os.path.join(cur_dir, fn)
            reason = _classify_excluded_file(rel_file, fn)
            try:
                fsize = os.path.getsize(full_file)
            except OSError:
                fsize = 0
            if reason:
                rec = excluded[reason]
                rec["count"] += 1
                rec["bytes"] += fsize
                if len(rec["samples"]) < 4:
                    rec["samples"].append(rel_file)
            else:
                included.append((full_file, rel_file, fsize))

    return included, dict(excluded)


def build_package(root_dir: str, out_path: str, dry_run: bool = False):
    included, excluded = scan_workspace(root_dir)
    raw_total = sum(sz for _, _, sz in included)
    excl_total = sum(v["bytes"] for v in excluded.values())

    print("=== ChemProcure 干净发布包打包报告 ===")
    print(f"扫描根目录：{root_dir}")
    print(f"运行模式  ：{'演练模式 (--dry-run，不写盘)' if dry_run else '正式打包'}")
    print(f"拟收录文件：{len(included)} 个（原始总大小 {_human_size(raw_total)}）")
    print(f"已剔除体积：{_human_size(excl_total)}（共 {len(excluded)} 类）")
    print("\n--- 剔除明细 ---")
    for reason, info in sorted(excluded.items(), key=lambda kv: -kv[1]["bytes"]):
        samples = ", ".join(info["samples"])
        print(f"  - {reason}: {info['count']} 项 / {_human_size(info['bytes'])}  [示例: {samples}]")

    if dry_run:
        return {"dry_run": True, "included_count": len(included), "raw_bytes": raw_total, "excluded_bytes": excl_total}

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for full_file, rel_file, _ in included:
            zf.write(full_file, arcname=rel_file)

    zip_bytes = os.path.getsize(out_path)
    print(f"\n[OK] 干净发布包已生成：{out_path}")
    print(f"[SIZE] 压缩后总大小：{_human_size(zip_bytes)}（压缩率 {zip_bytes / max(raw_total, 1) * 100:.1f}%）")
    return {
        "dry_run": False,
        "out_path": out_path,
        "included_count": len(included),
        "raw_bytes": raw_total,
        "zip_bytes": zip_bytes,
        "excluded_bytes": excl_total,
    }


def main():
    default_name = f"ChemProcure_clean_{datetime.now().strftime('%Y%m%d')}.zip"
    ap = argparse.ArgumentParser(description="一键打包不含密钥、日志、DB、构建产物与缓存的干净发布包")
    ap.add_argument("--root", default=ROOT_DIR, help="仓库根目录")
    ap.add_argument(
        "--out",
        default=os.path.join(ROOT_DIR, "dist_release", default_name),
        help="输出 zip 路径",
    )
    ap.add_argument("--dry-run", action="store_true", help="仅统计与打印剔除明细，不实际写出 zip")
    args = ap.parse_args()
    build_package(args.root, args.out, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
