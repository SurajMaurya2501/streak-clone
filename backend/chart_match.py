"""FastAPI endpoints for chart-image retrieval."""

from __future__ import annotations

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response

from chart_match_service import (
    DEFAULT_MIN_SCORE,
    DEFAULT_TOP_K,
    build_or_refresh_index,
    get_config,
    import_uploaded_folder,
    query_history,
    query_similar_images,
    resolve_image_preview,
    update_config,
)
from database import init_db, session_scope
from models import ChartMatchConfigOut, ChartMatchConfigUpdate, ChartMatchIndexRequest, ChartMatchQueryResponse

router = APIRouter(prefix="/api/chart-match", tags=["chart-match"])


@router.get("/config")
def api_get_config() -> ChartMatchConfigOut:
    init_db()
    with session_scope() as session:
        return get_config(session)


@router.post("/config")
def api_update_config(payload: ChartMatchConfigUpdate) -> ChartMatchConfigOut:
    init_db()
    with session_scope() as session:
        return update_config(session, payload)


@router.post("/index")
def api_reindex(payload: ChartMatchIndexRequest):
    init_db()
    with session_scope() as session:
        stats = build_or_refresh_index(session, rebuild=payload.rebuild)
        return {"stats": stats.model_dump()}


@router.post("/query")
async def api_query(
    image: UploadFile = File(...),
    top_k: int = Form(DEFAULT_TOP_K),
    min_score: float = Form(DEFAULT_MIN_SCORE),
) -> ChartMatchQueryResponse:
    init_db()
    raw = await image.read()
    with session_scope() as session:
        payload = query_similar_images(
            session,
            raw,
            image.filename or "query-image",
            top_k=top_k,
            min_score=min_score,
        )
        return ChartMatchQueryResponse.model_validate(payload)


@router.get("/history")
def api_history(limit: int = 20):
    init_db()
    with session_scope() as session:
        return {"queries": query_history(session, limit=limit)}


@router.post("/import-folder")
async def api_import_folder(files: list[UploadFile] = File(...)):
    init_db()
    payload: list[tuple[str, bytes]] = []
    for item in files:
        payload.append((item.filename or "image", await item.read()))
    with session_scope() as session:
        result = import_uploaded_folder(session, payload)
        return result


@router.get("/image/{image_id}")
def api_image_preview(image_id: int):
    init_db()
    with session_scope() as session:
        raw, media_type = resolve_image_preview(session, image_id)
        return Response(content=raw, media_type=media_type)
