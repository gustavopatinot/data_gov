---
name: verify-rag-grounding
description: Lanza una batería de preguntas forenses contra el motor de búsqueda híbrida y RAG, verificando que cada respuesta cite un id_contrato existente y un monto decimal exacto sin alucinaciones.
---

# Skill: `verify-rag-grounding`

Audita el motor `data_science/hybrid_search/` contra la batería forense `fixtures/rag_eval_questions.json` y la base DuckDB Gold real.

## Cuándo usar esta skill
- Después de modificar indexación vectorial, filtros SQL, ranking híbrido o generación de respuestas RAG.
- Antes de publicar el endpoint `/api/v1/rag/query`.
- En la revisión de **Gate 2** del Arquitecto Jefe.

## Pasos de ejecución
1. Ejecutar el evaluador de grounding forense:
   ```bash
   .venv/bin/python -m data_science.evals.verify_rag --db-path data/secop.duckdb --questions fixtures/rag_eval_questions.json
   ```
2. Verificar los criterios de aprobación obligatorios:
   - **Tasa de citas `id_contrato` verificadas = 100%** (cada `id_contrato` citado existe en `gold_contracts`).
   - **Tasa de montos exactos = 100%** (cada monto citado coincide exactamente a centavo `DECIMAL(18,2)` con DuckDB).
   - **Tasa de rechazo seguro en preguntas sin evidencia = 100%** (el asistente rechaza responder en lugar de inventar contratos o cifras).
   - **Latencia p95 < 500 ms** en consultas locales.
3. Si la tasa de grounding es menor a 100%, bloquear el cambio y reportar el caso exacto fallido.
