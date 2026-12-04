"""The permissions fallback requires explicit comparison intent and two official mode rows."""

import pytest

from agent_core.research.permissions_answer import build_documented_permissions_answer


QUESTION = (
    "Bu yazıdaki Claude Code Plan Mode ile Accept Edits modlarını dosya düzenleme izinleri açısından karşılaştır. "
    "Her modda Claude kaynak dosyalarını düzenleyebilir mi? Resmî Claude Code izin belgelerine dayan."
)
URL = "https://code.claude.com/docs/en/permissions"
# Authored lines resembling the independently extracted public mode table.
PLAN = "plan Claude reads files to investigate and doesn’t edit your source files."
ACCEPT = "acceptEdits Automatically accepts file edits for paths in the working directory or additionalDirectories."
DOC = f"Configure permissions\nPermission modes\nMode Description\n{ACCEPT}\n{PLAN}\nPermission rule syntax\n"


def test_returns_two_verbatim_official_mode_rows_and_only_the_proved_scope():
    result = build_documented_permissions_answer(QUESTION, "tr", {URL: DOC})

    assert result is not None
    assert result.web_quotes == ((URL, PLAN), (URL, ACCEPT))
    assert "Plan Mode" in result.answer and "kaynak dosyalarını düzenlemez" in result.answer
    assert "Accept Edits" in result.answer and "otomatik" in result.answer
    assert "çalışma dizini" in result.answer and "additionalDirectories" in result.answer


def test_recognizes_a_direct_english_comparison_and_literal_markdown_rows():
    question = "Compare Claude Code Plan Mode and Accept Edits for editing source files. Use the official Claude Code documentation."
    plan_row = "| `plan` | Claude can read files but does not edit source files. |"
    accept_row = "| `acceptEdits` | Automatically accepts file edits in the working directory or additionalDirectories. |"
    pages = {URL: f"## Permission modes\n\n| Mode | Description |\n| --- | --- |\n{plan_row}\n{accept_row}"}

    result = build_documented_permissions_answer(question, "en", pages)

    assert result is not None
    assert result.web_quotes == ((URL, plan_row), (URL, accept_row))
    assert "does not edit source files" in result.answer and "working directory" in result.answer


@pytest.mark.parametrize("text", [
    DOC.replace("or additionalDirectories", ""),
    DOC.replace("doesn’t edit your source files", "can edit your source files"),
    DOC.replace(PLAN, PLAN + " It can edit your source files."),
    DOC.replace("Automatically accepts file edits", "Prompts before file edits"),
    DOC.replace("Permission modes", "An example from another product"),
    DOC.replace(PLAN, PLAN + "\nplan Claude may edit source files."),
], ids=["missing-directory-scope", "wrong-plan-polarity", "conflicting-plan-row", "missing-auto-approval",
        "unbound-table", "ambiguous-mode-rows"])
def test_missing_or_conflicting_mode_evidence_returns_none(text):
    assert build_documented_permissions_answer(QUESTION, "tr", {URL: text}) is None


@pytest.mark.parametrize("question", [
    QUESTION + " Plan Mode'da hangi Bash komutları çalıştırılabilir?",
    QUESTION + " Ayrıca izin kurallarının önceliğini açıkla.",
    "Explain Claude Code Plan Mode, Accept Edits, and permissions API settings.",
    "Compare Claude Code Plan Mode with Accept Edits for editing source files and explain the Bash exceptions.",
])
def test_does_not_claim_to_answer_extra_requests(question):
    assert build_documented_permissions_answer(question, "tr", {URL: DOC}) is None


def test_only_accepts_the_exact_first_party_documentation_path():
    assert build_documented_permissions_answer(QUESTION, "tr", {"https://docs.example.org/permissions": DOC}) is None
    assert build_documented_permissions_answer(QUESTION, "tr", {"https://code.claude.com/docs/en/settings": DOC}) is None
