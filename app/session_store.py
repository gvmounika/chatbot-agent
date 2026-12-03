"""Conversation sessions: message history + any write waiting for the user's confirmation.

Key format: tenant:{tenant}:channel:{channel}:user:{user}, so tenants never share keys.
Redis is used when CHATBOT_REDIS_URL is set; otherwise an in-memory dict (dev only).
"""

from __future__ import annotations

import time
from typing import Protocol

from pydantic import BaseModel, Field
from pydantic_ai import ModelMessage, ModelMessagesTypeAdapter
from pydantic_ai.messages import ModelRequest, UserPromptPart


class PendingApproval(BaseModel):
    tool_call_id: str
    tool_name: str
    args: dict
    summary: str


class Session(BaseModel):
    key: str
    history_json: str = "[]"
    pending: list[PendingApproval] = Field(default_factory=list)

    @property
    def history(self) -> list[ModelMessage]:
        return list(ModelMessagesTypeAdapter.validate_json(self.history_json))

    def set_history(self, messages: list[ModelMessage], max_messages: int) -> None:
        self.history_json = ModelMessagesTypeAdapter.dump_json(trim_history(messages, max_messages)).decode()


def session_key(tenant_id: str, channel: str, user_id: str) -> str:
    return f"tenant:{tenant_id}:channel:{channel}:user:{user_id}"


def trim_history(messages: list[ModelMessage], max_messages: int) -> list[ModelMessage]:
    """Keep roughly the last max_messages, but only cut where a new user turn starts,
    so a tool call is never separated from its tool result."""
    if len(messages) <= max_messages:
        return messages
    for i in range(len(messages) - max_messages, len(messages)):
        msg = messages[i]
        if isinstance(msg, ModelRequest) and any(isinstance(p, UserPromptPart) for p in msg.parts):
            return messages[i:]
    return messages  # no safe cut point: keep everything rather than corrupt the history


class SessionStore(Protocol):
    async def load(self, key: str) -> Session: ...
    async def save(self, session: Session) -> None: ...
    async def delete(self, key: str) -> None: ...


class InMemorySessionStore:
    def __init__(self, ttl_seconds: int) -> None:
        self.ttl = ttl_seconds
        self._data: dict[str, tuple[float, str]] = {}

    async def load(self, key: str) -> Session:
        item = self._data.get(key)
        if item and item[0] > time.monotonic():
            return Session.model_validate_json(item[1])
        return Session(key=key)

    async def save(self, session: Session) -> None:
        self._data[session.key] = (time.monotonic() + self.ttl, session.model_dump_json())

    async def delete(self, key: str) -> None:
        self._data.pop(key, None)


class RedisSessionStore:
    def __init__(self, url: str, ttl_seconds: int) -> None:
        import redis.asyncio as redis

        self.ttl = ttl_seconds
        self._redis = redis.from_url(url)

    async def load(self, key: str) -> Session:
        raw = await self._redis.get(key)
        return Session.model_validate_json(raw) if raw else Session(key=key)

    async def save(self, session: Session) -> None:
        await self._redis.set(session.key, session.model_dump_json(), ex=self.ttl)

    async def delete(self, key: str) -> None:
        await self._redis.delete(key)


def build_store(settings) -> SessionStore:
    if settings.redis_url:
        return RedisSessionStore(settings.redis_url, settings.session_ttl_seconds)
    return InMemorySessionStore(settings.session_ttl_seconds)
