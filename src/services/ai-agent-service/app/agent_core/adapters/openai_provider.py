"""Streaming text generation over OpenAI Responses or compatible Chat Completions.

Both protocols share the bounded SSE transport, cancellation and batched deltas.
Responses uses documented terminal events and reported usage. Chat Completions
uses stop and DONE markers, and can estimate usage for compatible endpoints
that omit token counts.
"""

from __future__ import annotations

import asyncio
import json
import math
import time
from contextlib import suppress
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from ..errors import AgentErrorCode, PortError
from ..budget.guard import estimate_model_input_tokens
from ..ports import CancellationToken, ModelRequest, ModelResponse, ModelUsage
from ..readiness.observe import note_first_token
from ..readiness.resilience import CircuitBreaker
from ..readiness.security import assert_configured_egress
from .config import DEFAULT_LLM_BASE_URL, LlmProviderSettings
from ..telemetry import set_span_attributes, trace_operation

__all__ = ["OpenAiModelProvider"]

#: Varsayılan delta birleştirme penceresi (saniye): token-başına bildirim yerine
#: zaman bazlı kaba birleştirme (streaming sözleşmesi: ~0.4 sn).
DEFAULT_DELTA_FLUSH_INTERVAL_SECONDS = 0.4

#: A missing usage chunk is replaced with a marked estimate from the actual
#: system/prompt/output text after a complete stream has been established.
_ZERO_USAGE = ModelUsage(prompt_tokens=0, completion_tokens=0)
MAX_STREAM_BYTES = 4 * 1024 * 1024
MAX_EVENT_BYTES = 256 * 1024
_MIN_RESPONSES_OUTPUT_TOKENS = 16
_MAX_ERROR_BYTES = 8192
_OPENAI_BILLING_LIMITS = frozenset({
    "insufficient_quota",
    "billing_hard_limit_reached",
    "credit_balance_exhausted",
    "organization_usage_limit_exceeded",
    "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "api_key_spend_limit_exceeded",
})


@dataclass(frozen=True)
class _Completed:
    model_name: str
    usage: ModelUsage
    text: str | None = None


def _stream_error(message: str) -> PortError:
    # Provider bodies may contain private prompts or credentials. Never copy
    # untrusted error messages, JSON fragments, or request URLs into failures.
    return PortError(AgentErrorCode.PROVIDER_ERROR, message, port="OpenAiModelProvider",
                     retryable=False, usage_uncertain=True)


async def _sse_events(response: httpx.Response):
    """Read bounded UTF-8 SSE events, including multi-line data fields."""
    pending = bytearray()
    data_lines: list[bytes] = []
    total = event_bytes = 0
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        if total > MAX_STREAM_BYTES:
            raise _stream_error("Provider stream exceeds the response size limit")
        pending.extend(chunk)
        while b"\n" in pending:
            line, _, rest = pending.partition(b"\n")
            pending = bytearray(rest)
            line = line.removesuffix(b"\r")
            event_bytes += len(line)
            if event_bytes > MAX_EVENT_BYTES:
                raise _stream_error("Provider SSE event exceeds the size limit")
            if not line:
                if data_lines:
                    try:
                        yield b"\n".join(data_lines).decode("utf-8")
                    except UnicodeError:
                        raise _stream_error("Provider stream is not valid UTF-8") from None
                    data_lines.clear()
                event_bytes = 0
            elif line.startswith(b"data:"):
                data_lines.append(bytes(line[5:]).removeprefix(b" "))
        if len(pending) + event_bytes > MAX_EVENT_BYTES:
            raise _stream_error("Provider SSE event exceeds the size limit")
    if pending or data_lines:
        raise _stream_error("Provider stream ended inside an SSE event")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _retry_after_seconds(response: httpx.Response) -> float:
    raw = response.headers.get("Retry-After")
    if raw:
        try:
            seconds = float(raw)
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(raw)
                # Obsolete asctime HTTP-dates omit the zone and still denote UTC.
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                seconds = (retry_at - _utcnow()).total_seconds()
            except (ValueError, OverflowError):
                return 0.0
        if math.isfinite(seconds):
            return max(0.0, seconds)
        if seconds == math.inf and raw.strip().isascii() and raw.strip().isdigit():
            return math.inf
    return 0.0


