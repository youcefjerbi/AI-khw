import asyncio
from unittest.mock import patch

import httpx
import pytest
import respx

from civilization_os.core.devin_client import (
    DevinAPIError,
    DevinClient,
    MockDevinClient,
)

BASE = "https://api.devin.ai/v1"


# ------------------------------------------------------------- MockDevinClient --
async def test_mock_client_create_session_returns_default_reasoning():
    client = MockDevinClient()
    state = await client.create_session("hello", structured_output_schema={"type": "object"})
    assert state.status_enum == "finished"
    assert "mock brain" in state.structured_output["reasoning"]


async def test_mock_client_custom_responder():
    client = MockDevinClient(responder=lambda prompt, schema: {"reasoning": f"echo:{prompt}"})
    state = await client.create_session("hi there")
    assert state.structured_output["reasoning"] == "echo:hi there"


async def test_mock_client_send_message_updates_structured_output():
    client = MockDevinClient(responder=lambda prompt, schema: {"reasoning": prompt})
    state = await client.create_session("first")
    await client.send_message(state.session_id, "second")
    updated = await client.get_session(state.session_id)
    assert updated.structured_output["reasoning"] == "second"
    assert len(updated.messages) == 1


async def test_mock_client_is_mock_flag():
    assert MockDevinClient().is_mock is True


# ------------------------------------------------------------- real DevinClient --
@respx.mock
async def test_create_session_sends_correct_payload_and_parses_response():
    route = respx.post(f"{BASE}/sessions").mock(
        return_value=httpx.Response(200, json={"session_id": "sess-1", "url": "https://app.devin.ai/sessions/sess-1", "is_new_session": True})
    )
    client = DevinClient("apk_user_test", BASE, default_max_acu_limit=5)
    state = await client.create_session(
        "do the thing", structured_output_schema={"type": "object"}, tags=["t1"], title="Test",
    )
    assert state.session_id == "sess-1"
    assert state.url == "https://app.devin.ai/sessions/sess-1"
    request = route.calls[0].request
    assert request.headers["Authorization"] == "Bearer apk_user_test"
    import json
    body = json.loads(request.content)
    assert body["prompt"] == "do the thing"
    assert body["tags"] == ["t1"]
    assert body["title"] == "Test"
    assert body["max_acu_limit"] == 5
    await client.aclose()


@respx.mock
async def test_get_session_parses_status_and_structured_output():
    respx.get(f"{BASE}/sessions/sess-1").mock(
        return_value=httpx.Response(200, json={
            "session_id": "sess-1", "status": "running", "status_enum": "working",
            "structured_output": {"reasoning": "thinking"},
            "messages": [{"event_id": "e1", "type": "devin_message", "message": "hi", "origin": "devin", "timestamp": "now"}],
        })
    )
    client = DevinClient("apk_user_test", BASE)
    state = await client.get_session("sess-1")
    assert state.status_enum == "working"
    assert state.structured_output == {"reasoning": "thinking"}
    assert len(state.messages) == 1
    assert state.messages[0].message == "hi"
    await client.aclose()


@respx.mock
async def test_send_message_posts_to_message_endpoint():
    route = respx.post(f"{BASE}/sessions/sess-1/message").mock(return_value=httpx.Response(200, json=None))
    client = DevinClient("apk_user_test", BASE)
    await client.send_message("sess-1", "please continue")
    import json
    assert json.loads(route.calls[0].request.content) == {"message": "please continue"}
    await client.aclose()


@respx.mock
async def test_error_response_raises_devin_api_error():
    respx.get(f"{BASE}/sessions/missing").mock(return_value=httpx.Response(404, json={"detail": "not found"}))
    client = DevinClient("apk_user_test", BASE)
    with pytest.raises(DevinAPIError) as exc_info:
        await client.get_session("missing")
    assert exc_info.value.status_code == 404
    await client.aclose()


@respx.mock
async def test_transient_error_is_retried_then_succeeds():
    route = respx.get(f"{BASE}/sessions/sess-1").mock(
        side_effect=[
            httpx.Response(500, json={"detail": "boom"}),
            httpx.Response(200, json={"session_id": "sess-1", "status": "finished", "status_enum": "finished"}),
        ]
    )
    client = DevinClient("apk_user_test", BASE)
    with patch("civilization_os.core.devin_client.asyncio.sleep", return_value=None):
        state = await client.get_session("sess-1")
    assert state.status_enum == "finished"
    assert route.call_count == 2
    await client.aclose()


@respx.mock
async def test_wait_for_update_polls_until_structured_output_appears():
    respx.get(f"{BASE}/sessions/sess-1").mock(
        side_effect=[
            httpx.Response(200, json={"session_id": "sess-1", "status": "running", "status_enum": "working"}),
            httpx.Response(200, json={"session_id": "sess-1", "status": "running", "status_enum": "working"}),
            httpx.Response(200, json={"session_id": "sess-1", "status": "finished", "status_enum": "finished", "structured_output": {"reasoning": "done"}}),
        ]
    )
    client = DevinClient("apk_user_test", BASE)
    with patch("civilization_os.core.devin_client.asyncio.sleep", return_value=None):
        state = await client.wait_for_update("sess-1", timeout=30, poll_interval=0.01)
    assert state.structured_output == {"reasoning": "done"}
    await client.aclose()


@respx.mock
async def test_wait_for_update_times_out_and_returns_last_known_state():
    respx.get(f"{BASE}/sessions/sess-1").mock(
        return_value=httpx.Response(200, json={"session_id": "sess-1", "status": "running", "status_enum": "working"})
    )
    client = DevinClient("apk_user_test", BASE)
    fake_time = {"t": 0.0}

    def fake_monotonic():
        fake_time["t"] += 100  # jump straight past the deadline after first check
        return fake_time["t"]

    with patch("civilization_os.core.devin_client.time.monotonic", side_effect=fake_monotonic), \
         patch("civilization_os.core.devin_client.asyncio.sleep", return_value=None):
        state = await client.wait_for_update("sess-1", timeout=1.0, poll_interval=0.01)
    assert state.status_enum == "working"
    assert state.structured_output is None
    await client.aclose()


def test_real_client_requires_api_key():
    with pytest.raises(ValueError):
        DevinClient("", BASE)
