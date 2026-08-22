"""Low-level HTTP client for the real Devin v1 API, plus a drop-in mock used
when no API key is configured (or in tests) so the rest of Civilization OS
never has to branch on "do we have Devin or not" -- it just talks to whatever
implements `DevinClientProtocol`.

Devin v1 reference (https://docs.devin.ai/api-reference/v1):
  POST /v1/sessions                     -> create a session
  GET  /v1/sessions/{session_id}        -> poll status / structured_output
  POST /v1/sessions/{session_id}/message -> send a follow-up message
Auth: `Authorization: Bearer <DEVIN_API_KEY>` (Personal API Key, apk_user_*)
"""
from __future__ import annotations

import asyncio
import itertools
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol

import httpx

TERMINAL_STATES = {"finished", "blocked", "expired"}


class DevinAPIError(RuntimeError):
    """Raised when the Devin API returns an error response."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(f"Devin API error {status_code}: {detail}")
        self.status_code = status_code
        self.detail = detail


@dataclass
class SessionMessage:
    event_id: str
    type: str
    message: str
    origin: Optional[str] = None
    timestamp: Optional[str] = None


@dataclass
class SessionState:
    session_id: str
    status: str
    status_enum: Optional[str] = None
    structured_output: Optional[Dict[str, Any]] = None
    messages: List[SessionMessage] = field(default_factory=list)
    url: Optional[str] = None
    pull_request_url: Optional[str] = None

    @property
    def is_terminal(self) -> bool:
        return self.status_enum in TERMINAL_STATES


class DevinClientProtocol(Protocol):
    async def create_session(
        self,
        prompt: str,
        *,
        structured_output_schema: Optional[Dict[str, Any]] = None,
        tags: Optional[List[str]] = None,
        title: Optional[str] = None,
        max_acu_limit: Optional[int] = None,
    ) -> SessionState: ...

    async def get_session(self, session_id: str) -> SessionState: ...

    async def send_message(self, session_id: str, message: str) -> None: ...

    async def wait_for_update(
        self,
        session_id: str,
        *,
        since_message_count: int = 0,
        timeout: float = 180.0,
        poll_interval: float = 3.0,
    ) -> SessionState: ...

    async def aclose(self) -> None: ...


class DevinClient:
    """Real Devin v1 API client backed by httpx.AsyncClient."""

    is_mock = False

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.devin.ai/v1",
        *,
        default_max_acu_limit: Optional[int] = None,
        max_concurrent_sessions: int = 4,
        request_timeout: float = 30.0,
    ):
        if not api_key:
            raise ValueError("DevinClient requires a non-empty API key")
        self._default_max_acu_limit = default_max_acu_limit
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            timeout=request_timeout,
        )
        # Caps how many Devin sessions this process will have in flight at once,
        # independent of how many agents want one -- protects against runaway ACU spend.
        self._semaphore = asyncio.Semaphore(max_concurrent_sessions)

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        for attempt in range(4):
            resp = await self._client.request(method, path, **kwargs)
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt < 3:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
            if resp.status_code >= 400:
                try:
                    detail = resp.json().get("detail", resp.text)
                except Exception:
                    detail = resp.text
                raise DevinAPIError(resp.status_code, str(detail))
            return resp
        raise DevinAPIError(resp.status_code, "exhausted retries")

    async def create_session(
        self,
        prompt: str,
        *,
        structured_output_schema: Optional[Dict[str, Any]] = None,
        tags: Optional[List[str]] = None,
        title: Optional[str] = None,
        max_acu_limit: Optional[int] = None,
    ) -> SessionState:
        payload: Dict[str, Any] = {"prompt": prompt, "idempotent": False}
        if structured_output_schema is not None:
            payload["structured_output_schema"] = structured_output_schema
        if tags:
            payload["tags"] = tags
        if title:
            payload["title"] = title
        limit = max_acu_limit if max_acu_limit is not None else self._default_max_acu_limit
        if limit:
            payload["max_acu_limit"] = limit

        async with self._semaphore:
            resp = await self._request("POST", "/sessions", json=payload)
        data = resp.json()
        return SessionState(
            session_id=data["session_id"],
            status="requested",
            status_enum="working",
            url=data.get("url"),
        )

    async def get_session(self, session_id: str) -> SessionState:
        resp = await self._request("GET", f"/sessions/{session_id}")
        data = resp.json()
        messages = [
            SessionMessage(
                event_id=m.get("event_id", ""),
                type=m.get("type", ""),
                message=m.get("message", ""),
                origin=m.get("origin"),
                timestamp=m.get("timestamp"),
            )
            for m in data.get("messages", []) or []
        ]
        pr = data.get("pull_request") or {}
        return SessionState(
            session_id=data["session_id"],
            status=data.get("status", "unknown"),
            status_enum=data.get("status_enum"),
            structured_output=data.get("structured_output"),
            messages=messages,
            pull_request_url=pr.get("url"),
        )

    async def send_message(self, session_id: str, message: str) -> None:
        async with self._semaphore:
            await self._request(
                "POST", f"/sessions/{session_id}/message", json={"message": message}
            )

    async def wait_for_update(
        self,
        session_id: str,
        *,
        since_message_count: int = 0,
        timeout: float = 180.0,
        poll_interval: float = 3.0,
    ) -> SessionState:
        """Poll a session until it produces structured output, new messages,
        reaches a terminal state, or the timeout elapses (caller then falls
        back to a heuristic decision for that tick rather than blocking forever).
        """
        deadline = time.monotonic() + timeout
        while True:
            state = await self.get_session(session_id)
            if state.structured_output is not None:
                return state
            if len(state.messages) > since_message_count:
                return state
            if state.is_terminal:
                return state
            if time.monotonic() >= deadline:
                return state
            await asyncio.sleep(poll_interval)

    async def aclose(self) -> None:
        await self._client.aclose()


class MockDevinClient:
    """Offline stand-in for DevinClient with the identical interface.

    Used automatically when no DEVIN_API_KEY is set, and in tests. It never
    makes network calls. Each "session" just stores whatever a test or the
    default responder decides its structured_output should be, so higher
    layers (DevinBrain, DevinBuilderAgent) can be exercised end-to-end for
    free before real credits are spent.
    """

    def __init__(self, responder=None):
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._ids = itertools.count(1)
        # responder(prompt, schema) -> dict structured_output, override in tests
        self._responder = responder or self._default_responder

    @staticmethod
    def _default_responder(prompt: str, schema: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "reasoning": "[mock brain] Maintaining current posture; no live Devin session configured.",
            "resource_offers": [],
            "resource_requests": [],
            "contract_responses": [],
            "priority_focus": "stability",
        }

    is_mock = True

    async def create_session(
        self,
        prompt: str,
        *,
        structured_output_schema: Optional[Dict[str, Any]] = None,
        tags: Optional[List[str]] = None,
        title: Optional[str] = None,
        max_acu_limit: Optional[int] = None,
    ) -> SessionState:
        sid = f"mock-session-{next(self._ids)}"
        output = self._responder(prompt, structured_output_schema)
        self._sessions[sid] = {"messages": [], "structured_output": output, "prompt": prompt}
        return SessionState(
            session_id=sid, status="finished", status_enum="finished",
            structured_output=output, url=f"mock://sessions/{sid}",
        )

    async def get_session(self, session_id: str) -> SessionState:
        s = self._sessions[session_id]
        return SessionState(
            session_id=session_id, status="finished", status_enum="finished",
            structured_output=s["structured_output"], messages=list(s["messages"]),
        )

    async def send_message(self, session_id: str, message: str) -> None:
        s = self._sessions[session_id]
        s["messages"].append(
            SessionMessage(event_id=f"evt-{len(s['messages'])}", type="user_message", message=message, origin="user")
        )
        s["structured_output"] = self._responder(message, None)

    async def wait_for_update(
        self,
        session_id: str,
        *,
        since_message_count: int = 0,
        timeout: float = 180.0,
        poll_interval: float = 3.0,
    ) -> SessionState:
        return await self.get_session(session_id)

    async def aclose(self) -> None:
        return None


def build_devin_client(settings) -> DevinClientProtocol:
    """Factory: real client when a key is configured, mock otherwise."""
    if settings.devin_live:
        return DevinClient(
            settings.devin_api_key,
            settings.devin_base_url,
            default_max_acu_limit=settings.devin_max_acu_limit,
            max_concurrent_sessions=settings.devin_max_concurrent_sessions,
        )
    return MockDevinClient()
