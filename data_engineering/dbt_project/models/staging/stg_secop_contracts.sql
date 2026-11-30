{{ config(materialized='view') }}

WITH raw_contracts AS (
    SELECT
        CAST(id_contrato AS VARCHAR) AS id_contrato,
        CAST(id_proceso AS VARCHAR) AS id_proceso,
        CAST(source_dataset AS VARCHAR) AS source_dataset,
        CAST(dataset_version AS VARCHAR) AS dataset_version,
        CAST(cutoff_date AS DATE) AS cutoff_date,
        CAST(nit_entidad AS VARCHAR) AS nit_entidad_raw,
        {{ normalize_nit('nit_entidad') }} AS nit_entidad_norm,
        CAST(nombre_entidad AS VARCHAR) AS nombre_entidad,
        CAST(codigo_divipola AS VARCHAR) AS codigo_divipola,
        CAST(nit_contratista AS VARCHAR) AS nit_contratista_raw,
        {{ normalize_nit('nit_contratista') }} AS nit_contratista_norm,
        CAST(nombre_contratista AS VARCHAR) AS nombre_contratista,
        CAST(es_consorcio_ut AS BOOLEAN) AS es_consorcio_ut,
        CAST(codigo_unspsc AS VARCHAR) AS codigo_unspsc,
        CAST(modalidad_contratacion AS VARCHAR) AS modalidad_contratacion,
        CAST(tipo_contrato AS VARCHAR) AS tipo_contrato,
        CAST(estado_contrato AS VARCHAR) AS estado_contrato,
        CAST(objeto_contrato AS VARCHAR) AS objeto_contrato,
        CAST(fecha_publicacion AS DATE) AS fecha_publicacion,
        CAST(fecha_firma AS DATE) AS fecha_firma,
        CAST(fecha_inicio AS DATE) AS fecha_inicio,
        CAST(fecha_fin AS DATE) AS fecha_fin,
        CAST(fecha_constitucion_contratista AS DATE) AS fecha_constitucion_contratista,
        CAST(numero_oferentes AS INTEGER) AS numero_oferentes,
        CAST(valor_contrato AS DECIMAL(18, 2)) AS valor_contrato,
        CAST(valor_adiciones AS DECIMAL(18, 2)) AS valor_adiciones,
        CAST(valor_pagado AS DECIMAL(18, 2)) AS valor_pagado,
        CAST(presupuesto_oficial AS DECIMAL(18, 2)) AS presupuesto_oficial,
        CAST(ingested_at_utc AS VARCHAR) AS ingested_at_utc,
        CAST(lineage_hash AS VARCHAR) AS bronze_lineage_hash,
        ROW_NUMBER() OVER (
            PARTITION BY CAST(id_contrato AS VARCHAR)
            ORDER BY
                CAST(cutoff_date AS DATE) DESC,
                CAST(ingested_at_utc AS VARCHAR) DESC,
                CAST(dataset_version AS VARCHAR) DESC
        ) AS _rn
    FROM {{ source('secop_bronze', 'secop_contracts_bronze') }}
)

SELECT
    id_contrato,
    id_proceso,
    source_dataset,
    dataset_version,
    cutoff_date,
    nit_entidad_raw,
    nit_entidad_norm,
    nombre_entidad,
    codigo_divipola,
    nit_contratista_raw,
    nit_contratista_norm,
    nombre_contratista,
    es_consorcio_ut,
    codigo_unspsc,
    modalidad_contratacion,
    tipo_contrato,
    estado_contrato,
    objeto_contrato,
    fecha_publicacion,
    fecha_firma,
    fecha_inicio,
    fecha_fin,
    fecha_constitucion_contratista,
    numero_oferentes,
    valor_contrato,
    valor_adiciones,
    valor_pagado,
    presupuesto_oficial,
    ingested_at_utc,
    bronze_lineage_hash
FROM raw_contracts
WHERE _rn = 1
