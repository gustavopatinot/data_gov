-- Singular dbt test: fails (returns rows) if any monetary column in gold_contracts
-- is not DECIMAL(18,2) or if valor_total != valor_contrato + valor_adiciones.

WITH expected_monetary_columns AS (
    SELECT 'valor_contrato' AS column_name
    UNION ALL SELECT 'valor_adiciones'
    UNION ALL SELECT 'valor_total'
    UNION ALL SELECT 'valor_pagado'
    UNION ALL SELECT 'presupuesto_oficial'
),
actual_columns AS (
    SELECT
        column_name,
        UPPER(data_type) AS data_type,
        numeric_precision,
        numeric_scale
    FROM information_schema.columns
    WHERE table_name = '{{ ref("gold_contracts").identifier }}'
      AND table_schema = '{{ ref("gold_contracts").schema }}'
),
type_violations AS (
    SELECT
        'TYPE_MISMATCH:' || e.column_name AS violation_id,
        COALESCE(a.data_type, 'MISSING') AS observed_detail
    FROM expected_monetary_columns AS e
    LEFT JOIN actual_columns AS a
        ON e.column_name = a.column_name
    WHERE a.column_name IS NULL
       OR REPLACE(a.data_type, ' ', '') NOT IN ('DECIMAL', 'DECIMAL(18,2)')
       OR a.numeric_precision != 18
       OR a.numeric_scale != 2
),
arithmetic_violations AS (
    SELECT
        'ARITHMETIC_MISMATCH:' || id_contrato AS violation_id,
        CAST(valor_total AS VARCHAR) || ' != ' || CAST(valor_contrato + valor_adiciones AS VARCHAR) AS observed_detail
    FROM {{ ref('gold_contracts') }}
    WHERE valor_total != CAST(valor_contrato + valor_adiciones AS DECIMAL(18, 2))
)

SELECT violation_id, observed_detail FROM type_violations
UNION ALL
SELECT violation_id, observed_detail FROM arithmetic_violations
