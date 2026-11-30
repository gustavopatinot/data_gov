{{ config(materialized='table') }}

WITH active_paco AS (
    SELECT DISTINCT
        nit_sancionado_norm
    FROM {{ ref('stg_paco_sanciones') }}
    WHERE vigente = TRUE
)

SELECT
    c.id_contrato,
    CAST('ocds-colombia-' || c.source_dataset || '-' || c.id_contrato AS VARCHAR) AS ocid,
    c.id_proceso,
    c.source_dataset,
    c.dataset_version,
    c.cutoff_date,
    c.nit_entidad_raw,
    c.nit_entidad_norm,
    c.nombre_entidad,
    c.codigo_divipola,
    CAST(COALESCE(d.departamento, 'NO REGISTRADO') AS VARCHAR) AS departamento,
    CAST(COALESCE(d.municipio, 'NO REGISTRADO') AS VARCHAR) AS municipio,
    CAST(COALESCE(d.region, 'NO REGISTRADO') AS VARCHAR) AS region,
    c.nit_contratista_raw,
    c.nit_contratista_norm,
    c.nombre_contratista,
    c.es_consorcio_ut,
    c.codigo_unspsc,
    CAST(COALESCE(u.codigo_familia, SUBSTRING(c.codigo_unspsc, 1, 4)) AS VARCHAR) AS codigo_familia_unspsc,
    CAST(COALESCE(u.descripcion_unspsc, 'SIN CLASIFICACION') AS VARCHAR) AS descripcion_unspsc,
    CAST(COALESCE(u.sector, 'Otros') AS VARCHAR) AS sector,
    c.modalidad_contratacion,
    c.tipo_contrato,
    c.estado_contrato,
    c.objeto_contrato,
    c.fecha_publicacion,
    c.fecha_firma,
    c.fecha_inicio,
    c.fecha_fin,
    c.fecha_constitucion_contratista,
    CAST(GREATEST(0, CAST(c.fecha_firma - c.fecha_publicacion AS INTEGER)) AS INTEGER) AS dias_publicacion,
    c.numero_oferentes,
    CAST(c.valor_contrato AS DECIMAL(18, 2)) AS valor_contrato,
    CAST(c.valor_adiciones AS DECIMAL(18, 2)) AS valor_adiciones,
    CAST(c.valor_contrato + c.valor_adiciones AS DECIMAL(18, 2)) AS valor_total,
    CAST(c.valor_pagado AS DECIMAL(18, 2)) AS valor_pagado,
    CAST(c.presupuesto_oficial AS DECIMAL(18, 2)) AS presupuesto_oficial,
    CAST(
        CASE
            WHEN c.valor_contrato > CAST(0.00 AS DECIMAL(18, 2))
            THEN ROUND(
                (CAST(c.valor_adiciones AS DECIMAL(38, 4)) * CAST(100.00 AS DECIMAL(38, 4)))
                / CAST(c.valor_contrato AS DECIMAL(38, 4)),
                2
            )
            ELSE CAST(0.00 AS DECIMAL(10, 2))
        END
        AS DECIMAL(10, 2)
    ) AS ratio_adiciones_pct,
    CAST(CASE WHEN p.nit_sancionado_norm IS NOT NULL THEN TRUE ELSE FALSE END AS BOOLEAN) AS tiene_sancion_paco,
    CAST(
        SHA256(
            CONCAT_WS(
                '|',
                c.id_contrato,
                c.source_dataset,
                c.dataset_version,
                CAST(c.cutoff_date AS VARCHAR),
                c.nit_entidad_norm,
                c.nit_contratista_norm,
                CAST(c.valor_contrato AS VARCHAR),
                CAST(c.valor_adiciones AS VARCHAR),
                CAST(c.valor_pagado AS VARCHAR),
                CAST(c.presupuesto_oficial AS VARCHAR)
            )
        )
        AS VARCHAR
    ) AS lineage_hash,
    c.ingested_at_utc,
    CAST('silver_ocds_contracts' AS VARCHAR) AS dbt_model
FROM {{ ref('stg_secop_contracts') }} AS c
LEFT JOIN {{ ref('stg_divipola') }} AS d
    ON c.codigo_divipola = d.codigo_divipola
LEFT JOIN {{ ref('stg_unspsc') }} AS u
    ON c.codigo_unspsc = u.codigo_unspsc
LEFT JOIN active_paco AS p
    ON c.nit_contratista_norm = p.nit_sancionado_norm
