{{ config(materialized='view') }}

WITH ranked AS (
    SELECT
        CAST(codigo_unspsc AS VARCHAR) AS codigo_unspsc,
        CAST(codigo_segmento AS VARCHAR) AS codigo_segmento,
        CAST(codigo_familia AS VARCHAR) AS codigo_familia,
        CAST(descripcion_unspsc AS VARCHAR) AS descripcion_unspsc,
        CAST(sector AS VARCHAR) AS sector,
        ROW_NUMBER() OVER (
            PARTITION BY CAST(codigo_unspsc AS VARCHAR)
            ORDER BY CAST(descripcion_unspsc AS VARCHAR) ASC
        ) AS _rn
    FROM {{ source('secop_bronze', 'unspsc_bronze') }}
)

SELECT
    codigo_unspsc,
    codigo_segmento,
    codigo_familia,
    descripcion_unspsc,
    sector
FROM ranked
WHERE _rn = 1