async def _openai_error_labels(response: httpx.Response) -> set[str]:
    body = bytearray()
    try:
        async for chunk in response.aiter_bytes(chunk_size=_MAX_ERROR_BYTES):
            if len(body) + len(chunk) > _MAX_ERROR_BYTES:
                return set()
            body.extend(chunk)
        decoded = json.loads(body)
    except (ValueError, RecursionError, httpx.HTTPError):
        return set()
    error = decoded.get("error") if isinstance(decoded, dict) else None
    if not isinstance(error, dict):
        return set()
    return {label for label in (error.get("type"), error.get("code")) if isinstance(label, str)}


async def _provider_status_error(response: httpx.Response, *, official_openai: bool) -> PortError:
    status = response.status_code
    message = f"Provider returned HTTP {status}"
    retryable = status == 429 or status >= 500
    uncertain = False
    delay = None
    if official_openai:
        labels = await _openai_error_labels(response) if status in {429, 503} else set()
        if status == 429 and labels & _OPENAI_BILLING_LIMITS:
            message = "OpenAI quota or spend limit reached"
            retryable = False
        elif status == 429 or (status == 503 and labels & {"server_is_overloaded", "slow_down"}):
            retryable = True
            delay = _retry_after_seconds(response)
        elif status >= 500:
            # A gateway or server failure can arrive after generation was accepted.
            retryable = False
            uncertain = True
    return PortError(AgentErrorCode.PROVIDER_ERROR, message, port="OpenAiModelProvider",
                     retryable=retryable, usage_uncertain=uncertain, retry_after_seconds=delay)


