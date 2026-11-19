"""会话存储：基于 Redis 的多轮上下文持久化。

设计：
- 每个 session 存一个 list（消息记录） + 一个滚动摘要字段。
- key 前缀 `cs:` 与知识库 redis 数据隔离。
- 提供 append / get_history / get_summary / clear。
- Redis 不可用时自动降级为进程内内存字典（保证可用性）。
"""
from __future__ import annotations

import json
import os
import time

try:
    import redis  # type: ignore
except Exception:  # noqa: BLE001
    redis = None

PREFIX = "cs:"
MAX_TURNS = 12          # 保留最近 N 条消息
TTL_SECONDS = 60 * 60 * 24  # 会话 1 天过期


class SessionStore:
    def __init__(self) -> None:
        self.url = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
        self._mem: dict[str, list[dict]] = {}
        self._mem_pending: dict[str, dict] = {}
        self._client = None
        if redis is not None:
            try:
                c = redis.Redis.from_url(self.url, decode_responses=True,
                                         socket_connect_timeout=2, socket_timeout=2)
                c.ping()
                self._client = c
            except Exception:  # noqa: BLE001
                self._client = None

    @property
    def backend(self) -> str:
        return "redis" if self._client else "memory"

    def _key(self, session_id: str) -> str:
        return f"{PREFIX}{session_id}"

    def append(self, session_id: str, sender: str, text: str,
               meta: dict | None = None) -> None:
        msg = {"sender": sender, "text": text, "ts": int(time.time())}
        if meta:
            msg["meta"] = meta
        if self._client:
            k = self._key(session_id)
            self._client.rpush(k, json.dumps(msg, ensure_ascii=False))
            self._client.ltrim(k, -MAX_TURNS, -1)
            self._client.expire(k, TTL_SECONDS)
        else:
            lst = self._mem.setdefault(session_id, [])
            lst.append(msg)
            del lst[:-MAX_TURNS]

    def get_history(self, session_id: str) -> list[dict]:
        """返回客服格式的历史（sender/content）。"""
        if self._client:
            raw = self._client.lrange(self._key(session_id), 0, -1)
            items = [json.loads(x) for x in raw]
        else:
            items = list(self._mem.get(session_id, []))
        out = []
        for m in items:
            out.append({"sender": m["sender"], "content": {"text": m["text"]},
                        "ts": m.get("ts"), "meta": m.get("meta")})
        return out

    def clear(self, session_id: str) -> None:
        if self._client:
            self._client.delete(self._key(session_id))
            self._client.delete(self._pending_key(session_id))
        else:
            self._mem.pop(session_id, None)
            self._mem_pending.pop(session_id, None)

    # ---------- 待确认动作（写操作二次确认）----------
    def _pending_key(self, session_id: str) -> str:
        return f"{PREFIX}pending:{session_id}"

    def set_pending(self, session_id: str, action: dict, ttl: int = 300) -> None:
        if self._client:
            self._client.setex(self._pending_key(session_id), ttl,
                               json.dumps(action, ensure_ascii=False))
        else:
            self._mem_pending[session_id] = action

    def get_pending(self, session_id: str) -> dict | None:
        if self._client:
            raw = self._client.get(self._pending_key(session_id))
            return json.loads(raw) if raw else None
        return self._mem_pending.get(session_id)

    def clear_pending(self, session_id: str) -> None:
        if self._client:
            self._client.delete(self._pending_key(session_id))
        else:
            self._mem_pending.pop(session_id, None)


session_store = SessionStore()
