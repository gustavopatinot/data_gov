"""FastAPI application implementing contracts/api_v1.openapi.yaml."""

from __future__ import annotations

import csv
import io
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from software.backend.app.competency_questions import list_competency_questions
from software.backend.app.config import Settings
from software.backend.app.ocds_builder import build_ocds_release_package
from software.backend.app.repository import GoldRepository
from software.backend.app.schemas import (
    DECIMAL_QUERY_PATTERN,
    BuyerProfileResponse,
    CompetencyQuestionListResponse,
    CompetencyQuestionRunResponse,
    ContractDetail,
    ContractListResponse,
    DataQualityResponse,
    EntityGraphResponse,
    EntityListResponse,
    EntityType,
    ExecutiveSummary,
    GoodProcurementResponse,
    HealthResponse,
    HybridSearchRequest,
    HybridSearchResponse,
    MarketsAnalysisResponse,
    OcdsReleasePackage,
    RagQueryRequest,
    RagQueryResponse,
    RedFlagListResponse,
    RiskTier,
    SpendingDimension,
    SpendingExplorerResponse,
    SupplierProfileResponse,
)
from software.backend.app.search_service import SearchService

logger = logging.getLogger("secop.api")


def get_repository(request: Request) -> GoldRepository:
    return request.app.state.repository


def get_search_service(request: Request) -> SearchService:
    return request.app.state.search_service


