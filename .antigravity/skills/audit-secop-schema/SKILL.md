---
name: audit-secop-schema
description: Inspecciona cambios de columnas (schema drift), tipos monetarios no decimales, truncamiento de ceros a la izquierda en NIT/DIVIPOLA/UNSPSC, campos duplicados y valores nulos antes de modificar dbt_project/.
---

# Skill: `audit-secop-schema`

Ejecuta una auditoría determinística de esquema sobre los datos de entrada (fixtures o Bronze Parquet), los contratos congelados en `contracts/` y las tablas generadas en DuckDB/dbt antes de modificar modelos en `data_engineering/dbt_project/`.

## Cuándo usar esta skill
- Antes de modificar cualquier modelo SQL en `data_engineering/dbt_project/models/`.
- Después de agregar un nuevo conector o actualizar un corte de Datos Abiertos (SECOP I/II, TVEC, DIVIPOLA, UNSPSC, PACO).
- En la revisión de **Gate 1** del Arquitecto Jefe.

## Pasos de ejecución
1. Validar contratos y gobernanza base:
   ```bash
   .venv/bin/python scripts/check_governance.py
   ```
2. Ejecutar el auditor de deriva de esquema y calidad de tipos:
   ```bash
   .venv/bin/python -m data_engineering.orchestration.audit_schema --fixtures-dir fixtures --contracts-dir contracts --db-path data/secop.duckdb
   ```
3. Verificar específicamente en la salida JSON/tabla:
   - **Schema drift**: cero columnas faltantes requeridas y registro explícito de columnas nuevas no contratadas.
   - **Decimal exacto**: `0` columnas monetarias en `DOUBLE`/`FLOAT`; todas en `DECIMAL(18,2)`.
   - **Identificadores texto**: `codigo_divipola` (longitud 5, preservando ceros a la izquierda), `codigo_unspsc` (longitud 8), `nit_*` y `id_contrato` en `VARCHAR`.
   - **Duplicados y nulos**: `0` duplicados en `id_contrato` tras deduplicación Silver; tasa de nulos reportada por columna crítica.
4. Si existe deriva o violación de contrato, **detener** cambios en `dbt_project/` y abrir un Artifact de revisión Gate 1.
