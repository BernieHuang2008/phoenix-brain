from __future__ import annotations

import asyncio
import hmac
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ai.prompts_router import router as prompts_router
from ai.skill_env_router import router as skill_env_router
from ai.router import router as ai_router
from config import (
    PROJECT_ROOT,
    access_key,
    bind_host,
    bind_port,
    cors_origins,
    ensure_data_layout,
)
from dispatch.router import router as dispatch_router
from memory.router import router as memory_router
from realtime import manager as realtime_manager
from realtime_router import router as realtime_router
from sessions.router import router as sessions_router
from skills.router import router as skills_router
from sub_agent.isolation.router import router as container_router

@asynccontextmanager
async def lifespan(_: FastAPI):
    realtime_manager.loop = asyncio.get_running_loop()
    yield


app = FastAPI(title="Phoenix Brain", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def access_key_middleware(request: Request, call_next):
    key = access_key()
    path = request.url.path
    if (
        key
        and path.startswith("/api")
        and path != "/api/health"
        and request.method != "OPTIONS"
    ):
        provided = request.headers.get("x-access-key", "").strip()
        auth = request.headers.get("authorization", "")
        if not provided and auth.lower().startswith("bearer "):
            provided = auth[7:].strip()
        if not hmac.compare_digest(provided, key):
            return JSONResponse(
                {"detail": "invalid or missing access key"}, status_code=401
            )
    return await call_next(request)


ensure_data_layout()
app.include_router(sessions_router)
app.include_router(ai_router)
app.include_router(skill_env_router)
app.include_router(prompts_router)
app.include_router(dispatch_router)
app.include_router(container_router)
app.include_router(memory_router)
app.include_router(skills_router)
app.include_router(realtime_router)

_FRONTEND_DIST = (PROJECT_ROOT / "frontend" / "dist").resolve()
if _FRONTEND_DIST.is_dir():
    from fastapi.responses import FileResponse

    @app.get("/{full_path:path}", include_in_schema=False)
    def frontend_spa(full_path: str) -> FileResponse:
        candidate = (_FRONTEND_DIST / full_path).resolve()
        if (
            full_path
            and candidate.is_file()
            and candidate.is_relative_to(_FRONTEND_DIST)
        ):
            return FileResponse(candidate)
        return FileResponse(_FRONTEND_DIST / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host=bind_host(), port=bind_port(), reload=True)