class OpenAiModelProvider:
    """Streaming model port for OpenAI Responses and Chat Completions."""

    def __init__(
        self,
        settings: LlmProviderSettings,
        *,
        client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] | None = None,
        delta_flush_interval: float = DEFAULT_DELTA_FLUSH_INTERVAL_SECONDS,
    ) -> None:
        self._settings = settings
        self._client = client
        self._owns_client = client is None
        self._clock = clock or time.monotonic
        self._delta_flush_interval = delta_flush_interval
        self._breaker = CircuitBreaker()

    async def aclose(self) -> None:
        """Kendi kurduğu istemciyi kapatır; enjekte edilen istemciye dokunmaz."""
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    # ------------------------------------------------------------------ port

    async def complete(
        self, request: ModelRequest, *, cancel: CancellationToken | None = None
    ) -> ModelResponse:
        """Tamamlanmış yanıt; akış yolu deltasız yürütülür (tek kod yolu)."""

        async def _noop(_chunk: str) -> None:
            return None

        return await self.stream_complete(request, cancel=cancel, on_delta=_noop)

    async def stream_complete(
        self,
        request: ModelRequest,
        *,
        cancel: CancellationToken | None = None,
        on_delta: Callable[[str], Awaitable[None]],
    ) -> ModelResponse:
        with trace_operation("chat", kind="client", attributes={
            "gen_ai.provider.name": "openai_compatible", "gen_ai.request.model": self._settings.model,
        }) as span:
            self._breaker.raise_if_open()
            try:
                response = await self._stream_complete(request, cancel=cancel, on_delta=on_delta)
            except PortError as error:
                if error.code in {AgentErrorCode.PROVIDER_ERROR, AgentErrorCode.TIMEOUT}:
                    self._breaker.record_failure()
                raise
            self._breaker.record_success()
            set_span_attributes(span, {
                "gen_ai.usage.input_tokens": response.usage.prompt_tokens,
                "gen_ai.usage.output_tokens": response.usage.completion_tokens,
                "blogapp.usage.basis": "estimated" if response.usage_estimated else "reported",
            })
            return response

    async def _stream_complete(
        self,
        request: ModelRequest,
        *,
        cancel: CancellationToken | None = None,
        on_delta: Callable[[str], Awaitable[None]],
    ) -> ModelResponse:
        """SSE akışını okur; birleştirilmiş chunk'ları ``on_delta`` ile bildirir.

        Raises:
            PortError: Cancellation, timeout, or a classified HTTP/stream failure.
        """
        if cancel is not None:
            cancel.raise_if_cancelled()
        pending = asyncio.create_task(self._read_stream(request, cancel=cancel, on_delta=on_delta))
        try:
            # A read timeout alone is reset by keepalives. Bound the whole
            # request and observe cancellation even when no content arrives.
            async with asyncio.timeout(self._settings.request_timeout_seconds):
                while not pending.done():
                    await asyncio.wait({pending}, timeout=0.1)
                    if cancel is not None:
                        cancel.raise_if_cancelled()
                return await pending
        except TimeoutError:
            raise PortError(AgentErrorCode.TIMEOUT, "Provider request timed out",
                            port="OpenAiModelProvider", retryable=False, usage_uncertain=True) from None
        finally:
            if not pending.done():
                pending.cancel()
            with suppress(asyncio.CancelledError):
                await asyncio.gather(pending, return_exceptions=True)

    async def _read_stream(
        self, request: ModelRequest, *, cancel: CancellationToken | None,
        on_delta: Callable[[str], Awaitable[None]],
    ) -> ModelResponse:

        body = self._build_body(request)
        responses = self._settings.api_mode == "responses"
        endpoint = "responses" if responses else "chat/completions"
        base_url = self._settings.base_url.rstrip("/")
        assert_configured_egress(base_url)
        started = time.monotonic()
        saw_token = False
        official_openai = base_url == DEFAULT_LLM_BASE_URL
        headers = {
            "Authorization": f"Bearer {self._settings.api_key}",
            "Content-Type": "application/json",
        }
        timeout = httpx.Timeout(
            connect=self._settings.connect_timeout_seconds,
            read=self._settings.request_timeout_seconds,
            write=self._settings.request_timeout_seconds,
            pool=self._settings.connect_timeout_seconds,
        )

        pieces: list[str] = []
        buffer: list[str] = []
        last_flush = self._clock()
        completion: _Completed | None = None
        headers_received = False

        try:
            client = self._ensure_client()
            async with client.stream(
                "POST",
                f"{base_url}/{endpoint}",
                json=body,
                headers=headers,
                timeout=timeout,
            ) as response:
                headers_received = True
                if not 200 <= response.status_code < 300:
                    raise await _provider_status_error(response, official_openai=official_openai)
                if response.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "text/event-stream":
                    raise _stream_error("Provider did not return an SSE response")
                events = _responses_events(response) if responses else self._chat_events(response)
                async for event in events:
                    if cancel is not None:
                        cancel.raise_if_cancelled()
                    if isinstance(event, _Completed):
                        completion = event
                        continue
                    if event:
                        if not saw_token:
                            note_first_token(max(0.0, time.monotonic() - started))
                            saw_token = True
                        pieces.append(event)
                        buffer.append(event)
                        now = self._clock()
                        if (now - last_flush) >= self._delta_flush_interval:
                            await on_delta("".join(buffer))
                            buffer.clear()
                            last_flush = now
        except httpx.HTTPError as error:
            timeout_error = isinstance(error, httpx.TimeoutException)
            pre_send = not headers_received and isinstance(
                error, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
            )
            retryable = pre_send if official_openai else not pieces
            raise PortError(
                AgentErrorCode.TIMEOUT if timeout_error else AgentErrorCode.PROVIDER_ERROR,
                "Provider request timed out" if timeout_error else "Provider transport request failed",
                port="OpenAiModelProvider",
                retryable=retryable,
                usage_uncertain=not (official_openai and pre_send),
                retry_after_seconds=0.0 if official_openai and retryable else None,
            ) from None

        if completion is None:
            raise _stream_error("Provider stream ended before completion")
        text = "".join(pieces)
        if completion.text is not None and completion.text != text:
            raise _stream_error("Provider completion does not match its streamed text")
        if not text.strip():
            raise _stream_error("Provider returned an empty completion")
        if buffer:
            await on_delta("".join(buffer))
            buffer.clear()

        usage = completion.usage
        estimated = not responses and usage.total_tokens == 0
        if estimated:
            usage = ModelUsage(prompt_tokens=estimate_model_input_tokens(request),
                               completion_tokens=len(text.encode("utf-8")))
        return ModelResponse(
            text=text,
            model_name=completion.model_name,
            usage=usage,
            usage_estimated=estimated,
            finished_at=_utcnow(),
        )

    # -------------------------------------------------------------- iç adımlar

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient()
        return self._client

    async def _chat_events(self, response: httpx.Response) -> AsyncIterator[str | _Completed]:
        usage = _ZERO_USAGE
        model_name = self._settings.model
        finished = False
        async for data in _sse_events(response):
            if data.strip() == "[DONE]":
                if not finished:
                    raise _stream_error("Provider stream ended before a complete stop event")
                yield _Completed(model_name, usage)
                return
            chunk = _decode_event(data)
            model_name = str(chunk.get("model") or model_name)
            chunk_usage = _extract_usage(chunk)
            if chunk_usage is not None:
                usage = chunk_usage
            choices = chunk.get("choices")
            if not isinstance(choices, list) or len(choices) > 1:
                raise _stream_error("Provider returned an invalid choice collection")
            if choices:
                choice = choices[0]
                if not isinstance(choice, dict) or not isinstance(choice.get("delta"), dict):
                    raise _stream_error("Provider returned an invalid choice")
                reason = choice.get("finish_reason")
                if reason is not None:
                    if finished or reason != "stop":
                        raise _stream_error("Provider completion was truncated, filtered, or unsupported")
                    finished = True
                elif finished:
                    raise _stream_error("Provider returned content after completion")
            yield _extract_delta_text(chunk)

    def _build_body(self, request: ModelRequest) -> dict[str, Any]:
        if self._settings.api_mode == "responses":
            return self._build_responses_body(request)
        messages: list[dict[str, str]] = []
        if request.system:
            messages.append({"role": "system", "content": request.system})
        messages.append({"role": "user", "content": request.prompt})
        body: dict[str, Any] = {
            "model": self._settings.model,
            "messages": messages,
            "stream": True,
        }
        if self._settings.include_stream_usage:
            body["stream_options"] = {"include_usage": True}
        if request.max_output_tokens is not None:
            body[self._settings.output_token_parameter] = request.max_output_tokens
        if self._settings.reasoning_effort is not None:
            body["reasoning_effort"] = self._settings.reasoning_effort
        if request.temperature is not None and self._settings.reasoning_effort in {None, "none"}:
            if not self._settings.supports_temperature:
                raise PortError(
                    AgentErrorCode.CONFIG_ERROR,
                    "The configured provider/model does not support temperature.",
                    port="OpenAiModelProvider",
                )
            body["temperature"] = request.temperature
        return body

    def _build_responses_body(self, request: ModelRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._settings.model,
            "input": request.prompt,
            "stream": True,
            "store": False,
        }
        if request.system:
            body["instructions"] = request.system
        if request.max_output_tokens is not None:
            if request.max_output_tokens < _MIN_RESPONSES_OUTPUT_TOKENS:
                raise PortError(
                    AgentErrorCode.BUDGET_EXHAUSTED,
                    "The remaining output budget is below the Responses API minimum.",
                    port="OpenAiModelProvider",
                )
            body["max_output_tokens"] = request.max_output_tokens
        if self._settings.reasoning_effort is not None:
            body["reasoning"] = {"effort": self._settings.reasoning_effort}
        if (
            request.temperature is not None
            and self._settings.reasoning_effort == "none"
            and self._settings.supports_temperature
        ):
            body["temperature"] = request.temperature
        return body


