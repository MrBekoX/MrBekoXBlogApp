"""Optional production research tools, bound to each run's own budget.

An absent provider or endpoint means research is unavailable. Configuration
never performs a request or substitutes an ungrounded model completion.
"""

from __future__ import annotations

from collections.abc import Mapping
from urllib.parse import urlsplit

from ..adapters.config import DEFAULT_LLM_BASE_URL
from ..budget.guard import BudgetGuard
from ..errors import AgentErrorCode, PortError
from .openai_search import OpenAiWebSearchProvider
from .search import HttpWebSearchProvider
from .settings import WebToolSettings
from .ssrf import UrlGuard
from .tools import WebTools, build_web_tools


def research_tools_from_env(environ: Mapping[str, str]) -> WebTools | None:
    mode = environ.get("AGENT_WEB_SEARCH_PROVIDER", "").strip().lower()
    endpoint = environ.get("AGENT_WEB_SEARCH_URL", "").strip()
    generic_key = environ.get("AGENT_WEB_SEARCH_API_KEY", "").strip()
    settings = WebToolSettings(environment="production")
    if mode:
        if mode != "openai":
            raise PortError(AgentErrorCode.CONFIG_ERROR, "AGENT_WEB_SEARCH_PROVIDER must be openai or unset",
                            port="research_configuration")
        if endpoint or generic_key:
            raise PortError(AgentErrorCode.CONFIG_ERROR, "OpenAI web search cannot use generic search URL or credentials",
                            port="research_configuration")
        llm_base = environ.get("AGENT_LLM_BASE_URL", "").strip().rstrip("/")
        if llm_base and llm_base != DEFAULT_LLM_BASE_URL:
            raise PortError(AgentErrorCode.CONFIG_ERROR, "OpenAI web search requires the official AGENT_LLM_BASE_URL",
                            port="research_configuration")
        key = environ.get("AGENT_LLM_API_KEY", "").strip()
        if not key or any(not 0x21 <= ord(char) <= 0x7E for char in key):
            raise PortError(AgentErrorCode.CONFIG_ERROR, "OpenAI web search requires a valid AGENT_LLM_API_KEY",
                            port="research_configuration")

        def bind_openai(guard: BudgetGuard) -> dict[str, object]:
            return build_web_tools(guard, settings, search_provider=OpenAiWebSearchProvider(key, settings, guard))

        return bind_openai
    if not endpoint:
        return None
    try:
        parsed = urlsplit(endpoint)
        valid = (
            parsed.scheme == "https" and bool(parsed.hostname)
            and parsed.username is None and parsed.password is None
            and not parsed.query and not parsed.fragment
            and parsed.port in (None, 443)
        )
    except ValueError:
        valid = False
    if not valid:
        raise PortError(
            AgentErrorCode.CONFIG_ERROR,
            "AGENT_WEB_SEARCH_URL must be an HTTPS endpoint without credentials, query or fragment",
            port="research_configuration",
        )
    # Credentials are read only by the search adapter, for this endpoint. The
    # source reader never receives them. UrlGuard also checks resolved addresses.
    provider = HttpWebSearchProvider(
        endpoint, settings, UrlGuard.from_settings(settings),
        api_key_env="AGENT_WEB_SEARCH_API_KEY" if generic_key else None,
    )

    def bind(guard: BudgetGuard) -> dict[str, object]:
        return build_web_tools(guard, settings, search_provider=provider)

    return bind
