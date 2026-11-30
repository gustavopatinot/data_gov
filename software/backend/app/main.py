"""FastAPI application implementing contracts/api_v1.openapi.yaml."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from software.backend.app.config import Settings
from software.backend.app.repository import GoldRepository
from software.backend.app.schemas import (
    DECIMAL_QUERY_PATTERN,
    ContractDetail,
    ContractListResponse,
    EntityGraphResponse,
    EntityListResponse,
    EntityType,
    ExecutiveSummary,
    HealthResponse,
    HybridSearchRequest,
    HybridSearchResponse,
    RagQueryRequest,
    RagQueryResponse,
    RedFlagListResponse,
    RiskTier,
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
        expose_headers=["X-Request-ID", "X-Process-Time-Ms"],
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

    return app


app = create_app()
