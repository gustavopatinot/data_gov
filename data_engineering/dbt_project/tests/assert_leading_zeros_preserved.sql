-- Singular dbt test: fails (returns rows) if codigo_divipola (5 chars) or
-- codigo_unspsc (8 chars) are not VARCHAR, lose length, or lack leading-zero rows.

WITH id_type_violations AS (
    SELECT
        'ID_TYPE_MISMATCH:' || column_name AS violation_id,
        UPPER(data_type) AS observed_detail
    FROM information_schema.columns
    WHERE table_name = '{{ ref("gold_contracts").identifier }}'
      AND table_schema = '{{ ref("gold_contracts").schema }}'
      AND column_name IN ('codigo_divipola', 'codigo_unspsc', 'id_contrato', 'nit_entidad_norm', 'nit_contratista_norm')
      AND UPPER(data_type) NOT IN ('VARCHAR', 'TEXT', 'STRING')
),
length_violations AS (
    SELECT
        'LENGTH_VIOLATION:' || id_contrato AS violation_id,
        'divipola=' || codigo_divipola || ',unspsc=' || codigo_unspsc AS observed_detail
    FROM {{ ref('gold_contracts') }}
    WHERE LENGTH(codigo_divipola) != 5
       OR LENGTH(codigo_unspsc) != 8
),
leading_zero_presence AS (
    SELECT
        SUM(CASE WHEN codigo_divipola LIKE '0%' THEN 1 ELSE 0 END) AS divipola_lz_count,
        SUM(CASE WHEN codigo_unspsc LIKE '0%' THEN 1 ELSE 0 END) AS unspsc_lz_count
    FROM {{ ref('gold_contracts') }}
),
missing_leading_zeros AS (
    SELECT
        'MISSING_DIVIPOLA_LEADING_ZERO' AS violation_id,
        'count=' || CAST(divipola_lz_count AS VARCHAR) AS observed_detail
    FROM leading_zero_presence
    WHERE divipola_lz_count = 0

    UNION ALL

    SELECT
        'MISSING_UNSPSC_LEADING_ZERO' AS violation_id,
        'count=' || CAST(unspsc_lz_count AS VARCHAR) AS observed_detail
    FROM leading_zero_presence
    WHERE unspsc_lz_count = 0
)

SELECT violation_id, observed_detail FROM id_type_violations
UNION ALL
SELECT violation_id, observed_detail FROM length_violations
UNION ALL
SELECT violation_id, observed_detail FROM missing_leading_zeros
