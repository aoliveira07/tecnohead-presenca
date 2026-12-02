from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import router
from app.runtime import Runtime
from app.settings import Settings, load_settings


def create_app(settings: Settings | None = None, runtime: Runtime | None = None) -> FastAPI:
    app_settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.runtime = runtime or Runtime(app_settings)
        await app.state.runtime.start()
        try:
            yield
        finally:
            await app.state.runtime.stop()

    app = FastAPI(
        title="TecnoHead Presença",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def ingress_only(request: Request, call_next):
        if app_settings.enforce_ingress and request.client and request.client.host != "172.30.32.2":
            return JSONResponse(
                status_code=403, content={"detail": "acesso somente pelo Ingress do Home Assistant"}
            )
        return await call_next(request)

    app.include_router(router)
    web_dir = Path(__file__).resolve().parents[1] / "web"
    app.mount("/static", StaticFiles(directory=web_dir / "static"), name="static")

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(web_dir / "index.html")

    return app


app = create_app()
