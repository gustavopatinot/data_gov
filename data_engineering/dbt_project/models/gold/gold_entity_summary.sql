{{ config(materialized='table') }}

SELECT
    CAST(nit_entidad_norm AS VARCHAR) AS nit_entidad_norm,
    CAST(MIN(nombre_entidad) AS VARCHAR) AS nombre_entidad,
    CAST(MIN(codigo_divipola) AS VARCHAR) AS codigo_divipola,
    CAST(MIN(departamento) AS VARCHAR) AS departamento,
    CAST(MIN(municipio) AS VARCHAR) AS municipio,
    CAST(COUNT(*) AS BIGINT) AS total_contratos,
    CAST(SUM(valor_total) AS DECIMAL(18, 2)) AS valor_total_contratado,
    CAST(SUM(valor_adiciones) AS DECIMAL(18, 2)) AS valor_total_adiciones,
    CAST(
        SUM(CASE WHEN modalidad_contratacion = 'Contratación Directa' THEN 1 ELSE 0 END)
        AS BIGINT
    ) AS contratos_directos,
    CAST(
        CASE
            WHEN COUNT(*) > 0
            THEN ROUND(
                (
                    CAST(
                        SUM(CASE WHEN modalidad_contratacion = 'Contratación Directa' THEN 1 ELSE 0 END)
                        AS DECIMAL(38, 4)
                    ) * CAST(100.00 AS DECIMAL(38, 4))
                ) / CAST(COUNT(*) AS DECIMAL(38, 4)),
                2
            )
            ELSE CAST(0.00 AS DECIMAL(10, 2))
        END
        AS DECIMAL(10, 2)
    ) AS pct_contratacion_directa,
    CAST(MAX(dataset_version) AS VARCHAR) AS dataset_version,
    CAST(MAX(cutoff_date) AS DATE) AS cutoff_date
FROM {{ ref('gold_contracts') }}
GROUP BY nit_entidad_norm
