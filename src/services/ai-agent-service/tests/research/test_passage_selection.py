"""Source passages stay literal, bounded, and focused on the requested facets."""

import pytest

from agent_core.research.passages import QuestionPage, select_question_passages


SPACER = ("Documentation has a separate glossary and installation index. The project maintains release notes and "
          "archived editions for historical reference. Readers can use the navigation menu to find examples.\n\n") * 6
MCP_QUESTION = (
    "Claude Code’da proje kapsamındaki MCP sunucusu ayarı ekip arkadaşlarıyla nasıl paylaşılır? "
    "Resmî Claude Code belgelerine dayanarak açıkla."
)
FEATURE_QUESTION = (
    "Claude Code’da CLAUDE.md, Skills, hooks ve MCP hangi ayrı görevleri üstlenir? "
    "Her biri için ne zaman tercih edileceğini resmî Claude Code belgelerine dayanarak karşılaştır."
)
ONION_QUESTION = (
    "Bu yazıdaki .NET Onion Architecture yaklaşımında Domain, Application ve Infrastructure arasındaki bağımlılık "
    "yönünü açıkla. EF Core kullanan bir repository’nin arayüzü ve uygulaması hangi katmanlarda yer alır ve çalışma "
    "zamanında nasıl bağlanır? Microsoft’un mimari rehberiyle karşılaştır."
)
PERMISSIONS_QUESTION = (
    "Bu yazıdaki Claude Code Plan Mode ile Accept Edits modlarını dosya düzenleme izinleri açısından karşılaştır. "
    "Her modda Claude kaynak dosyalarını düzenleyebilir mi? Resmî Claude Code izin belgelerine dayan."
)


@pytest.mark.parametrize(("question", "title", "overview", "sections", "cues"), [
    (MCP_QUESTION, "Claude Code context", "Claude Code MCP server configuration reference.",
     ["Project scope\nTeam members share a project-scoped MCP server by placing .mcp.json at the repository root "
      "and committing the configuration to version control."],
     [".mcp.json", "repository root", "Team members share", "version control"]),
    (FEATURE_QUESTION, "Claude Code context", "Claude Code provides CLAUDE.md, Skills, hooks and MCP documentation.",
     ["Combine features\nUse CLAUDE.md for always-on instructions, skills for knowledge loaded on demand, "
      "hooks for event automation, and MCP for external tool connections."],
     ["always-on", "on demand", "event automation", "external tool connections"]),
    (ONION_QUESTION, ".NET Onion Architecture", "Domain, Application and Infrastructure are the layers in this architecture.",
     ["Dependency direction\nCompile-time dependencies point inward toward the Application Core and domain policy.",
      "Persistence and composition\nThe repository interface belongs in Application Core; Infrastructure provides "
      "the EF Core implementation. Dependency injection connects them at the composition root at runtime."],
     ["point inward", "repository interface", "EF Core implementation", "composition root"]),
    (PERMISSIONS_QUESTION, "Claude Code Mods", "Plan Mode and Accept Edits are listed among the available permission modes.",
     ["plan\nThe assistant can read source files and prepare a proposal, but cannot edit files.",
      "acceptEdits\nThe assistant automatically accepts file edits in the working directory and additional directories."],
     ["cannot edit files", "automatically accepts file edits", "working directory", "additional directories"]),
], ids=["shared-project-settings", "four-feature-roles", "dependency-and-composition", "permission-modes"])
def test_relevant_sections_win_over_mentions_and_keep_their_contiguous_offsets(question, title, overview, sections, cues):
    text = overview + "\n\n" + SPACER + ("\n\n" + SPACER).join(sections)
    passages = select_question_passages(question, title, [QuestionPage("docs", text, 0)])

    assert passages
    assert all(passage.text == text[passage.start:passage.end] for passage in passages)
    assert all(passage.source_id == "docs" for passage in passages)
    assert all(any(cue in passage.text for passage in passages) for cue in cues)
    assert overview not in passages[0].text
    assert sum(len(passage.text) for passage in passages) <= 2400
    assert len(passages) <= 5
    ordered = sorted(passages, key=lambda passage: passage.start)
    assert all(left.end <= right.start for left, right in zip(ordered, ordered[1:]))


def test_passages_prioritize_answer_context_and_respect_explicit_proof_bounds():
    topic = "How do project teams share MCP configuration?"
    vague = QuestionPage("overview", "The project offers MCP configuration reference materials for teams.", 0)
    specific = QuestionPage("docs", "Project scope\nShare the MCP configuration by committing the project settings file.\n" + SPACER, 0)

    [passage] = select_question_passages(topic, "MCP guide", [vague, specific], max_passages=1, max_total_chars=250)

    assert passage.source_id == "docs"
    assert "committing the project settings file" in passage.text
    assert len(passage.text) <= 250


def test_explicit_project_scope_prefers_its_configuration_artifact_over_adjacent_scope_settings():
    local = ("Local scope\nThe local MCP server configuration is automatically loaded for the current project. "
             "The project also has team settings. You can commit the shared settings file at .claude/settings.json.")
    project = ("Project scope\nStore the server configuration in .mcp.json at the root. "
               "Commit this file so other collaborators receive it.")
    text = f"{local}\n\n{SPACER}\n\n{project}"

    [passage] = select_question_passages(MCP_QUESTION, "Claude Code context", [QuestionPage("docs", text, 0)],
        max_passages=1, max_total_chars=270)

    assert "Project scope" in passage.text and ".mcp.json" in passage.text
    assert ".claude/settings.json" not in passage.text
