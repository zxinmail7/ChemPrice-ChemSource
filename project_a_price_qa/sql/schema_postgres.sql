-- =============================================================================
-- 项目 A（化工原料智能问价与行情分析 Agent）PostgreSQL 建表 DDL（支持可选 pgvector）
-- 说明：默认零依赖本地仍走 CSV + SQLite；配置 DATABASE_URL 后可切换至本库。
-- =============================================================================

-- 可选：如使用 pgvector/pgvector 镜像，可开启向量扩展用于语义检索升级
-- CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS prices (
    id          BIGSERIAL PRIMARY KEY,
    price_date  DATE NOT NULL,
    material    VARCHAR(64) NOT NULL,
    spec        VARCHAR(64) NOT NULL DEFAULT '',
    region      VARCHAR(64) NOT NULL DEFAULT '',
    unit        VARCHAR(32) NOT NULL DEFAULT '元/吨',
    price       NUMERIC(12, 2) NOT NULL CHECK (price > 0),
    change_pct  NUMERIC(8, 2),
    source      VARCHAR(128) DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (price_date, material, spec, region)
);

CREATE INDEX IF NOT EXISTS idx_prices_mat_date ON prices (material, price_date DESC);

CREATE TABLE IF NOT EXISTS policies (
    id              BIGSERIAL PRIMARY KEY,
    title           VARCHAR(256) NOT NULL UNIQUE,
    summary         TEXT NOT NULL,
    category        VARCHAR(64) DEFAULT '',
    publisher       VARCHAR(128) DEFAULT '',
    effective_date  VARCHAR(32) DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS qa (
    id          BIGSERIAL PRIMARY KEY,
    question    TEXT NOT NULL UNIQUE,
    answer      TEXT NOT NULL,
    category    VARCHAR(64) DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS agent_sessions (
    session_id  VARCHAR(128) PRIMARY KEY,
    messages    JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
