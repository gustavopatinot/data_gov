{{ config(materialized='view') }}

WITH ranked AS (
    SELECT
        CAST(codigo_divipola AS VARCHAR) AS codigo_divipola,
        CAST(codigo_departamento AS VARCHAR) AS codigo_departamento,
        CAST(departamento AS VARCHAR) AS departamento,
        CAST(municipio AS VARCHAR) AS municipio,
        CAST(region AS VARCHAR) AS region,
        ROW_NUMBER() OVER (
            PARTITION BY CAST(codigo_divipola AS VARCHAR)
            ORDER BY CAST(municipio AS VARCHAR) ASC
        ) AS _rn
    FROM {{ source('secop_bronze', 'divipola_bronze') }}
)

SELECT
    codigo_divipola,
    codigo_departamento,
    departamento,
    municipio,
    region
FROM ranked
WHERE _rn = 1