def create_app(settings: Settings | None = None) -> FastAPI:
    """Application factory enabling isolated test instances and env-driven deployment."""
    cfg = settings or Settings.from_env()

    logging.basicConfig(
        level=getattr(logging, cfg.log_level.upper(), logging.INFO),
        format="%(asctime)s level=%(levelname)s logger=%(name)s %(message)s",
    )

    app = FastAPI(
        title=cfg.api_title,
        version=cfg.api_version,
        description=(
            "API analítica y forense sobre la capa Gold de SECOP I/II, TVEC, DIVIPOLA, "
            "UNSPSC y PACO. Todos los montos se serializan como strings decimales exactos "
            "DECIMAL(18,2) y los identificadores (NIT, DIVIPOLA, UNSPSC, id_contrato) como "
            "strings preservando ceros a la izquierda."
        ),
    )

    repo = GoldRepository(cfg.db_path)
    app.state.settings = cfg
    app.state.repository = repo
    app.state.search_service = SearchService(repo=repo, data_dir=cfg.data_dir)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "X-Process-Time-Ms", "Content-Disposition"],
    )

    @app.middleware("http")
    async def request_tracing_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.2f}"
        logger.info(
            "request_id=%s method=%s path=%s status=%d duration_ms=%.2f",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response

    @app.get(
        "/health",
        operation_id="getHealth",
        summary="Estado del servicio y linaje del corte activo",
        response_model=HealthResponse,
    )
    def get_health(
        repository: Annotated[GoldRepository, Depends(get_repository)],
    ) -> HealthResponse:
        return repository.get_health()

    @app.get(
        "/api/v1/summary",
        operation_id="getSummary",
        summary="Resumen ejecutivo de contratación, riesgo y linaje",
        response_model=ExecutiveSummary,
    )
    def get_summary(
        repository: Annotated[GoldRepository, Depends(get_repository)],
    ) -> ExecutiveSummary:
        return repository.get_executive_summary()

    @app.get(
        "/api/v1/contracts",
        operation_id="listContracts",
        summary="Listar contratos de la capa Gold con filtros estructurados",
        response_model=ContractListResponse,
    )
    def list_contracts(
        repository: Annotated[GoldRepository, Depends(get_repository)],
        departamento: Annotated[str | None, Query()] = None,
        codigo_divipola: Annotated[str | None, Query(pattern=r"^\d{5}$")] = None,
        codigo_unspsc: Annotated[str | None, Query()] = None,
        modalidad: Annotated[str | None, Query()] = None,
        risk_tier: Annotated[RiskTier | None, Query()] = None,
        min_valor: Annotated[str | None, Query(pattern=DECIMAL_QUERY_PATTERN)] = None,
        max_valor: Annotated[str | None, Query(pattern=DECIMAL_QUERY_PATTERN)] = None,
        q: Annotated[str | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 25,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> ContractListResponse:
        return repository.list_contracts(
            departamento=departamento,
            codigo_divipola=codigo_divipola,
            codigo_unspsc=codigo_unspsc,
            modalidad=modalidad,
            risk_tier=risk_tier,
            min_valor=min_valor,
            max_valor=max_valor,
            q=q,
            limit=limit,
            offset=offset,
        )

    @app.get(
        "/api/v1/contracts/{id_contrato}",
        operation_id="getContractDetail",
        summary="Detalle forense de un contrato con alertas Red Flag, miembros UT y linaje",
        response_model=ContractDetail,
    )
    def get_contract_detail(
        id_contrato: str,
        repository: Annotated[GoldRepository, Depends(get_repository)],
    ) -> ContractDetail:
        detail = repository.get_contract_detail(id_contrato)
        if detail is None:
            raise HTTPException(
                status_code=404,
                detail=f"Contrato '{id_contrato}' no encontrado en la capa Gold.",
            )
        return detail

    @app.get(
        "/api/v1/entities",
        operation_id="listEntities",
        summary="Listar entidades y contratistas resueltos (Entity Resolution) con puntaje de riesgo",
        response_model=EntityListResponse,
    )
    def list_entities(
        repository: Annotated[GoldRepository, Depends(get_repository)],
        entity_type: Annotated[EntityType | None, Query()] = None,
        risk_tier: Annotated[RiskTier | None, Query()] = None,
        q: Annotated[str | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 30,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> EntityListResponse:
        return repository.list_entities(
            entity_type=entity_type,
            risk_tier=risk_tier,
            q=q,
            limit=limit,
            offset=offset,
        )

    @app.get(
        "/api/v1/entities/{entity_id}/graph",
        operation_id="getEntityGraph",
        summary="Subgrafo de relaciones de una entidad (Entidades, Consorcios/UT, Miembros y Contratos)",
        response_model=EntityGraphResponse,
    )
    def get_entity_graph(
        entity_id: str,
        repository: Annotated[GoldRepository, Depends(get_repository)],
    ) -> EntityGraphResponse:
        graph = repository.get_entity_graph(entity_id)
        if graph is None:
            raise HTTPException(
                status_code=404,
                detail=f"Entidad '{entity_id}' no encontrada en el grafo Gold.",
            )
        return graph

    @app.get(
        "/api/v1/red-flags",
        operation_id="listRedFlags",
        summary="Listar alertas de integridad (Ley 80/1150) con trazabilidad SQL",
        response_model=RedFlagListResponse,
    )
    def list_red_flags(
        repository: Annotated[GoldRepository, Depends(get_repository)],
        rule_id: Annotated[str | None, Query()] = None,
        severity: Annotated[RiskTier | None, Query()] = None,
        departamento: Annotated[str | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> RedFlagListResponse:
        return repository.list_red_flags(
            rule_id=rule_id,
            severity=severity,
            departamento=departamento,
            limit=limit,
            offset=offset,
        )

    @app.post(
        "/api/v1/search/hybrid",
        operation_id="hybridSearch",
        summary="Búsqueda semántica híbrida (vector + filtros estructurados DuckDB)",
        response_model=HybridSearchResponse,
    )
    def hybrid_search(
        payload: HybridSearchRequest,
        service: Annotated[SearchService, Depends(get_search_service)],
    ) -> HybridSearchResponse:
        return service.hybrid_search(payload)

    @app.post(
        "/api/v1/rag/query",
        operation_id="ragQuery",
        summary="Asistente forense RAG con grounding verificado (citas id_contrato y montos exactos)",
        response_model=RagQueryResponse,
    )
    def rag_query(
        payload: RagQueryRequest,
        service: Annotated[SearchService, Depends(get_search_service)],
    ) -> RagQueryResponse:
        return service.rag_query(payload)

    # ------------------------------------------------------------------
    # Modo Colombia v2 Endpoints
    # ------------------------------------------------------------------

    @app.get(
        "/api/v1/spending/explorer",
        operation_id="getSpendingExplorer",
        summary="Explorador jerárquico del gasto público (USAspending Spending Explorer + Mapa Colombia)",
        response_model=SpendingExplorerResponse,
    )
    def get_spending_explorer(
        repository: Annotated[GoldRepository, Depends(get_repository)],
        dimension: Annotated[SpendingDimension, Query()] = "sector",
        departamento: Annotated[str | None, Query()] = None,
        sector: Annotated[str | None, Query()] = None,
    ) -> SpendingExplorerResponse:
        return repository.get_spending_explorer(
            dimension=dimension,
            departamento=departamento,
            sector=sector,
        )

    @app.get(
        "/api/v1/markets",
        operation_id="getMarketsAnalysis",
        summary="Análisis de mercados públicos y concentración HHI por sector UNSPSC (Opentender Market Analysis)",
        response_model=MarketsAnalysisResponse,
    )
    def get_markets_analysis(
        repository: Annotated[GoldRepository, Depends(get_repository)],
    ) -> MarketsAnalysisResponse:
        return repository.get_markets_analysis()

    @app.get(
        "/api/v1/scores/good-procurement",
        operation_id="getGoodProcurementScores",
        summary="Índice de Buena Contratación Colombia (Transparencia + Integridad) con pesos ajustables (Opentender)",
        response_model=GoodProcurementResponse,
    )
    def get_good_procurement_scores(
        repository: Annotated[GoldRepository, Depends(get_repository)],
        w_transparency: Annotated[float, Query(ge=0, le=100)] = 50.0,
        w_integrity: Annotated[float, Query(ge=0, le=100)] = 50.0,
        w_rf001: Annotated[float, Query(ge=0, le=5)] = 1.0,
        w_rf002: Annotated[float, Query(ge=0, le=5)] = 1.5,
        w_rf003: Annotated[float, Query(ge=0, le=5)] = 1.0,
        w_rf004: Annotated[float, Query(ge=0, le=5)] = 2.0,
        w_rf005: Annotated[float, Query(ge=0, le=5)] = 1.0,
    ) -> GoodProcurementResponse:
        return repository.get_good_procurement_scores(
            w_transparency=w_transparency,
            w_integrity=w_integrity,
            w_rf001=w_rf001,
            w_rf002=w_rf002,
            w_rf003=w_rf003,
            w_rf004=w_rf004,
            w_rf005=w_rf005,
        )

    @app.get(
        "/api/v1/buyers/{nit_entidad}",
        operation_id="getBuyerProfile",
        summary="Perfil 360° de Entidad Compradora Estatal (USAspending Agency Profile + Opentender)",
        response_model=BuyerProfileResponse,
    )
    def get_buyer_profile(
        nit_entidad: str,
        repository: Annotated[GoldRepository, Depends(get_repository)],
    ) -> BuyerProfileResponse:
        profile = repository.get_buyer_profile(nit_entidad)
        if profile is None:
            raise HTTPException(
                status_code=404,
                detail=f"Entidad compradora '{nit_entidad}' no encontrada en la capa Gold.",
            )
        return profile

    @app.get(
        "/api/v1/suppliers/{entity_id}",
        operation_id="getSupplierProfile",
        summary="Perfil 360° de Proveedor o Consorcio/UT (USAspending Recipient Profile + PACO)",
        response_model=SupplierProfileResponse,
    )
    def get_supplier_profile(
        entity_id: str,
        repository: Annotated[GoldRepository, Depends(get_repository)],
    ) -> SupplierProfileResponse:
        profile = repository.get_supplier_profile(entity_id)
        if profile is None:
            raise HTTPException(
                status_code=404,
                detail=f"Proveedor '{entity_id}' no encontrado en la capa Gold.",
            )
        return profile

    @app.get(
        "/api/v1/contracts/{id_contrato}/ocds",
        operation_id="getContractOcdsRelease",
        summary="Exportar contrato individual en formato estándar OCDS 1.1 Release Package JSON (5 etapas)",
        response_model=OcdsReleasePackage,
    )
    def get_contract_ocds_release(
        id_contrato: str,
        request: Request,
        repository: Annotated[GoldRepository, Depends(get_repository)],
    ) -> OcdsReleasePackage:
        detail = repository.get_contract_detail(id_contrato)
        if detail is None:
            raise HTTPException(
                status_code=404,
                detail=f"Contrato '{id_contrato}' no encontrado en la capa Gold.",
            )
        return build_ocds_release_package(
            [detail],
            uri=str(request.url),
            cutoff_date=detail.cutoff_date,
        )

    @app.get(
        "/api/v1/ocds/package",
        operation_id="getOcdsPackage",
        summary="Exportar lote filtrado de contratos en formato OCDS 1.1 Release Package JSON",
        response_model=OcdsReleasePackage,
    )
    def get_ocds_package(
        request: Request,
        repository: Annotated[GoldRepository, Depends(get_repository)],
        departamento: Annotated[str | None, Query()] = None,
        modalidad: Annotated[str | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> OcdsReleasePackage:
        details = repository.list_contract_details(
            departamento=departamento,
            modalidad=modalidad,
            limit=limit,
        )
        _, cutoff_date = repository.get_lineage_metadata()
        return build_ocds_release_package(
            details,
            uri=str(request.url),
            cutoff_date=cutoff_date,
        )

    @app.get(
        "/api/v1/export/contracts",
        operation_id="exportContracts",
        summary="Download Center forense — descarga de contratos filtrados en CSV o JSON con linaje (USAspending)",
    )
    def export_contracts(
        repository: Annotated[GoldRepository, Depends(get_repository)],
        format: Annotated[Literal["csv", "json"], Query()] = "csv",
        departamento: Annotated[str | None, Query()] = None,
        modalidad: Annotated[str | None, Query()] = None,
        risk_tier: Annotated[RiskTier | None, Query()] = None,
    ) -> Response:
        listing = repository.list_contracts(
            departamento=departamento,
            modalidad=modalidad,
            risk_tier=risk_tier,
            limit=5000,
            offset=0,
        )
        dataset_version, cutoff_date = repository.get_lineage_metadata()
        stamp = cutoff_date or "export"

        if format == "json":
            payload = {
                "dataset_version": dataset_version,
                "cutoff_date": cutoff_date,
                "total": listing.total,
                "items": [item.model_dump() for item in listing.items],
            }
            return Response(
                content=json.dumps(payload, ensure_ascii=False, indent=2),
                media_type="application/json; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="secop_contracts_{stamp}.json"'
                },
            )

        fieldnames = [
            "id_contrato",
            "ocid",
            "source_dataset",
            "nombre_entidad",
            "nit_entidad_norm",
            "codigo_divipola",
            "departamento",
            "municipio",
            "nombre_contratista",
            "nit_contratista_norm",
            "es_consorcio_ut",
            "codigo_unspsc",
            "descripcion_unspsc",
            "modalidad_contratacion",
            "tipo_contrato",
            "estado_contrato",
            "objeto_contrato",
            "fecha_firma",
            "valor_contrato",
            "valor_adiciones",
            "valor_total",
            "flags_count",
            "max_severity",
            "dataset_version",
            "cutoff_date",
            "lineage_hash",
        ]
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        for item in listing.items:
            writer.writerow(item.model_dump())

        return Response(
            content=buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="secop_contracts_{stamp}.csv"'
            },
        )

    @app.get(
        "/api/v1/competency-questions",
        operation_id="listCompetencyQuestions",
        summary="Catálogo de Preguntas de Competencia auditables sobre el Grafo Contractual (TED Open Data Service)",
        response_model=CompetencyQuestionListResponse,
    )
    def get_competency_questions() -> CompetencyQuestionListResponse:
        return list_competency_questions()

    @app.post(
        "/api/v1/competency-questions/{question_id}/run",
        operation_id="runCompetencyQuestion",
        summary="Ejecutar una Pregunta de Competencia auditable contra la capa Gold y el Grafo Contractual",
        response_model=CompetencyQuestionRunResponse,
    )
    def run_competency_question(
        question_id: str,
        repository: Annotated[GoldRepository, Depends(get_repository)],
    ) -> CompetencyQuestionRunResponse:
        result = repository.run_competency_question(question_id)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail=f"Pregunta de competencia '{question_id}' no encontrada.",
            )
        return result

    @app.get(
        "/api/v1/data-quality",
        operation_id="getDataQualityReport",
        summary="Monitor de Calidad de Datos del SECOP (PPDS Data Quality Business Rules)",
        response_model=DataQualityResponse,
    )
    def get_data_quality_report(
        repository: Annotated[GoldRepository, Depends(get_repository)],
    ) -> DataQualityResponse:
        return repository.get_data_quality_report()

    return app


app = create_app()
