from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.ha_client import HomeAssistantError
from app.models import AssociationForm
from app.runtime import Runtime

router = APIRouter(prefix="/api")


def runtime_from(request: Request) -> Runtime:
    return request.app.state.runtime


def translate_error(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail="associação não encontrada")
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, HomeAssistantError):
        return HTTPException(status_code=502, detail=str(exc))
    return HTTPException(status_code=500, detail="falha interna do TecnoHead Presença")


@router.get("/health")
async def health(request: Request) -> dict[str, object]:
    runtime = runtime_from(request)
    return {"ok": True, "app_version": runtime.settings.app_version, "ha_available": runtime.ha_available}


@router.get("/status")
async def status(request: Request) -> dict[str, object]:
    return runtime_from(request).status()


@router.get("/entities")
async def entities(request: Request, refresh: bool = Query(default=False)) -> dict[str, object]:
    runtime = runtime_from(request)
    if refresh:
        await runtime.refresh_entities()
    return runtime.entities_payload()


@router.get("/associations")
async def associations(request: Request) -> list[dict[str, object]]:
    return runtime_from(request).status()["associations"]  # type: ignore[return-value]


@router.post("/associations")
async def create_association(payload: AssociationForm, request: Request) -> dict[str, object]:
    try:
        return await runtime_from(request).create_association(payload)
    except Exception as exc:
        raise translate_error(exc) from exc


@router.put("/associations/{association_id}")
async def update_association(
    association_id: str,
    payload: AssociationForm,
    request: Request,
) -> dict[str, object]:
    try:
        return await runtime_from(request).update_association(association_id, payload)
    except Exception as exc:
        raise translate_error(exc) from exc


@router.post("/associations/{association_id}/pause")
async def pause_association(association_id: str, request: Request) -> dict[str, object]:
    try:
        return await runtime_from(request).set_enabled(association_id, False)
    except Exception as exc:
        raise translate_error(exc) from exc


@router.post("/associations/{association_id}/resume")
async def resume_association(association_id: str, request: Request) -> dict[str, object]:
    try:
        return await runtime_from(request).set_enabled(association_id, True)
    except Exception as exc:
        raise translate_error(exc) from exc


@router.delete("/associations/{association_id}")
async def delete_association(association_id: str, request: Request) -> dict[str, bool]:
    try:
        await runtime_from(request).delete_association(association_id)
    except Exception as exc:
        raise translate_error(exc) from exc
    return {"deleted": True}


@router.get("/events")
async def events(request: Request, limit: int = Query(default=100, ge=1, le=300)) -> list[dict[str, object]]:
    return list(runtime_from(request).events)[-limit:]
