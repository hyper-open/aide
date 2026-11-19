"""轻量 LLM 客户端：调用本地 LLM 网关（OpenAI 兼容接口）。

用于：
- 意图识别 / 工具选择（function calling）
- 工具结果融合生成（可选）

配置通过环境变量注入（默认复用 rag-app 所用的网关地址）。
"""
from __future__ import annotations

import os

import httpx


class LLMClient:
    def __init__(self) -> None:
        self.base_url = os.getenv("LLM_BASE_URL", "http://127.0.0.1:8317/v1").rstrip("/")
        self.api_key = os.getenv("LLM_API_KEY", "")
        self.model = os.getenv("LLM_MODEL", "deepseek-v4-flash")
        self.timeout = float(os.getenv("LLM_TIMEOUT", "30"))
        self._client = httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
    ) -> dict:
        """调用 chat completions，返回原始响应 dict。"""
        payload: dict = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        r = await self._client.post("/chat/completions", json=payload, headers=headers)
        r.raise_for_status()
        return r.json()

    async def complete_text(self, messages: list[dict], **kw) -> str:
        data = await self.chat(messages, **kw)
        return data["choices"][0]["message"].get("content") or ""

    async def chat_with_tools(self, messages: list[dict], tools: list[dict],
                              **kw) -> dict:
        data = await self.chat(messages, tools=tools, **kw)
        return data["choices"][0]["message"]


llm_client = LLMClient()
