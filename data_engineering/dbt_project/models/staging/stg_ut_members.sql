{{ config(materialized='table') }}

WITH ranked AS (
    SELECT
        CAST(id_contrato AS VARCHAR) AS id_contrato,
        CAST(nit_contratista AS VARCHAR) AS nit_contratista,
        {{ normalize_nit('nit_contratista') }} AS nit_contratista_norm,
        CAST(nombre_contratista AS VARCHAR) AS nombre_contratista,
        CAST(nit_miembro AS VARCHAR) AS nit_miembro,
        {{ normalize_nit('nit_miembro') }} AS nit_miembro_norm,
        CAST(nombre_miembro AS VARCHAR) AS nombre_miembro,
        CAST(porcentaje_participacion AS DECIMAL(6, 2)) AS porcentaje_participacion,
        CAST(dataset_version AS VARCHAR) AS dataset_version,
        CAST(cutoff_date AS DATE) AS cutoff_date,
        ROW_NUMBER() OVER (
            PARTITION BY
                CAST(id_contrato AS VARCHAR),
                {{ normalize_nit('nit_contratista') }},
                {{ normalize_nit('nit_miembro') }}
            ORDER BY CAST(cutoff_date AS DATE) DESC
        ) AS _rn
    FROM {{ source('secop_bronze', 'ut_members_bronze') }}
)

SELECT
    id_contrato,
    nit_contratista,
    nit_contratista_norm,
    nombre_contratista,
    nit_miembro,
    nit_miembro_norm,
    nombre_miembro,
    porcentaje_participacion,
    dataset_version,
    cutoff_date
FROM ranked
WHERE _rn = 1
