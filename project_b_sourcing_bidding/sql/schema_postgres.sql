-- =============================================================================
-- 项目 B（化工采购寻源与智能标书生成 Agent）PostgreSQL 建表 DDL（支持可选 pgvector）
-- 说明：默认零依赖本地仍走 CSV + SQLite；配置 DATABASE_URL 后可切换至本库。
-- =============================================================================

-- 可选：如使用 pgvector/pgvector 镜像，可开启向量扩展用于知识库语义检索
-- CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS suppliers (
    id              BIGSERIAL PRIMARY KEY,
    company_name    VARCHAR(160) NOT NULL UNIQUE,
    credit_code     VARCHAR(32) DEFAULT '',
    legal_person    VARCHAR(64) DEFAULT '',
    establish_date  VARCHAR(32) DEFAULT '',
    reg_capital     NUMERIC(14, 2),
    company_type    VARCHAR(64) DEFAULT '',
    main_products   TEXT NOT NULL,
    province        VARCHAR(32) DEFAULT '',
    city            VARCHAR(32) DEFAULT '',
    qualification   VARCHAR(128) DEFAULT '',
    credit_rating   VARCHAR(16) DEFAULT 'A',
    contact         VARCHAR(64) DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_suppliers_prov_credit ON suppliers (province, credit_rating);

CREATE TABLE IF NOT EXISTS tenders (
    id              BIGSERIAL PRIMARY KEY,
    tender_no       VARCHAR(64) NOT NULL UNIQUE,
    project_name    VARCHAR(256) NOT NULL,
    material        VARCHAR(64) NOT NULL,
    spec            VARCHAR(64) DEFAULT '',
    purchaser       VARCHAR(160) DEFAULT '',
    agency          VARCHAR(160) DEFAULT '',
    method          VARCHAR(64) DEFAULT '',
    quantity        NUMERIC(14, 2),
    unit            VARCHAR(32) DEFAULT '吨',
    budget          NUMERIC(16, 2),
    publish_date    VARCHAR(32) DEFAULT '',
    bid_open_date   VARCHAR(32) DEFAULT '',
    winner          VARCHAR(160) DEFAULT '',
    win_amount      NUMERIC(16, 2),
    win_date        VARCHAR(32) DEFAULT '',
    province        VARCHAR(32) DEFAULT '',
    city            VARCHAR(32) DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_tenders_mat_date ON tenders (material, publish_date DESC);

CREATE TABLE IF NOT EXISTS rag_kb_docs (
    doc_id      VARCHAR(64) PRIMARY KEY,
    title       VARCHAR(256) NOT NULL,
    doc_type    VARCHAR(64) DEFAULT '',
    material    VARCHAR(64) DEFAULT '',
    content     TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
