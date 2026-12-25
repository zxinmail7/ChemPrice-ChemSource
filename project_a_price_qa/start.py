# -*- coding: utf-8 -*-
"""
项目 A（化工原料智能问价与行情分析 Agent）一键启动
用法：双击 start.bat，或命令行 python start.py
行为：读取 .env 里的 PORT（默认 8010）→ 启动后端 → 打开浏览器。
      大模型等配置同样来自 .env；没有配置模型时走检索兜底，服务照常可用。
"""
import os
import socket
import subprocess
import sys
import time
import webbrowser

BASE = os.path.dirname(os.path.abspath(__file__))
FRONTEND_URL_TPL = "http://127.0.0.1:{port}/app/"   # 前端由后端托管在 /app/


def read_port():
    """只从 .env 里取 PORT，其余配置由 main.py 通过 python-dotenv 加载"""
    port = 8010
    env_path = os.path.join(BASE, ".env")
    if os.path.exists(env_path):
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("PORT="):
                    value = line[5:].strip()
                    if value.isdigit():
                        port = int(value)
    return port


def port_open(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(1)
    try:
        sock.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        sock.close()


def main():
    port = read_port()
    print("=" * 52)
    print("  项目 A · 化工原料智能问价与行情分析 Agent")
    print("=" * 52)

    if port_open(port):
        print("\n[后端] 已在运行 (端口 %d)，跳过启动" % port)
    else:
        print("\n[后端] 启动中 (端口 %d) ..." % port)
        subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app",
             "--host", "127.0.0.1", "--port", str(port)],
            cwd=os.path.join(BASE, "backend"),
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        )

    # 首次启动要加载分词词典，约需 15~20 秒；等服务真正可访问后再打开浏览器
    deadline = time.time() + 60
    while not port_open(port):
        if time.time() > deadline:
            print("\n[警告] 等待 60 秒后服务仍未就绪，请查看后端窗口的报错信息。")
            break
        time.sleep(1)

    url = FRONTEND_URL_TPL.format(port=port)
    if not os.path.isdir(os.path.join(BASE, "frontend", "dist")):
        print("\n[提示] 未检测到 frontend/dist，若需通过 /app/ 访问请先运行：")
        print("       cd frontend && npm install && npm run build")
        print("       或开发模式运行：cd frontend && npm run dev（访问 http://127.0.0.1:5173）")
    else:
        webbrowser.open(url)

    print("\n" + "=" * 52)
    print("  启动完成！")
    print("  前端（构建版）: " + url)
    print("  前端（Vite开发）: cd frontend && npm run dev -> http://127.0.0.1:5173")
    print("  接口文档: http://127.0.0.1:%d/docs" % port)
    print("  （后端窗口保持开着别关）")
    print("=" * 52)


if __name__ == "__main__":
    main()
