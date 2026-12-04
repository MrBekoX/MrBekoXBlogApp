"""Offline HTTP contract for the Responses API."""

import asyncio
import json
from datetime import datetime, timezone

import httpx
import pytest

from agent_core.adapters import LlmProviderSettings, OpenAiModelProvider
from agent_core.adapters import openai_provider
from agent_core.errors import AgentErrorCode, PortError
from agent_core.ports import ModelRequest


def completed(text="A grounded answer.", *, usage=None, item_type="message", status="completed"):
    return {
        "type": "response.completed",
        "response": {
            "status": status,
            "model": "configured-model-snapshot",
            "output": [
                {"type": "reasoning"},
                {"type": item_type, "role": "assistant", "content": [{"type": "output_text", "text": text}]},
            ],
            "usage": {"input_tokens": 42, "output_tokens": 25} if usage is None else usage,
        },
    }


def delta(text="A grounded answer."):
    return {"type": "response.output_text.delta", "delta": text}


def call_provider(*events, env=None, max_output_tokens=250):
    async def run():
        sent, streamed = [], []

        def handle(request):
            if max_output_tokens < 16:
                pytest.fail("A Responses call below the API minimum must not reach the transport")
            sent.append((request.url.path, json.loads(request.content), request.headers["authorization"]))
            body = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)
            return httpx.Response(200, text=body, headers={"Content-Type": "text/event-stream"})

        async def on_delta(piece):
            streamed.append(piece)

        settings = LlmProviderSettings.from_env({
            "AGENT_LLM_API_KEY": "test-only",
            "AGENT_LLM_MODEL": "configured-model",
            "AGENT_LLM_API_MODE": "responses",
            **(env or {}),
        })
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            provider = OpenAiModelProvider(settings, client=client, delta_flush_interval=0)
            result = await provider.stream_complete(
                ModelRequest(prompt="Question", system="Policy", max_output_tokens=max_output_tokens, temperature=0),
                on_delta=on_delta,
            )
        return result, sent, streamed

    return asyncio.run(run())


def test_responses_uses_the_configured_model_privacy_settings_and_terminal_usage():
    result, sent, streamed = call_provider(delta("A grounded"), delta(" answer."), completed())
    assert sent == [("/v1/responses", {
        "model": "configured-model",
        "instructions": "Policy",
        "input": "Question",
        "max_output_tokens": 250,
        "stream": True,
        "store": False,
    }, "Bearer test-only")]
    assert streamed == ["A grounded", " answer."]
    assert result.text == "A grounded answer."
    assert result.model_name == "configured-model-snapshot"
    assert result.usage.prompt_tokens == 42
    assert result.usage.completion_tokens == 25
    assert not result.usage_estimated


def test_temperature_is_sent_only_when_reasoning_is_explicitly_disabled():
    _, sent, _ = call_provider(delta(), completed(), env={"AGENT_LLM_REASONING_EFFORT": "none"})
    assert sent[0][1]["reasoning"] == {"effort": "none"}
    assert sent[0][1]["temperature"] == 0


def test_openai_defaults_to_the_confirmed_luna_model_with_only_a_key():
    _, sent, _ = call_provider(delta(), completed(), env={"AGENT_LLM_API_MODE": "", "AGENT_LLM_MODEL": ""})
    assert sent[0][0] == "/v1/responses"
    assert sent[0][1]["model"] == "gpt-6-luna"
    assert sent[0][1]["reasoning"] == {"effort": "none"}


def test_a_compatible_endpoint_still_needs_its_own_model():
    with pytest.raises(PortError, match="AGENT_LLM_MODEL"):
        LlmProviderSettings.from_env({
            "AGENT_LLM_API_KEY": "test-only",
            "AGENT_LLM_BASE_URL": "https://other-provider.example/v1",
        })


def test_remaining_budget_below_the_responses_minimum_stops_before_http():
    with pytest.raises(PortError) as caught:
        call_provider(max_output_tokens=15)
    assert caught.value.code is AgentErrorCode.BUDGET_EXHAUSTED
    assert not caught.value.usage_uncertain


@pytest.mark.parametrize("events", [
    [delta()],
    [delta(123), completed()],
    [delta(), completed("Mismatch")],
    [delta(), completed(usage={})],
    [delta(), completed(usage={"input_tokens": 42, "output_tokens": True})],
    [delta(), completed(item_type="function_call")],
    [delta(), completed(status="incomplete")],
    [delta(), {"type": "response.failed", "response": {"error": {"message": "private provider text"}}}],
    [delta(), {"type": "response.incomplete"}],
    [{"type": "response.refusal.delta", "delta": "private provider text"}],
    [{"type": "error", "message": "private provider text"}],
])
def test_failed_incomplete_or_inconsistent_responses_are_not_success(events):
    with pytest.raises(PortError) as caught:
        call_provider(*events)
    assert caught.value.code is AgentErrorCode.PROVIDER_ERROR
    assert caught.value.usage_uncertain
    assert not caught.value.retryable
    assert "private provider text" not in str(caught.value)


