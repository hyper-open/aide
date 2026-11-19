"""知识库 RAG 服务客户端。

封装 rag-app 的 HTTP 接口，把"知识问答引擎"适配成智能客服可用的能力：
- chat / chat_stream：问答（支持多轮 history、知识分区 dept、检索范式 paradigm）
- search：纯检索
- ingest_text / ingest_file：入库
- documents / feedback：文档列表、反馈

设计要点：
- 统一超时与错误，抛 RagError 让上层做降级（转人工/兜底话术）。
- refused=True 视为"低置信"，是转人工的天然信号。
"""
from __future__ import annotations

import json
from typing import Any, AsyncIterator, Iterable

import httpx

from app.config import settings


class RagError(Exception):
    """RAG 服务调用失败（超时/5xx/网络）。上层据此降级。"""


class RagClient:
    def __init__(self, base_url: str | None = None, timeout: float | None = None):
        self.base_url = (base_url or settings.RAG_BASE_URL).rstrip("/")
        self.timeout = timeout or settings.RAG_TIMEOUT
        self._client = httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    # ---------- 健康 ----------
    async def health(self) -> dict:
        try:
            r = await self._client.get("/health")
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:  # noqa: BLE001
            raise RagError(f"health failed: {e}") from e

    # ---------- 问答 ----------
    async def chat(
        self,
        question: str,
        *,
        dept: str | None = None,
        paradigm: str | None = None,
        history: Iterable[dict] | None = None,
    ) -> dict[str, Any]:
        """一次性问答。

        返回 rag-app 的原始结果：
        {answer, citations, refused, paradigm, retrieved, route_reason, trace}
        """
        payload = {
            "question": question,
            "dept": dept,
            "paradigm": paradigm,
            "history": list(history) if history else [],
        }
        try:
            r = await self._client.post("/api/chat", json=payload)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:  # noqa: BLE001
            raise RagError(f"chat failed: {e}") from e

    async def chat_stream(
        self,
        question: str,
        *,
        dept: str | None = None,
        paradigm: str | None = None,
        history: Iterable[dict] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """SSE 流式问答，逐帧产出 rag-app 的事件。

        事件类型：
        - {"type": "citations", "citations": [...]}   首帧，参考来源
        - {"type": "delta", "content": "..."}         逐字增量
        - 末尾可能带 {"type": "done"|...} 等，原样透传
        """
        payload = {
            "question": question,
            "dept": dept,
            "paradigm": paradigm,
            "history": list(history) if history else [],
        }
        try:
            async with self._client.stream(
                "POST", "/api/chat/stream", json=payload
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[len("data:"):].strip()
                    if not raw or raw == "[DONE]":
                        continue
                    try:
                        yield json.loads(raw)
                    except json.JSONDecodeError:
                        continue
        except httpx.HTTPError as e:  # noqa: BLE001
            raise RagError(f"chat_stream failed: {e}") from e

    # ---------- 检索 ----------
    async def search(self, q: str, k: int = 5, dept: str | None = None) -> list[dict]:
        params: dict[str, Any] = {"q": q, "k": k}
        if dept:
            params["dept"] = dept
        try:
            r = await self._client.get("/api/search", params=params)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:  # noqa: BLE001
            raise RagError(f"search failed: {e}") from e

    # ---------- 入库 ----------
    async def ingest_text(
        self,
        title: str,
        text: str,
        *,
        dept: str = "public",
        sec_level: str = "internal",
        source_uri: str | None = None,
    ) -> dict:
        try:
            r = await self._client.post(
                "/api/ingest/text",
                json={
                    "title": title,
                    "text": text,
                    "dept": dept,
                    "sec_level": sec_level,
                    "source_uri": source_uri,
                },
            )
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:  # noqa: BLE001
            raise RagError(f"ingest_text failed: {e}") from e

    async def ingest_file(
        self, path: str, *, dept: str = "public", sec_level: str = "internal"
    ) -> dict:
        try:
            r = await self._client.post(
                "/api/ingest/file",
                json={"path": path, "dept": dept, "sec_level": sec_level},
            )
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:  # noqa: BLE001
            raise RagError(f"ingest_file failed: {e}") from e

    # ---------- 其他 ----------
    async def documents(self) -> list[dict]:
        try:
            r = await self._client.get("/api/documents")
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:  # noqa: BLE001
            raise RagError(f"documents failed: {e}") from e

    async def feedback(self, payload: dict) -> dict:
        try:
            r = await self._client.post("/api/feedback", json=payload)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:  # noqa: BLE001
            raise RagError(f"feedback failed: {e}") from e


# 全局单例（FastAPI 生命周期内复用连接池）
rag_client = RagClient()