def _decode_event(data: str) -> dict[str, Any]:
    try:
        event = json.loads(data)
    except ValueError:
        raise _stream_error("Provider stream contains invalid JSON") from None
    if not isinstance(event, dict) or "error" in event:
        raise _stream_error("Provider returned an invalid or failed stream event")
    return event


async def _responses_events(response: httpx.Response) -> AsyncIterator[str | _Completed]:
    async for data in _sse_events(response):
        event = _decode_event(data)
        kind = event.get("type")
        if not isinstance(kind, str):
            raise _stream_error("Provider returned an untyped Responses event")
        if kind in {"error", "response.failed", "response.incomplete"} or kind.startswith("response.refusal."):
            raise _stream_error("Provider response failed, was incomplete, or was refused")
        if kind == "response.output_text.delta":
            piece = event.get("delta")
            if not isinstance(piece, str):
                raise _stream_error("Provider returned a nontext content delta")
            yield piece
        elif kind == "response.completed":
            yield _completed_response(event.get("response"))
            return


def _completed_response(response: Any) -> _Completed:
    if not isinstance(response, dict) or response.get("status") != "completed":
        raise _stream_error("Provider returned an invalid Responses terminal state")
    model_name = response.get("model")
    output = response.get("output")
    if not isinstance(model_name, str) or not model_name or not isinstance(output, list):
        raise _stream_error("Provider returned invalid Responses metadata")

    text_parts: list[str] = []
    for item in output:
        if not isinstance(item, dict):
            raise _stream_error("Provider returned an invalid output item")
        if item.get("type") == "reasoning":
            continue
        content = item.get("content")
        if item.get("type") != "message" or item.get("role") != "assistant" or not isinstance(content, list):
            raise _stream_error("Provider returned an unsupported output item")
        for part in content:
            if not isinstance(part, dict) or part.get("type") != "output_text" or not isinstance(part.get("text"), str):
                raise _stream_error("Provider returned an unsupported content part")
            text_parts.append(part["text"])

    usage = _extract_usage(response, input_key="input_tokens", output_key="output_tokens")
    if usage is None or usage.total_tokens == 0:
        raise _stream_error("Provider did not report Responses token usage")
    return _Completed(model_name, usage, "".join(text_parts))


