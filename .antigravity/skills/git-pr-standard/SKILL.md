---
name: git-pr-standard
description: Prepara una rama feature limpia, ejecuta validadores de gobernanza, linters, dbt test y pytest, y redacta la descripción técnica del Pull Request con checklist de los 3 Gates.
---

# Skill: `git-pr-standard`

Estandariza la preparación de ramas y Pull Requests en `data_gov`, asegurando que ningún cambio llegue a `main` sin evidencia verificable.

## Pasos de ejecución
1. Verificar rama de trabajo (nunca trabajar cambios experimentales directo sobre `main` una vez inicializado):
   ```bash
   git status -sb
   ```
2. Ejecutar verificación integral:
   ```bash
   .venv/bin/python scripts/check_governance.py
   .venv/bin/ruff check .
   .venv/bin/pytest -q
   ```
3. Si se modificaron modelos SQL o contratos:
   - Ejecutar `dbt build` y `dbt test` en `data_engineering/dbt_project`.
   - Ejecutar `audit-secop-schema`.
4. Si se modificaron reglas de riesgo o RAG:
   - Ejecutar `validate-red-flags` y `verify-rag-grounding`.
5. Si se modificó frontend:
   - Ejecutar `npm run typecheck && npm run build` en `software/frontend`.
6. Redactar descripción del PR incluyendo:
   - Resumen arquitectónico y contrato(s) impactados.
   - Evidencia cuantitativa de pruebas y métricas (DE / DS / SWE).
   - Marcación explícita de Gates que requieren aprobación del Arquitecto Jefe (Gate 1 / Gate 2 / Gate 3).
