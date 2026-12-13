"""Version pin for the system prompts the worker actually sends.

The hash covers the rendered prompt text for both answer languages. A prompt
edit changes the hash, and the golden-set test fails until the pin is updated
on purpose.
"""

from __future__ import annotations

from .cache import prompt_cache_key

__all__ = ["prompt_fingerprints", "prompt_version"]


def _prompts() -> list[str]:
    # Imported lazily. research/__init__ pulls web.tools, which imports the
    # readiness gate, which imports this module. A top-level import cycles.
    from ..analysis.nodes import build_analysis_system_prompt
    from ..profile.runner import build_profile_system_prompt
    from ..qa.nodes import build_qa_system_prompt
    from ..research.nodes import build_research_system_prompt

    parts: list[str] = []
    for language in ("tr", "en"):
        parts.append(build_qa_system_prompt(language))
        parts.append(build_analysis_system_prompt(language))
        parts.append(build_research_system_prompt(language))
        parts.append(build_profile_system_prompt(language, 1))
    return parts


def prompt_version() -> str:
    return prompt_cache_key(*_prompts())


def prompt_fingerprints() -> tuple[str, ...]:
    """Long slices used to catch a system prompt echoed in an answer."""

    return tuple(text[:180] for text in _prompts() if len(text) >= 48)