def _extract_delta_text(chunk: dict[str, Any]) -> str:
    """Chat completions chunk'ındaki content delta metnini döndürür (yoksa boş)."""

    choices = chunk.get("choices") or []
    if not choices:
        return ""
    delta = choices[0].get("delta") or {}
    if delta.get("tool_calls") or delta.get("function_call") or delta.get("refusal"):
        raise _stream_error("Provider returned an unsupported tool call or refusal")
    content = delta.get("content")
    if content is not None and not isinstance(content, str):
        raise _stream_error("Provider returned a nontext content delta")
    return content if isinstance(content, str) else ""


def _extract_usage(
    chunk: dict[str, Any], *, input_key: str = "prompt_tokens", output_key: str = "completion_tokens",
) -> ModelUsage | None:
    """Kullanım chunk'ını (``include_usage``) ``ModelUsage``'a çevirir; yoksa ``None``."""

    usage = chunk.get("usage")
    if not isinstance(usage, dict):
        if usage is None:
            return None
        raise _stream_error("Provider returned invalid usage")
    if any(type(usage.get(key)) is not int or usage[key] < 0 for key in (input_key, output_key)):
        raise _stream_error("Provider returned invalid token counts")
    return ModelUsage(
        prompt_tokens=usage[input_key],
        completion_tokens=usage[output_key],
    )
