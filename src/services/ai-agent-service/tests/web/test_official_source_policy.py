"""First-party discovery is scoped to the user's requested source authority."""

import pytest

from agent_core.web.source_policy import official_docs_for_query, official_documentation_urls


@pytest.mark.parametrize(("question", "domain", "path"), [
    ("Claude Code’da proje kapsamındaki MCP sunucusu ayarı ekip arkadaşlarıyla nasıl paylaşılır? "
     "Resmî Claude Code belgelerine dayanarak açıkla.", "code.claude.com", "/docs/en/mcp"),
    ("Claude Code’da CLAUDE.md, Skills, hooks ve MCP hangi ayrı görevleri üstlenir? "
     "Her biri için ne zaman tercih edileceğini resmî Claude Code belgelerine dayanarak karşılaştır.",
     "code.claude.com", "/docs/en/features-overview"),
    ("Bu yazıdaki Claude Code Plan Mode ile Accept Edits modlarını dosya düzenleme izinleri açısından karşılaştır. "
     "Her modda Claude kaynak dosyalarını düzenleyebilir mi? Resmî Claude Code izin belgelerine dayan.",
     "code.claude.com", "/docs/en/permissions"),
    ("Bu yazıdaki .NET Onion Architecture yaklaşımını açıkla. EF Core repository arayüzü nasıl bağlanır? "
     "Microsoft’un mimari rehberiyle karşılaştır.", "learn.microsoft.com",
     "/en-us/dotnet/architecture/modern-web-apps-azure/common-web-application-architectures"),
], ids=["scoped-mcp", "four-feature-roles", "permission-modes", "microsoft-architecture"])
def test_explicit_official_guidance_has_a_bounded_product_topic_locator(question, domain, path):
    scope = official_docs_for_query(question)
    urls = official_documentation_urls(question)

    assert scope is not None and scope.allowed_domains == (domain,)
    assert urls[0] == f"https://{domain}{path}"
    if domain == "learn.microsoft.com":
        assert len(urls) == 2 and urls[1].endswith("infrastructure-persistence-layer-implementation-entity-framework-core")
    else:
        assert len(urls) == 1
    assert all(scope.admits_url(url) for url in urls)


def test_product_scope_distinguishes_first_party_code_docs_from_the_separate_api_documentation():
    scope = official_docs_for_query("Use official Claude Code documentation to explain MCP.")
    assert scope is not None
    assert scope.admits_url("https://code.claude.com/docs/en/mcp#project-scope")
    assert not scope.admits_url("https://platform.claude.com/docs/en/agents-and-tools/mcp-connector")
    assert not scope.admits_url("https://code.claude.com/blog/mcp")
    assert not scope.admits_url("https://docs.example.org/docs/en/mcp")
    assert not scope.admits_url("http://code.claude.com/docs/en/mcp")


@pytest.mark.parametrize("question", [
    "Does a controlled independent study measure the productivity impact of Claude Code Mods?",
    "Claude Code Mods için resmî belgelerden ve bağımsız, kontrollü çalışmalardan kanıt getir.",
    "How does Claude Code share an MCP configuration among users?",
    "Use the official PostgreSQL documentation to explain materialized views.",
])
def test_independent_general_and_unknown_questions_do_not_get_vendor_only_candidates(question):
    assert official_docs_for_query(question) is None
    assert official_documentation_urls(question) == ()
