---
name: validate-red-flags
description: Ejecuta pruebas estadísticas de sensibilidad y calibración sobre fixtures/ para verificar que ninguna regla de alerta (Ley 80/1150) dispare falsos positivos masivos ni pierda casos conocidos.
---

# Skill: `validate-red-flags`

Valida las reglas legales y estadísticas de `data_science/red_flags/` sobre la capa Gold construida desde `fixtures/`, verificando precisión, recall, tasa de falsos positivos (FPR), trazabilidad de `rule_sql_hash` y estabilidad bajo perturbación de umbrales.

## Cuándo usar esta skill
- Antes de agregar o ajustar cualquier regla de alerta (RF-001 a RF-005 o nuevas reglas Ley 80/1150).
- En la revisión de **Gate 2** del Arquitecto Jefe.

## Pasos de ejecución
1. Ejecutar el validador de sensibilidad y calibración:
   ```bash
   .venv/bin/python -m data_science.red_flags.validate_flags --db-path data/secop.duckdb --fixtures-dir fixtures
   ```
2. Verificar los criterios de aprobación obligatorios:
   - **FPR global <= 15%** sobre contratos normales (evita tormenta de falsos positivos).
   - **Recall >= 85%** y **Precision >= 80%** sobre los escenarios etiquetados en `fixtures/`.
   - **100%** de alertas con `id_contrato`, `rule_id`, `rule_sql_hash`, `dataset_version`, `cutoff_date` y `lineage_hash` no nulos.
   - **Análisis de sensibilidad**: reportar variación de alertas al perturbar umbrales (`-10%`, base, `+10%`) para detectar reglas inestables.
3. Si alguna regla falla los umbrales, documentar los hallazgos en un Artifact de Gate 2 antes de continuar.
