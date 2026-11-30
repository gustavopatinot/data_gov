# SECOP Intelligence (`data_gov`)

Monorepo **contract-first** y **local-first** (portable a nube) para auditoría e inteligencia de contratación pública en Colombia (SECOP II, SECOP I, TVEC, DIVIPOLA, UNSPSC y PACO/SIRI).

Construido con arquitectura separada en **tres carriles especializados** (**Ingeniería de Datos**, **Ciencia de Datos** e **Ingeniería de Software**) acoplados únicamente mediante contratos inmutables (`contracts/`) y tablas Gold materializadas en batch.

## Arquitectura de Alto Nivel

```text
fixtures/ & Socrata API (datos.gov.co)
        │
        ▼
[DE] data_engineering/ingestion (Pydantic v2 Decimal + PyArrow decimal128(18,2) Parquet)
        │
        ▼
[DE] data_engineering/dbt_project (DuckDB local / BigQuery / Snowflake → Silver OCDS → Gold)
        │
        ▼
[DS] data_science/ (Batch versionado → Entity Resolution NIT/UT + Red Flags Ley 80/1150 + Hybrid Index)
        │
        ▼
[SWE] software/backend (FastAPI solo lectura sobre Gold + Grounded Forensic RAG)
        │
        ▼
[SWE] software/frontend (Explorador React + TypeScript + Grafo SVG + Consola Ley 80 + RAG)
```

## Estructura del Monorepo

```text
data_gov/
├── .antigravity/
│   ├── rules/secop-governance.md       # Las 4 reglas inquebrantables + 3 Gates
│   └── skills/                         # 4 Agent Skills ejecutables
│       ├── audit-secop-schema/
│       ├── validate-red-flags/
│       ├── verify-rag-grounding/
│       └── git-pr-standard/
├── contracts/                          # Fuente única de verdad (congelada antes de codificar)
│   ├── secop_bronze.schema.json
│   ├── secop_silver_ocds.json
│   ├── gold_analytics.schema.json
│   └── api_v1.openapi.yaml
├── data_engineering/                   # Carril 1: Ingesta, dbt-duckdb, orquestación y schema audit
├── data_science/                       # Carril 2: Entity Resolution, Red Flags, Hybrid RAG y Evals
├── software/                           # Carril 3: FastAPI backend + React/TS frontend
├── fixtures/                           # Muestras estratificadas determinísticas (< 300 KB)
├── infra/                              # Docker Compose, Dockerfiles, Nginx y Terraform (GCP)
├── scripts/check_governance.py         # Guardrail ejecutable de gobernanza
├── tests/                              # Pruebas raíz de contratos y gobernanza
└── .github/workflows/ci.yml            # CI completo de los 3 carriles y los 3 Gates
```

## Reglas Inquebrantables (Workspace Rules)

1. **Finanzas en decimal exacto**: `DECIMAL(18,2)` en SQL/DuckDB/dbt, `decimal128(18,2)` en PyArrow, `Decimal` en Python y strings decimales exactos (`^-?\d+\.\d{2}$`) en JSON/OpenAPI/UI. Cero `float` en montos.
2. **Identificadores como texto**: `NIT`, `DIVIPOLA` (`05001`), `UNSPSC` (`01010100`) e `id_contrato` siempre como `VARCHAR`/`string` para jamás truncar ceros a la izquierda.
3. **Cero datos crudos en Git**: Bloqueo en `.gitignore`, `scripts/check_governance.py` y CI de `.parquet`, `.csv`, `.duckdb` o archivos > 5 MB.
4. **Código modular, cero notebooks en producción**: Toda lógica analítica vive en paquetes `.py` testeados con `pytest`.

## Inicio Rápido Local (Zero-Copy DuckDB)

```bash
# 1. Validar gobernanza y contratos
make governance

# 2. Ejecutar pipeline DE (Bronze Parquet → dbt build + dbt test → Gold)
make de

# 3. Ejecutar pipeline batch DS (Entity Resolution + Red Flags + Hybrid Search + Evals)
make ds

# 4. Ejecutar las 3 skills de auditoría (Gate 1 y Gate 2)
make audit

# 5. Ejecutar linting, suite completa pytest y build de frontend
make lint && make test && make ui

# 6. Levantar backend FastAPI (puerto 8000) y frontend Vite (puerto 5173)
make api
# En otra terminal:
npm --prefix software/frontend run dev
```

## Despliegue con Docker Compose

```bash
docker compose -f infra/docker-compose.yml up --build
```

## Portabilidad a Nube (BigQuery / Snowflake / Cloud Run)

- `data_engineering/dbt_project/profiles.yml` incluye perfiles listos para `prod_bigquery` y `prod_snowflake` ejecutando exactamente el mismo SQL estándar de `dbt_project/models/`.
- `infra/terraform/` provisiona GCS (Bronze/Gold), BigQuery (`bronze`/`silver`/`gold`), Artifact Registry, Service Accounts de mínimo privilegio y Cloud Run v2.