def test_invalid_api_mode_is_rejected_before_http():
    with pytest.raises(PortError) as caught:
        call_provider(env={"AGENT_LLM_API_MODE": "invalid-secret-value"})
    assert caught.value.code is AgentErrorCode.CONFIG_ERROR
    assert "invalid-secret-value" not in str(caught.value)


@pytest.mark.parametrize(("status", "details", "retryable", "uncertain", "delay"), [
    (429, {"type": "insufficient_quota"}, False, False, None),
    (429, {"code": "project_spend_limit_exceeded"}, False, False, None),
    (429, {"code": "slow_down"}, True, False, 2.0),
    (503, {"code": "server_is_overloaded"}, True, False, 2.0),
    (503, {"code": "slow_down"}, True, False, 2.0),
    (503, {}, False, True, None),
    (504, {"code": "gateway_timeout"}, False, True, None),
])
def test_openai_http_failures_use_status_and_error_code(status, details, retryable, uncertain, delay):
    async def run():
        transport = httpx.MockTransport(lambda _: httpx.Response(
            status, json={"error": {"message": "private provider text", **details}}, headers={"Retry-After": "2"}
        ))
        async with httpx.AsyncClient(transport=transport) as client:
            provider = OpenAiModelProvider(LlmProviderSettings.from_env({"AGENT_LLM_API_KEY": "test"}), client=client)
            with pytest.raises(PortError) as caught:
                await provider.complete(ModelRequest(prompt="Question", max_output_tokens=128))
        error = caught.value
        assert error.retryable is retryable
        assert error.usage_uncertain is uncertain
        assert error.retry_after_seconds == delay
        assert "private provider text" not in str(error)

    asyncio.run(run())


@pytest.mark.parametrize("first_event", [{"type": "response.created"}, delta("Partial")])
@pytest.mark.parametrize("transport_error", [httpx.ReadError, httpx.ConnectError])
def test_openai_stream_read_failure_is_uncertain_and_never_retried(first_event, transport_error):
    class BrokenStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield f"data: {json.dumps(first_event)}\n\n".encode()
            raise transport_error("private transport details")

    async def run():
        transport = httpx.MockTransport(lambda _: httpx.Response(
            200, stream=BrokenStream(), headers={"Content-Type": "text/event-stream"}
        ))
        async with httpx.AsyncClient(transport=transport) as client:
            provider = OpenAiModelProvider(LlmProviderSettings.from_env({"AGENT_LLM_API_KEY": "test"}), client=client)
            with pytest.raises(PortError) as caught:
                await provider.complete(ModelRequest(prompt="Question", max_output_tokens=128))
        assert not caught.value.retryable
        assert caught.value.usage_uncertain
        assert "private transport details" not in str(caught.value)

    asyncio.run(run())


@pytest.mark.parametrize(("transport_error", "retryable"), [
    (httpx.ConnectError, True),
    (httpx.ReadError, False),
])
def test_openai_transport_retries_only_failures_proven_to_be_before_send(transport_error, retryable):
    def handle(request):
        raise transport_error("private transport details", request=request)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            provider = OpenAiModelProvider(LlmProviderSettings.from_env({"AGENT_LLM_API_KEY": "test"}), client=client)
            with pytest.raises(PortError) as caught:
                await provider.complete(ModelRequest(prompt="Question", max_output_tokens=128))
        assert caught.value.retryable is retryable
        assert caught.value.usage_uncertain is not retryable
        assert "private transport details" not in str(caught.value)

    asyncio.run(run())


@pytest.mark.parametrize(("header", "expected"), [
    ("Fri, 04 Dec 2026 00:00:03 GMT", 3.0),
    ("Fri Dec  4 00:00:03 2026", 3.0),
    pytest.param("9" * 320, float("inf"), id="delay-exceeding-float-range"),
    ("invalid", 0.0),
])
def test_retry_after_dates_and_large_delays_are_not_shortened(monkeypatch, header, expected):
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    monkeypatch.setattr(openai_provider, "_utcnow", lambda: now)
    assert openai_provider._retry_after_seconds(httpx.Response(429, headers={"Retry-After": header})) == expected
