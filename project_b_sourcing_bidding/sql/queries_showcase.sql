-- =============================================================================
-- 项目 B 业务分析 SQL 实战集（兼容 PostgreSQL 16 与 SQLite 3.25+ 窗口函数）
-- =============================================================================

-- [Q1] 窗口函数 + 多维打分：按信用等级、危化资质与注册资本对供应商综合打分，并按省份分区排名
WITH scored AS (
    SELECT
        province,
        company_name,
        credit_rating,
        qualification,
        reg_capital,
        (
            CASE credit_rating
                WHEN 'AAA' THEN 100 WHEN 'AA' THEN 85 WHEN 'A' THEN 70 ELSE 55
            END * 0.5
            + CASE WHEN qualification LIKE '%危险化学品%' THEN 100 ELSE 75 END * 0.3
            + CASE WHEN COALESCE(reg_capital, 0) >= 10000 THEN 100 ELSE 80 END * 0.2
        ) AS composite_score
    FROM suppliers
    WHERE main_products LIKE '%甲醇%'
)
SELECT
    province,
    company_name,
    credit_rating,
    qualification,
    ROUND(composite_score, 2) AS score,
    DENSE_RANK() OVER (PARTITION BY province ORDER BY composite_score DESC) AS prov_rank
FROM scored
ORDER BY score DESC, province ASC
LIMIT 10;

-- [Q2] 聚合分析：各化工原料历史招标笔数、平均成交单价、最低/最高成交单价与平均节资率
SELECT
    material,
    COUNT(*) AS tender_cnt,
    ROUND(AVG(win_amount * 1.0 / NULLIF(quantity, 0)), 2) AS avg_unit_price,
    ROUND(MIN(win_amount * 1.0 / NULLIF(quantity, 0)), 2) AS min_unit_price,
    ROUND(MAX(win_amount * 1.0 / NULLIF(quantity, 0)), 2) AS max_unit_price,
    ROUND(AVG((budget - win_amount) * 100.0 / NULLIF(budget, 0)), 2) AS avg_saving_pct
FROM tenders
WHERE quantity > 0 AND win_amount > 0 AND budget > 0
GROUP BY material
ORDER BY tender_cnt DESC
LIMIT 10;

-- [Q3] 窗口函数：按原料统计历史标案中标单价的 3 笔移动均价与环比变动
WITH unit_tenders AS (
    SELECT
        material,
        tender_no,
        publish_date,
        ROUND(win_amount * 1.0 / NULLIF(quantity, 0), 2) AS unit_price
    FROM tenders
    WHERE material = '甲醇' AND quantity > 0 AND win_amount > 0
)
SELECT
    material,
    tender_no,
    publish_date,
    unit_price,
    ROUND(AVG(unit_price) OVER (
        PARTITION BY material ORDER BY publish_date
        ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
    ), 2) AS rolling_3_avg
FROM unit_tenders
ORDER BY publish_date DESC
LIMIT 6;

-- [Q4] JOIN 关联分析：按省份关联统计各省供应商数量与历史中标项目数、中标总额
SELECT
    s.province,
    COUNT(DISTINCT s.company_name) AS supplier_cnt,
    COUNT(DISTINCT t.tender_no) AS tender_cnt,
    ROUND(COALESCE(SUM(t.win_amount), 0), 2) AS total_win_amount
FROM suppliers s
LEFT JOIN tenders t ON s.province = t.province
GROUP BY s.province
ORDER BY supplier_cnt DESC
LIMIT 8;
