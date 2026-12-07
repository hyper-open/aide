"""FastAPI 应用入口。

启动：uvicorn app.main:app --reload --port 8010
或：  .venv/bin/uvicorn app.main:app --port 8010
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.api.chat import router as chat_router
from app.integrations.billing_client import billing_client
from app.integrations.llm_client import llm_client
from app.integrations.rag_client import rag_client

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await rag_client.aclose()
    await llm_client.aclose()
    await billing_client.aclose()


app = FastAPI(title="Aide · 智客云 智能客服", version="0.1.0", lifespan=lifespan)
app.include_router(chat_router)


@app.get("/", response_class=HTMLResponse)
async def index():
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


# 静态资源（如需要可在此挂载）
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
