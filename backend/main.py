from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError
from backend.api.routes import router
from backend.api.assets import router as assets_router
from backend.config import ROOT
from backend.database.session import init_db


@asynccontextmanager
async def lifespan(app):
    init_db()
    yield


app = FastAPI(title="短视频平台数据综合分析", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def read_only_api(request: Request, call_next):
    if request.url.path.startswith(("/api/jobs", "/api/auth", "/api/collection")):
        return JSONResponse(
            {"detail": "采集功能已停用，使用现有数据进行分析"}, status_code=410
        )
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        return JSONResponse({"detail": "网站仅提供数据查询与分析"}, status_code=405)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.exception_handler(SQLAlchemyError)
async def database_error(request, exc):
    return JSONResponse(
        {"detail": "数据库操作失败，请检查 PostgreSQL 状态和服务日志"}, status_code=503
    )


app.include_router(router)
app.include_router(assets_router)
dist = ROOT / "frontend/dist"
if (dist / "assets").exists():
    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def frontend(path: str):
    if path.startswith("api/") or path == "api":
        raise HTTPException(404, "API 不存在")
    index = dist / "index.html"
    if not index.exists():
        raise HTTPException(404, "请先构建前端，或打开 http://localhost:5173")
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
