{{ config(materialized='view') }}

WITH ranked AS (
    SELECT
        CAST(id_sancion AS VARCHAR) AS id_sancion,
        CAST(nit_sancionado AS VARCHAR) AS nit_sancionado_raw,
        {{ normalize_nit('nit_sancionado') }} AS nit_sancionado_norm,
        CAST(nombre_sancionado AS VARCHAR) AS nombre_sancionado,
        CAST(fuente_sancion AS VARCHAR) AS fuente_sancion,
        CAST(tipo_sancion AS VARCHAR) AS tipo_sancion,
        CAST(fecha_inicio_sancion AS DATE) AS fecha_inicio_sancion,
        CAST(fecha_fin_sancion AS DATE) AS fecha_fin_sancion,
        CAST(monto_sancion AS DECIMAL(18, 2)) AS monto_sancion,
        CAST(vigente AS BOOLEAN) AS vigente,
        ROW_NUMBER() OVER (
            PARTITION BY CAST(id_sancion AS VARCHAR)
            ORDER BY CAST(fecha_inicio_sancion AS DATE) DESC
        ) AS _rn
    FROM {{ source('secop_bronze', 'paco_sanciones_bronze') }}
)

SELECT
    id_sancion,
    nit_sancionado_raw,
    nit_sancionado_norm,
    nombre_sancionado,
    fuente_sancion,
    tipo_sancion,
    fecha_inicio_sancion,
    fecha_fin_sancion,
    monto_sancion,
    vigente
FROM ranked
WHERE _rn = 1
