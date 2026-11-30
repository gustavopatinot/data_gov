# SECOP Intelligence — Workspace Rules (Reglas Inquebrantables)

Todo agente o colaborador que trabaje en este repositorio (`data_gov` / `secop-intelligence`) debe obedecer estrictamente estas reglas antes de escribir código, modificar esquemas o abrir un Pull Request.

## 1. Finanzas en Decimal Exacto (`DECIMAL(18,2)`)
- **PROHIBIDO** usar `float`, `DOUBLE`, `REAL` o aritmética de punto flotante para montos del SECOP (`valor_contrato`, `valor_adiciones`, `valor_total`, `valor_pagado`, `presupuesto_oficial`, `monto_sancion`).
- En SQL / DuckDB / dbt: exigir `DECIMAL(18,2)`.
- En PyArrow / Parquet: exigir `pa.decimal128(18, 2)`.
- En Python: exigir `decimal.Decimal` con cuantización explícita `Decimal("0.01")` y `ROUND_HALF_UP`.
- En JSON / OpenAPI / TypeScript: serializar montos como `string` decimal exacto con patrón `^-?\d+\.\d{2}$` (ej. `"125000000.00"`).

## 2. Identificadores como Texto (`STRING` / `VARCHAR`)
- Preservar **siempre** como texto (`VARCHAR` / `str`) todos los códigos e identificadores de dominio para jamás truncar ceros a la izquierda ni corromper dígitos de verificación:
  - `id_contrato`, `id_proceso`, `ocid`
  - `nit_entidad`, `nit_contratista`, `nit_miembro`, `nit_normalizado`
  - `codigo_divipola` (5 dígitos, ej. `"05001"`, `"08001"`)
  - `codigo_unspsc` (8 dígitos, ej. `"01010100"`, `"72101500"`)

## 3. Cero Datos Crudos en Git
- **PROHIBIDO** commitear archivos `.parquet`, `.csv`, `.duckdb` o cualquier archivo binario/datos mayor a **5 MB**.
- Los datos locales generados por pipelines viven exclusivamente en `data/` (ignorado por Git).
- Las pruebas automatizadas consumen únicamente muestras sintéticas o estratificadas pequeñas (< 1 MB) alojadas en `fixtures/`.

## 4. Código Modular, Cero Notebooks en Producción
- Los notebooks (`.ipynb`) solo se permiten en exploración local fuera de las ramas de producción.
- Toda lógica de Ingeniería de Datos, Ciencia de Datos (Entity Resolution, Red Flags, Hybrid Search, RAG, Evals) e Ingeniería de Software debe residir en módulos `.py` o `.ts` tipados, versionados y cubiertos por pruebas automatizadas (`pytest` / `tsc`).

## 5. Arquitectura Contract-First y Flujo Único Batch DE → DS → Gold
- Ningún carril (DE, DS, SWE) puede cambiar nombres de columnas, tipos o payloads sin actualizar primero `contracts/` y ejecutar `scripts/check_governance.py` + `pytest tests/test_contracts_and_governance.py`.
- El módulo de Entity Resolution y los cálculos de Red Flags corren como tareas **batch versionadas** que materializan tablas en la capa Gold; la API FastAPI **nunca** recalcula modelos pesados en vivo durante peticiones HTTP.

## 6. Trazabilidad Determinística de Cada Cifra
- Todo registro Gold, alerta Red Flag y respuesta RAG debe conservar y exponer el linaje verificable:
  - `dataset_version` (versión del corte de Datos Abiertos)
  - `cutoff_date` (fecha de corte ISO-8601)
  - `source_dataset` (ej. `secop_ii`, `secop_i`, `tvec`, `paco`)
  - `id_contrato`
  - `rule_id` y `rule_sql_hash` (SHA-256 de la regla aplicada, cuando aplique)
  - `lineage_hash` (SHA-256 determinístico de los campos clave)

## 7. Puntos de Pausa Obligatorios para el Arquitecto Jefe (3 Gates)
Antes de fusionar a `main`, se requiere revisión explícita mediante Artifacts en:
1. **Gate 1**: Cambios en `contracts/` o esquemas de `dbt_project/`.
2. **Gate 2**: Cambios en reglas legales de `data_science/red_flags/` o umbrales de calibración/RAG.
3. **Gate 3**: Cambios en permisos, autenticación, `infra/` o configuración de despliegue.
