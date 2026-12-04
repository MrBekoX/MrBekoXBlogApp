from agent_core.grounding import GroundedClaim
from agent_core.research.requirements import is_conditional_evidence_question, permits_evidence_gap, research_requirements, uncovered_requirements


MCP = "Claude Code’da proje kapsamındaki MCP sunucusu ayarı ekip arkadaşlarıyla nasıl paylaşılır? Resmî belgelerine dayan."
FEATURES = "Claude Code’da CLAUDE.md, Skills, hooks ve MCP hangi ayrı görevleri üstlenir? Ne zaman tercih edilir?"


def test_mcp_requires_the_project_file_and_its_sharing_mechanism():
    parts = research_requirements(MCP)
    assert len(parts) == 2
    bad = GroundedClaim("`.claude/settings.json` dosyasını Git'e ekleyin.", ("W1",),
                        ("Commit the .mcp.json file in the project root to version control to share it with your team.",))
    omitted = GroundedClaim("Dosyayı Git deposuna ekleyerek ekiple paylaşın.", ("W1",), bad.quotes)
    good = GroundedClaim("Proje kökündeki `.mcp.json` dosyasını Git deposuna ekleyerek ekiple paylaşın.", ("W1",), bad.quotes)
    proof = {"R1": (good,), "R2": (good,)}
    assert not uncovered_requirements(parts, proof, {"W1": "source"})
    for claim in (bad, omitted):
        assert parts[0].text in uncovered_requirements(parts, {**proof, "R1": (claim,)}, {"W1": "source"})


def test_feature_proof_cannot_use_the_same_feature_for_missing_items():
    parts = research_requirements(FEATURES)
    claim = GroundedClaim("CLAUDE.md kalıcı proje talimatlarını yükler.", ("W1",),
                          ("CLAUDE.md is persistent project instructions.",))
    repeated = {f"R{index}": (claim,) for index in range(1, 5)}
    assert len(parts) == 4
    assert len(uncovered_requirements(parts, repeated, {"W1": "source"})) == 3


def test_claude_md_requirement_accepts_official_project_context_wording():
    claude = research_requirements(FEATURES)[0]
    claim = GroundedClaim("CLAUDE.md her oturumda geçerli proje kuralları içindir.", ("W1",),
                          ("CLAUDE.md provides always-on project context across sessions.",))
    assert not uncovered_requirements((claude,), {"R1": (claim,)}, {"W1": "source"})


def test_explicit_bounded_evidence_gap_is_distinct_from_the_user_seeking_a_fact():
    assert permits_evidence_gap("Yalnızca yayımlanmış birincil araştırmayla doğrula. Doğrulama yapılamıyorsa bunu açıkça belirt.")
    assert permits_evidence_gap("If the primary study cannot be verified, say so explicitly.")
    assert not permits_evidence_gap("Resmî belgelerine dayanarak hangi dosyayı paylaşacağımı açıkça belirt.")


def test_compound_question_keeps_substantive_parts_and_drops_source_only_instruction():
    question = "How does this cache expire? What happens after a failed refresh? Use the official documentation."
    parts = research_requirements(question)
    assert [part.text for part in parts] == [
        "How does this cache expire?", "What happens after a failed refresh?",
    ]


def test_local_mcp_configuration_does_not_mandate_sharing():
    assert not research_requirements("How do I keep a Claude Code project MCP server local-only without sharing it with my team?")


def test_study_gap_does_not_cover_an_unrelated_positive_instruction():
    question = ("How do I configure the extension? Is there an independent controlled study? "
                "If the study cannot be verified, say so explicitly.")
    assert not is_conditional_evidence_question(question)
    assert research_requirements(question)[0].text == "How do I configure the extension?"


def test_a_contradictory_plan_mode_claim_blocks_completion_even_when_other_text_is_correct():
    parts = research_requirements("Compare Claude Code Plan Mode and Accept Edits for changing source files.")
    correct = GroundedClaim("Plan Mode dosyaları düzenlemez.", ("W1",), ("Plan Mode does not edit sources.",))
    wrong = GroundedClaim("Plan Mode kaynak kodunu düzenleyebilir.", ("W1",), ("Plan Mode does not edit sources.",))
    assert parts[0].text in uncovered_requirements(parts, {"R1": (correct,)}, {"W1": "source"}, (correct, wrong))


def test_comparison_checks_applied_to_the_article_source_and_external_source():
    question = ("Bu yazıdaki .NET Onion Architecture yaklaşımında bağımlılık yönünü açıkla. EF Core repository'nin "
                "arayüzü ve uygulaması hangi katmanlarda yer alır ve çalışma zamanında nasıl bağlanır? "
                "Microsoft'un mimari rehberiyle karşılaştır.")
    parts = research_requirements(question, article_comparison=True)
    assert {part.role for part in parts} == {"article_claim", "source"}
    web = GroundedClaim("Repository arayüzü iç katmanda, uygulama Infrastructure içinde yer alır.", ("W1",),
                        ("The repository interface is in the Domain and implementation is in Infrastructure.",))
    article_part = next((index, part) for index, part in enumerate(parts, 1) if part.role == "article_claim")
    index, part = article_part
    assert part.text in uncovered_requirements(parts, {f"R{index}": (web,)}, {"W1": "source"})
