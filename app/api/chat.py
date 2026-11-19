"""FastAPI 路由：客服对外接口。

- POST /v1/chat          一次性问答（answer + citations + need_human + tool）
- POST /v1/chat/stream   SSE 流式问答
- GET  /v1/tools         可用工具列表
- GET  /v1/rag/health    知识库健康
- GET  /healthz          本服务健康
- DELETE /v1/session/{id} 清空会话

多租户：通过请求头 X-Tenant-Id 区分（默认 default）。
会话：按 tenant:session_id 存储于 Redis（不可用降级内存）。
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.integrations.llm_client import llm_client
from app.integrations.rag_client import RagError, rag_client
from app.intent import detect_intent
from app.orchestrator import _fmt_tool_answer, answer, route_dept, to_history, wants_human
from app.session.store import session_store
from app.tools.registry import run_tool, tool_specs

router = APIRouter()


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1)
    session_id: str | None = None
    # 前端可传最近若干轮作为上下文（若服务端已有会话则优先服务端）
    history: list[dict] = Field(default_factory=list)
    # wanbao 用户登录态 token（用于查询该用户的充值订单/余额/流水等）
    wanbao_token: str | None = None


def _ok(data: Any) -> dict:
    return {"code": 0, "message": "ok", "data": data}


def _sess_key(tenant: str, session_id: str | None, history: list[dict]) -> str | None:
    """租户隔离的会话 key。无 session_id 则不持久化。"""
    if not session_id:
        return None
    return f"{tenant}:{session_id}"


def _effective_history(key: str | None, client_history: list[dict]) -> list[dict]:
    """服务端会话优先，其次用前端传入的 history。"""
    if key:
        saved = session_store.get_history(key)
        if saved:
            return saved
    return client_history


@router.get("/healthz")
async def healthz():
    return {"ok": True, "session_backend": session_store.backend}


@router.get("/v1/rag/health")
async def rag_health():
    try:
        return _ok(await rag_client.health())
    except RagError as e:
        return JSONResponse(status_code=503, content={"code": 503, "message": str(e)})


@router.get("/v1/tools")
async def list_tools():
    return _ok([{"name": t["function"]["name"],
                 "description": t["function"]["description"]} for t in tool_specs()])


@router.delete("/v1/session/{session_id}")
async def clear_session(session_id: str, x_tenant_id: str = Header(default="default")):
    session_store.clear(f"{x_tenant_id}:{session_id}")
    return _ok({"cleared": f"{x_tenant_id}:{session_id}"})


@router.post("/v1/chat")
async def chat(req: ChatRequest, x_tenant_id: str = Header(default="default")):
    key = _sess_key(x_tenant_id, req.session_id, req.history)
    history = _effective_history(key, req.history)

    out = await answer(rag_client, req.question, history=history, llm=llm_client,
                       tenant=x_tenant_id, token=req.wanbao_token, session_key=key)

    # 持久化本轮对话
    if key:
        session_store.append(key, "user", req.question)
        session_store.append(key, "bot", out.answer,
                             meta={"tool": out.tool, "need_human": out.need_human})

    return _ok(
        {
            "answer": out.answer,
            "citations": out.citations,
            "need_human": out.need_human,
            "reason": out.reason,
            "dept": out.dept,
            "paradigm": out.paradigm,
            "tool": out.tool,
            "tool_result": out.tool_result,
            "session_id": req.session_id,
        }
    )


@router.post("/v1/chat/stream")
async def chat_stream(req: ChatRequest, x_tenant_id: str = Header(default="default")):
    key = _sess_key(x_tenant_id, req.session_id, req.history)
    history = _effective_history(key, req.history)

    async def gen():
        # 充值二次确认流程优先（复用编排层的非流式逻辑）
        from app.orchestrator import _handle_recharge
        charge = await _handle_recharge(req.question, token=req.wanbao_token, session_key=key)
        if charge is not None:
            for ch in charge.answer:
                yield _sse("delta", {"content": ch})
            yield _sse("done", {"need_human": charge.need_human, "reason": charge.reason,
                                "tool": charge.tool})
            if key:
                session_store.append(key, "user", req.question)
                session_store.append(key, "bot", charge.answer)
            return

        try:
            intent = await detect_intent(llm_client, req.question, history)
        except Exception:  # noqa: BLE001
            intent = None

        if (intent and intent.kind == "human") or wants_human(req.question):
            msg = "好的，正在为您转接人工客服，请稍候……"
            yield _sse("delta", {"content": msg})
            yield _sse("done", {"need_human": True, "reason": "user_requested_human"})
            if key:
                session_store.append(key, "user", req.question)
                session_store.append(key, "bot", msg, meta={"need_human": True})
            return

        if intent and intent.kind == "tool" and intent.tool_name:
            res = await run_tool(intent.tool_name, intent.args,
                                 {"token": req.wanbao_token, "tenant": x_tenant_id})
            ans = _fmt_tool_answer(intent.tool_name, res)
            yield _sse("tool", {"tool": intent.tool_name, "result": res})
            for ch in ans:
                yield _sse("delta", {"content": ch})
            yield _sse("done", {"need_human": False, "reason": f"tool:{intent.tool_name}",
                                "tool": intent.tool_name})
            if key:
                session_store.append(key, "user", req.question)
                session_store.append(key, "bot", ans, meta={"tool": intent.tool_name})
            return

        dept = route_dept(req.question)
        hist = to_history(history)
        got_cit = False
        paradigm = None
        collected = []
        try:
            async for ev in rag_client.chat_stream(req.question, dept=dept, history=hist):
                t = ev.get("type")
                if t == "citations":
                    got_cit = True
                    yield _sse("citations", {"citations": ev.get("citations") or []})
                elif t == "citations_final":
                    yield _sse("citations_final", {"citations": ev.get("citations") or []})
                elif t == "delta":
                    c = ev.get("content", "")
                    collected.append(c)
                    yield _sse("delta", {"content": c})
                elif t == "done":
                    paradigm = ev.get("paradigm")
        except RagError as e:
            yield _sse("error", {"message": f"知识库不可用：{e}"})
            yield _sse("done", {"need_human": True, "reason": "rag_error"})
            return

        yield _sse("done", {"need_human": False, "reason": "answered", "dept": dept,
                            "paradigm": paradigm, "had_citations": got_cit})
        if key:
            session_store.append(key, "user", req.question)
            session_store.append(key, "bot", "".join(collected))

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
