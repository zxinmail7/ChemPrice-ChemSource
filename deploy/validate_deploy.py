# -*- coding: utf-8 -*-
"""离线校验 Docker / Compose / Nginx / 生产环境模板完整性（仅依赖标准库）。"""
import os
import re
import sys

DEPLOY_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(DEPLOY_DIR)
PROJECT_A = os.path.join(ROOT_DIR, "project_a_price_qa")
PROJECT_B = os.path.join(ROOT_DIR, "project_b_sourcing_bidding")


def _read(path):
    assert os.path.isfile(path), f"缺少文件：{path}"
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert text.strip(), f"文件为空：{path}"
    return text


def run_checks():
    checks = []

    def check(name, fn):
        fn()
        checks.append(name)
        print(f"  [PASS] {name}")

    a_df = _read(os.path.join(PROJECT_A, "Dockerfile"))
    a_di = _read(os.path.join(PROJECT_A, ".dockerignore"))
    b_df = _read(os.path.join(PROJECT_B, "Dockerfile"))
    b_di = _read(os.path.join(PROJECT_B, ".dockerignore"))
    compose = _read(os.path.join(DEPLOY_DIR, "docker-compose.yml"))
    nginx = _read(os.path.join(DEPLOY_DIR, "nginx.conf"))
    env_prod = _read(os.path.join(DEPLOY_DIR, ".env.prod.example"))
    _read(os.path.join(DEPLOY_DIR, "上线部署手册.md"))

    check(
        "1.双端 Dockerfile 多阶段构建与启动命令",
        lambda: all([
            "AS frontend-builder" in a_df,
            "npm run build" in a_df,
            ('"uvicorn", "main:app"' in a_df or "uvicorn main:app" in a_df),
            "8010" in a_df,
            "AS frontend-builder" in b_df,
            "npm run build" in b_df,
            ('"uvicorn", "main:app"' in b_df or "uvicorn main:app" in b_df),
            "8020" in b_df,
        ]) or (_ for _ in ()).throw(AssertionError("Dockerfile 缺少关键指令")),
    )

    check(
        "2.双端 .dockerignore 排除本地环境与敏感文件",
        lambda: all([
            ".venv/" in a_di,
            "node_modules/" in a_di,
            ".env" in a_di,
            ".venv/" in b_di,
            "node_modules/" in b_di,
            ".env" in b_di,
            "models/" in b_di,
        ]) or (_ for _ in ()).throw(AssertionError(".dockerignore 漏配排除项")),
    )

    check(
        "3.docker-compose 三容器编排、内网互联与健康检查",
        lambda: all([
            "project-a:" in compose,
            "project-b:" in compose,
            "nginx:" in compose,
            'PROJECT_A_URL: "http://project-a:8010"' in compose,
            "PROJECT_A_API_TOKEN" in compose,
            "service_healthy" in compose,
            "restart: unless-stopped" in compose,
        ]) or (_ for _ in ()).throw(AssertionError("docker-compose.yml 缺少关键编排配置")),
    )

    check(
        "4.docker-compose 日志轮转防磁盘打满",
        lambda: all([
            'max-size: "20m"' in compose,
            'max-file: "5"' in compose,
        ]) or (_ for _ in ()).throw(AssertionError("docker-compose.yml 缺少日志轮转配置")),
    )

    def check_nginx():
        assert "proxy_buffering off;" in nginx, "nginx.conf 缺少 proxy_buffering off"
        timeouts = [int(x) for x in re.findall(r"proxy_read_timeout\s+(\d+)s;", nginx)]
        assert timeouts and min(timeouts) >= 60, f"proxy_read_timeout 过小或缺失：{timeouts}"
        assert "ssl_protocols" in nginx and "TLSv1.3" in nginx, "nginx.conf 缺少 HTTPS TLS 模板"

    check("5.nginx.conf 流式防缓冲、超时与 HTTPS 模板", check_nginx)

    def check_no_real_secret():
        assert not re.search(r"sk-[A-Za-z0-9]{20,}", env_prod), ".env.prod.example 疑含真实密钥！"
        assert "API_TOKEN=" in env_prod and "MASK_SUPPLIER_CONTACT=true" in env_prod

    check("6..env.prod.example 无真实密钥泄露且字段齐全", check_no_real_secret)

    check(
        "7.docker-compose 会话持久化挂载、日志轮转与可选 PostgreSQL profile",
        lambda: all([
            "/app/data/runtime" in compose,
            "TRACE_MAX_MB" in compose,
            "TRACE_RETENTION_DAYS" in compose,
            "pgvector/pgvector:pg16" in compose,
            'profiles: ["postgres"]' in compose,
        ]) or (_ for _ in ()).throw(AssertionError("docker-compose.yml 缺少持久化/轮转/Postgres 配置")),
    )

    print(f"\n汇总：{len(checks)}/{len(checks)} 项部署配置校验全部通过！")
    return 0


if __name__ == "__main__":
    sys.exit(run_checks())
