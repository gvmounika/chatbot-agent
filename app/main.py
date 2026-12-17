"""FastAPI entry point.

Run:  uvicorn app.main:app --reload
Then: open http://127.0.0.1:8000 (test page) or POST /chat.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from .agent import build_agent, resolve_model
from .chat_service import ChatRequest, ChatResponse, ChatService
from .config import get_settings
from .ofbiz_client import build_client
from .session_store import build_store, session_key
from .speech import router as speech_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.service = ChatService(
        agent=build_agent(resolve_model(settings.model)),
        store=build_store(settings),
        ofbiz=build_client(settings),
        settings=settings,
    )
    logging.getLogger("chatbot").info("model=%s ofbiz=%s sessions=%s", settings.model, settings.ofbiz_mode,
                                      "redis" if settings.redis_url else "memory")
    yield


app = FastAPI(title="Daily Orders chatbot (sample)", lifespan=lifespan)
app.include_router(speech_router)  # mic input + spoken replies for the test page (Sarvam)


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    return await app.state.service.handle(req)


@app.delete("/sessions/{tenant_id}/{channel}/{retailer_id}", status_code=204)
async def reset_session(tenant_id: str, channel: str, retailer_id: str) -> None:
    await app.state.service.store.delete(session_key(tenant_id, channel, retailer_id))


@app.get("/health")
async def health() -> dict[str, str]:
    s = get_settings()
    return {"status": "ok", "model": s.model, "ofbiz_mode": s.ofbiz_mode}


@app.get("/", response_class=HTMLResponse)
async def test_page() -> str:
    return (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")
