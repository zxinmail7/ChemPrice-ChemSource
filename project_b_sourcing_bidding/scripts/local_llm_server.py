# -*- coding: utf-8 -*-
"""本地零 Key OpenAI 兼容推理服务启动器（基于 llama.cpp 原生 llama-server.exe + Qwen2.5-1.5B-Instruct）。

用法：
  python scripts/local_llm_server.py --port 11435
"""
import argparse
import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)
DEFAULT_EXE = os.path.join(ROOT, "models", "llama-bin", "llama-server.exe")
DEFAULT_MODEL = os.path.join(ROOT, "models", "qwen2.5-1.5b-instruct-q4_k_m.gguf")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=DEFAULT_EXE)
    ap.add_argument("--model", default=os.getenv("LOCAL_GGUF_PATH", DEFAULT_MODEL))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=11435)
    ap.add_argument("--ctx", type=int, default=4096)
    ap.add_argument("--threads", type=int, default=max(2, (os.cpu_count() or 4) - 1))
    args = ap.parse_args()

    if not os.path.isfile(args.exe):
        raise FileNotFoundError(f"未找到 llama-server.exe：{args.exe}")
    if not os.path.isfile(args.model):
        raise FileNotFoundError(f"未找到 GGUF 模型文件：{args.model}")

    cmd = [
        args.exe,
        "-m", args.model,
        "--host", args.host,
        "--port", str(args.port),
        "-c", str(args.ctx),
        "-t", str(args.threads),
        "--alias", "qwen2.5-1.5b-instruct",
    ]
    return subprocess.call(cmd)


if __name__ == "__main__":
    sys.exit(main() or 0)
