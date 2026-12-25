-- =============================================================================
-- 项目 A 业务分析 SQL 实战集（兼容 PostgreSQL 16 与 SQLite 3.25+ 窗口函数）
-- =============================================================================

-- [Q1] 窗口函数：计算各原料 7 天 / 30 天滚动均价、前一日价格与日环比涨跌幅
WITH windowed AS (
    SELECT
        material,
        price_date,
        price,
        ROUND(AVG(price) OVER (
            PARTITION BY material ORDER BY price_date
            ROWS BETWEEN 6 PRECEDING AND CURRENT ROW
        ), 2) AS ma7,
        ROUND(AVG(price) OVER (
            PARTITION BY material ORDER BY price_date
            ROWS BETWEEN 29 PRECEDING AND CURRENT ROW
        ), 2) AS ma30,
        LAG(price, 1) OVER (PARTITION BY material ORDER BY price_date) AS prev_price
    FROM prices
)
SELECT
    material,
    price_date,
    price,
    ma7,
    ma30,
    ROUND((price - prev_price) * 100.0 / NULLIF(prev_price, 0), 2) AS dod_pct
FROM windowed
WHERE material = '甲醇'
ORDER BY price_date DESC
LIMIT 5;

-- [Q2] 聚合 + 排名：统计各化工原料近 60 天最高价、最低价、振幅并按波动率降序 Top 10
SELECT
    material,
    COUNT(*) AS trading_days,
    ROUND(MIN(price), 2) AS min_price,
    ROUND(MAX(price), 2) AS max_price,
    ROUND(AVG(price), 2) AS avg_price,
    ROUND((MAX(price) - MIN(price)) * 100.0 / NULLIF(MIN(price), 0), 2) AS amplitude_pct
FROM prices
GROUP BY material
ORDER BY amplitude_pct DESC
LIMIT 10;

-- [Q3] 窗口函数：计算各原料最新报价相对区间均价的偏离度（辅助低位锁价判断）
WITH latest AS (
    SELECT
        material,
        price_date,
        price,
        ROUND(AVG(price) OVER (PARTITION BY material), 2) AS period_avg,
        ROW_NUMBER() OVER (PARTITION BY material ORDER BY price_date DESC) AS rn
    FROM prices
)
SELECT
    material,
    price_date AS latest_date,
    price AS latest_price,
    period_avg,
    ROUND((price - period_avg) * 100.0 / NULLIF(period_avg, 0), 2) AS dev_from_avg_pct
FROM latest
WHERE rn = 1
ORDER BY dev_from_avg_pct ASC
LIMIT 8;

-- [Q4] 知识库覆盖统计：合并统计 QA 与法规表按业务分类的条数分布
SELECT 'qa' AS doc_type, category, COUNT(*) AS doc_count
FROM qa
GROUP BY category
UNION ALL
SELECT 'policy' AS doc_type, category, COUNT(*) AS doc_count
FROM policies
GROUP BY category
ORDER BY doc_type, doc_count DESC;
