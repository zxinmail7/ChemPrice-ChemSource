import os
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "http://127.0.0.1:8010/"


def wait_ready(proc, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("后端进程提前退出")
        try:
            urllib.request.urlopen(URL, timeout=1)
            return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("后端未在超时时间内就绪")


def run(cmd, cwd=ROOT):
    print(f"\n>>> {' '.join(cmd)}")
    return subprocess.run(cmd, cwd=cwd).returncode


def main():
    env = dict(os.environ)
    env["LLM_MODE"] = "rule"
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app",
         "--host", "127.0.0.1", "--port", "8010"],
        cwd=os.path.join(ROOT, "backend"), env=env,
    )
    codes = []
    try:
        wait_ready(server)
        codes.append(run([sys.executable, "scripts/smoke_test.py"]))
        codes.append(run([sys.executable, "-m", "pytest", "tests", "-q"]))
        codes.append(run([sys.executable, "scripts/eval.py"]))
        codes.append(run([sys.executable, "scripts/check_contract.py"]))
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except Exception:
            server.kill()
    print("\n=== run_all 汇总 ===")
    failed = [c for c in codes if c != 0]
    print("全部通过" if not failed else f"{len(failed)} 项失败：{codes}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
