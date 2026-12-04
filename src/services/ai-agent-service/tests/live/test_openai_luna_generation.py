"""Opt-in smoke test for the official GPT-6 Luna production adapter."""

import asyncio
import os

import pytest

from agent_core.adapters import LlmProviderSettings, OpenAiModelProvider
from agent_core.adapters.config import DEFAULT_LLM_BASE_URL, DEFAULT_OPENAI_MODEL
from agent_core.ports import ModelRequest
from env_file import load_env_file

pytestmark = pytest.mark.skipif(os.environ.get("AGENT_RUN_PAID_TESTS") != "1", reason="paid OpenAI call")


def test_openai_luna_stream_reports_billable_usage():
    load_env_file()

    async def run():
        settings = LlmProviderSettings.from_env()
        if (
            settings.base_url != DEFAULT_LLM_BASE_URL
            or settings.model != DEFAULT_OPENAI_MODEL
            or settings.api_mode != "responses"
        ):
            pytest.fail("Use the official OpenAI URL and GPT-6 Luna Responses configuration for this smoke test.")
        provider = OpenAiModelProvider(settings)
        try:
            return await provider.complete(ModelRequest(
                system="Reply using exactly the requested word.",
                prompt="OK",
                max_output_tokens=128,
            ))
        finally:
            await provider.aclose()

    result = asyncio.run(run())
    assert result.text.strip() == "OK"
    assert result.model_name and result.model_name.startswith(DEFAULT_OPENAI_MODEL)
    assert result.usage.prompt_tokens > 0
    assert result.usage.completion_tokens > 0
    assert not result.usage_estimated
