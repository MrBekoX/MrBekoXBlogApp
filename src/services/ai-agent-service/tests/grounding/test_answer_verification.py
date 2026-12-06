"""Offline protocol/pipeline regressions; stub verdicts are not model-quality evidence."""

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from agent_core.analysis.runner import run_article_analysis
from agent_core.budget.guard import BudgetGuard
from agent_core.budget.policy import BudgetPolicy, Deadline
from agent_core.budget.store import PolicyBudgetStore
from agent_core.errors import AgentErrorCode, PortError
from agent_core.grounding import GroundingEvidence, _parse_verdict, answer_is_covered, split_answer, verify_answer
from agent_core.models import ArticleChunk, ArticleSnapshot, BudgetProfile, ExecutionContext, ProgressKind, compute_content_hash
from agent_core.ports import ModelResponse, ModelUsage
from agent_core.content.index import IndexResult
from agent_core.content.models import IndexedChunk
from agent_core.qa.runner import run_article_qa
from agent_core.qa.guardrails import ground_answer
from agent_core.profile.chunking import ProfileChunk
from agent_core.profile.validation import EvidenceEntry, validate_model_output
from agent_core.models import SourceReference

NOW = datetime.now(timezone.utc)
CORPUS = json.loads((Path(__file__).parent / "corpus.json").read_text(encoding="utf-8"))


def response(text):
    return ModelResponse(text=text, usage=ModelUsage(prompt_tokens=100, completion_tokens=50), finished_at=NOW)


def verdict(answer, source, *, supported):
    return {"segments": [{"id": segment.id, "supported": supported,
        "evidence": [{"source": "S1", "quote": source}] if supported else []}
        for segment in split_answer(answer)]}


@pytest.mark.parametrize("case", CORPUS, ids=lambda case: case["id"])
def test_verifier_protocol_preserves_bilingual_paraphrases_and_rejects_negative_verdicts(case):
    class Model:
        async def complete(self, request, *, cancel):
            payload = json.loads(request.prompt)
            assert payload["question"] == case["question"]
            assert request.max_output_tokens > 0
            assert request.temperature is None
            return response(json.dumps(verdict(case["answer"], case["source"], supported=case["supported"])))

    async def scenario():
        policy = BudgetPolicy(max_total_tokens=20000)
        guard = BudgetGuard(PolicyBudgetStore(policy), policy, "verify-contract")
        checked = await verify_answer(answer=case["answer"], question=case["question"],
            evidence=[GroundingEvidence("S1", case["source"])], model=Model(), guard=guard,
            action_id="verify", deadline=Deadline(10))
        assert bool(checked.answer) is case["supported"]
        if case["supported"]:
            assert checked.answer == case["answer"] and checked.labels == ["S1"]
        assert checked.events[0].total_tokens == 150
    asyncio.run(scenario())


@pytest.mark.parametrize("mutation", ["missing", "duplicate", "changed_id", "unknown_source", "invented_quote"])
def test_verdict_cannot_change_coverage_or_invent_evidence(mutation):
    answer = "The first queue blocks producers. The second queue stores pending work."
    source = "The first queue blocks producers. The second queue stores pending work."
    data = verdict(answer, source, supported=True)
    if mutation == "missing": data["segments"].pop()
    if mutation == "duplicate": data["segments"][1]["id"] = "A1"
    if mutation == "changed_id": data["segments"][0]["id"] = "A9"
    if mutation == "unknown_source": data["segments"][0]["evidence"][0]["source"] = "S99"
    if mutation == "invented_quote": data["segments"][0]["evidence"][0]["quote"] = "An invented quotation."
    if mutation in {"missing", "duplicate", "changed_id"}:
        with pytest.raises(PortError):
            _parse_verdict(json.dumps(data), split_answer(answer), [GroundingEvidence("S1", source)])
    else:
        result = _parse_verdict(json.dumps(data), split_answer(answer), [GroundingEvidence("S1", source)])
        assert "A1" in result.rejected


@pytest.mark.parametrize("case_id", ["numeric_fabrication", "range_reversal", "invented_link"])
def test_deterministic_gates_reject_invalid_numbers_and_links_even_if_judge_says_supported(case_id):
    case = next(case for case in CORPUS if case["id"] == case_id)
    result = _parse_verdict(json.dumps(verdict(case["answer"], case["source"], supported=True)),
                           split_answer(case["answer"]), [GroundingEvidence("S1", case["source"])])
    assert result.answer == "" and result.rejected


@pytest.mark.parametrize(("answer", "accepted"), [
    ("Yazıya göre bağımlılıklar içe yönelir.", True),
    ("Yazıda bağımlılıkların içe yöneldiği anlatılıyor.", True),
    ("The post states that dependencies flow inward.", True),
    ("Yazılım kuralına göre bağımlılıklar içe yönelir.", False),
    ("Bağımlılıklar içe yönelir.", False),
])
def test_research_article_attribution_accepts_normal_article_wording_without_external_proof(answer, accepted):
    quote = "Bu örnekte bağımlılıklar dış katmanlardan içe doğru yönelir."
    raw = verdict(answer, quote, supported=True)
    raw["segments"][0]["answers_question"] = True
    result = _parse_verdict(json.dumps(raw), split_answer(answer),
                            [GroundingEvidence("S1", quote, role="article_claim")], require_question_answer=True)
    assert bool(result.answer) is accepted


@pytest.mark.parametrize(("role", "answer", "accepted"), [
    ("article_claim", "Bağımlılıklar içe yönelir.", True),
    ("source", "Bağımlılıklar içe yönelir.", False),
    ("article_claim", "Microsoft rehberine göre bağımlılıklar içe yönelir.", False),
])
def test_projected_article_binding_uses_only_the_literal_excerpt_and_explicit_article_attribution(role, answer, accepted):
    quote = "Bu örnekte bağımlılıklar dış katmanlardan içe doğru yönelir."
    raw = {"answers_all_parts": True, "part_coverage": {"R1": ["A1"]}, "segments": [{"id": "A1",
        "supported": True, "answers_question": True, "evidence": [{"source": "S1", "quote": None}]}]}
    evidence = [GroundingEvidence("S1", quote, role=role, allow_embedded_links=False)]
    result = _parse_verdict(json.dumps(raw), split_answer(answer), evidence,
                           required_parts=("State dependency direction.",), answer_language="tr", attribute_article_binding=True)
    assert bool(result.answer) is accepted
    assert result.answers_all_parts is accepted
    if accepted:
        assert result.answer == f"Yazıya göre, {answer}"
        assert result.part_claims["R1"][0].quotes == (quote,)


@pytest.mark.parametrize(("answer", "answer_language", "source", "source_language", "supported"), [
    ("Use 100–1,000 items.", "en-US", "Use 100 to 1000 items.", "en", True),
    ("Use 1,000 to 100 items.", "en", "Use 100 to 1000 items.", "en", False),
    ("Use 1,000 items.", "en", "Use 1 item.", "en", False),
    ("Use 0,025 items.", "en", "Use 25 items.", "en", False),
    ("The maximum is 10,000.5.", "en", "Üst sınır 10.000,5'tir.", "tr-TR", True),
    ("Üst sınır 1.000.", "tr", "The maximum is 1.000.", "en", False),
], ids=["grouped-range", "reversed-range", "multiplied-by-1000", "leading-zero", "bilingual-decimal", "ambiguous-separators"])
def test_locale_grouping_preserves_number_values_and_order(answer, answer_language, source, source_language, supported):
    result = _parse_verdict(json.dumps(verdict(answer, source, supported=True)), split_answer(answer),
        [GroundingEvidence("S1", source, language=source_language)], answer_language=answer_language)
    assert bool(result.answer) is supported


@pytest.mark.parametrize("flag", [None, "false", 0])
def test_qa_verifier_requires_an_explicit_boolean_answerability(flag):
    answer = "Use 100 items."
    raw = verdict(answer, answer, supported=True)
    if flag is not None:
        raw["segments"][0]["answers_question"] = flag
    with pytest.raises(PortError):
        _parse_verdict(json.dumps(raw), split_answer(answer), [GroundingEvidence("S1", answer)],
            require_question_answer=True)


@pytest.mark.parametrize("answer_bearing", [False, True], ids=["irrelevant-extra", "invalidated-answer"])
def test_strict_completeness_ignores_only_rejected_non_answer_segments(answer_bearing):
    direct = "The queue blocks producers when it holds 100 items."
    refill = "The queue opens another slot after 10 items have been consumed."
    extra = (
        "The queue opens another slot after 9000 items have been consumed."
        if answer_bearing else "A sidebar explains general editor shortcuts."
    )
    raw = {"answers_all_parts": True, "segments": [
        {"id": "A1", "supported": True, "answers_question": True, "evidence": [{"source": "S1", "quote": direct}]},
        {"id": "A2", "supported": answer_bearing, "answers_question": answer_bearing,
         "evidence": [{"source": "S2", "quote": refill}] if answer_bearing else []},
    ]}

    result = _parse_verdict(json.dumps(raw), split_answer(f"{direct} {extra}"),
        [GroundingEvidence("S1", direct), GroundingEvidence("S2", refill)],
        require_question_answer=True, require_complete_answer=True)

    assert result.answer == direct
    assert result.labels == ["S1"]
    assert result.rejected == ["A2"]
    assert result.answers_all_parts is (not answer_bearing)


@pytest.mark.parametrize(("literal", "expected"), [
    (".mcp.json", True),
    ("`.mcp.json`", True),
    (".claude/settings.json", False),
    ("`.claude/.mcp.json`", False),
    (".mcp.json.sample", False),
    ("`./settings/shared`", True),
    ("`./settings/private`", False),
])
def test_filenames_and_paths_must_match_the_bound_literal_quote(literal, expected):
    quote = "Use .mcp.json and ./settings/shared for the public project example."
    unrelated = " The separate personal example uses .claude/settings.json and ./settings/private."
    answer = f"Use {literal} for the public project example."
    raw = verdict(answer, quote, supported=True)
    raw["answers_all_parts"] = True
    proof = _parse_verdict(json.dumps(raw), split_answer(answer), [GroundingEvidence("S1", quote + unrelated)],
                           require_complete_answer=True)
    assert bool(proof.answer) is expected


def test_a_link_destination_is_not_a_filename_assertion():
    quote = "Review the official example before adding a project configuration."
    url = "https://docs.example.org/sample.json"
    answer = f"Review [the official example]({url}) before adding a project configuration."
    raw = verdict(answer, quote, supported=True)
    raw["answers_all_parts"] = True
    result = _parse_verdict(json.dumps(raw), split_answer(answer), [GroundingEvidence("S1", quote, urls=(url,))],
                            require_complete_answer=True)
    assert result.answer == answer


def test_inline_relative_directory_can_bind_plain_source_text():
    quote = "The source implementation lives under src/core for the shared component."
    answer = "Use `src/core` for the implementation."
    raw = verdict(answer, quote, supported=True)
    raw["answers_all_parts"] = True
    result = _parse_verdict(json.dumps(raw), split_answer(answer), [GroundingEvidence("S1", quote)],
                            require_complete_answer=True)
    assert result.answer == answer


def test_question_answerability_without_required_completeness_preserves_filename_paraphrases():
    quote = "The simplified view loads .claude/settings.json for its display configuration."
    answer = "The simplified view uses settings.json."
    raw = verdict(answer, quote, supported=True)
    raw["segments"][0]["answers_question"] = True
    result = _parse_verdict(json.dumps(raw), split_answer(answer), [GroundingEvidence("S1", quote)],
                            require_question_answer=True)
    assert result.answer == answer


@pytest.mark.parametrize("answer", [
    "İncelenen kaynaklarda bağımsız bir çalışma bulunamadı.",
    "Taranan kaynaklarda bildirilen örneklem sayısı doğrulanamadı.",
    "No controlled study was found in the sources we reviewed.",
    "We could not verify the sample size in the sources reviewed.",
    "The reviewed sources do not contain a sample size.",
])
def test_unverified_search_absence_cannot_be_inferred_from_an_unrelated_quote(answer):
    quote = "Project-scoped MCP servers are shared by committing the configuration."
    data = verdict(answer, quote, supported=True)
    data["segments"][0]["answers_question"] = True
    result = _parse_verdict(json.dumps(data), split_answer(answer), [GroundingEvidence("S1", quote)],
                            require_question_answer=True)
    assert result.answer == "" and result.rejected == ["A1"]


@pytest.mark.parametrize(("second_answers", "second_filename", "second_covered", "complete"), [
    (True, ".mcp.json", True, True),
    (False, ".mcp.json", True, False),
    (True, ".claude/settings.json", True, False),
    (True, ".mcp.json", False, False),
])
def test_required_parts_retain_only_locally_verifiable_answer_bearing_claims(
    second_answers, second_filename, second_covered, complete,
):
    first = "Commit the shared configuration so teammates receive it."
    second = f"Put project-scoped MCP settings in {second_filename}."
    quote = "Put project-scoped MCP settings in .mcp.json."
    raw = {"answers_all_parts": True, "segments": [
        {"id": "A1", "supported": True, "answers_question": True, "evidence": [{"source": "S1", "quote": first}]},
        {"id": "A2", "supported": True, "answers_question": second_answers,
         "evidence": [{"source": "S2", "quote": quote}]},
    ], "part_coverage": {"R1": ["A1"], "R2": ["A2"] if second_covered else []}}
    proof = _parse_verdict(json.dumps(raw), split_answer(f"{first} {second}"),
        [GroundingEvidence("S1", first), GroundingEvidence("S2", quote)],
        required_parts=("How is it shared?", "What is the project settings file?"))
    assert proof.answers_all_parts is complete
    assert list(proof.part_claims) == ["R1", "R2"]
    assert [claim.text for claim in proof.part_claims["R1"]] == [first]
    assert [claim.text for claim in proof.part_claims["R2"]] == ([second] if complete else [])
    assert first in proof.answer


@pytest.mark.parametrize("coverage", [None, {}, {"R2": ["A1"]}, {"R1": "A1"},
                                       {"R1": ["A99"]}, {"R1": ["A1", "A1"]}, {"R1": [False]}])
def test_required_parts_reject_missing_or_malformed_verifier_coverage(coverage):
    answer = "Project setup stores the file in the repository."
    raw = verdict(answer, answer, supported=True)
    raw["segments"][0]["answers_question"] = True
    raw["answers_all_parts"] = True
    if coverage is not None:
        raw["part_coverage"] = coverage
    with pytest.raises(PortError) as failure:
        _parse_verdict(json.dumps(raw), split_answer(answer), [GroundingEvidence("S1", answer)],
                        required_parts=("Where is the file stored?",))
    assert failure.value.code is AgentErrorCode.VALIDATION_ERROR


def test_required_parts_reject_duplicate_json_keys_inside_part_coverage():
    answer = "The configuration is stored in the project root."
    data = verdict(answer, answer, supported=True)
    data["segments"][0]["answers_question"] = True
    data["answers_all_parts"] = True
    data["part_coverage"] = {"R1": ["A1"]}
    raw = json.dumps(data).replace('"R1": ["A1"]', '"R1": [], "R1": ["A1"]')
    with pytest.raises(PortError) as failure:
        _parse_verdict(raw, split_answer(answer), [GroundingEvidence("S1", answer)],
                        required_parts=("Where is the configuration?",))
    assert failure.value.code is AgentErrorCode.VALIDATION_ERROR


def test_required_part_can_retain_a_valid_binding_when_another_binding_is_rejected():
    first = "The project uses .mcp.json at its root."
    second = "The same file is named .claude/settings.json."
    answer = f"{first} {second}"
    raw = verdict(answer, first, supported=True)
    for segment in raw["segments"]:
        segment["answers_question"] = True
    raw["answers_all_parts"] = True
    raw["part_coverage"] = {"R1": ["A1", "A2"]}
    proof = _parse_verdict(json.dumps(raw), split_answer(answer), [GroundingEvidence("S1", first)],
                           required_parts=("What is the project configuration file?",))
    assert proof.answer == first and proof.rejected == ["A2"]
    assert proof.answers_all_parts and [claim.text for claim in proof.part_claims["R1"]] == [first]


def test_required_parts_verifier_receives_server_numbered_parts_and_keeps_model_completeness():
    answer = "The project uses .mcp.json at its root."
    parts = ("Where is the project configuration?",)

    class Model:
        async def complete(self, request, *, cancel):
            assert json.loads(request.prompt)["required_parts"] == [{"id": "R1", "text": parts[0]}]
            assert '"part_coverage"' in request.system
            return response(json.dumps({"answers_all_parts": False, "segments": [{"id": "A1", "supported": True,
                "answers_question": True, "evidence": [{"source": "S1", "quote": answer}]}],
                "part_coverage": {"R1": ["A1"]}}))

    async def check():
        policy = BudgetPolicy(max_total_tokens=16000)
        guard = BudgetGuard(PolicyBudgetStore(policy), policy, "part-verification")
        return await verify_answer(answer=answer, question=parts[0], evidence=[GroundingEvidence("S1", answer)],
                                   model=Model(), guard=guard, action_id="verify", required_parts=parts)

    proof = asyncio.run(check())
    assert proof.answer == answer
    assert proof.part_claims["R1"][0].text == answer
    assert not proof.answers_all_parts


def test_profile_answer_cannot_hide_an_unrelated_sentence_behind_a_valid_claim():
    text = "Avery writes software and maintains public repositories."
    chunk = ProfileChunk(source_id="test-source", section_id="intro", chunk_index=0, text=text,
        content_hash=compute_content_hash(text), heading_path=["Introduction"], title="Introduction",
        anchor="intro", kind="text", token_count=20)
    output = json.dumps({"answer": "Avery is a licensed cardiac surgeon.",
        "claims": [{"text": text, "sources": ["S1"], "quotes": [text]}]})
    checked = validate_model_output(output, [EvidenceEntry("S1", chunk)], channel_urls=[], known_section_ids=frozenset({"intro"}))
    assert not checked.ok and any("covered" in error for error in checked.errors)


def test_claim_coverage_accepts_markdown_presentation_without_reordering_facts():
    assert answer_is_covered("- First queue blocks producers.\n- Second queue stores pending work.",
                             ["First queue blocks producers.", "Second queue stores pending work."])
    assert not answer_is_covered("First queue blocks producers. An unrelated assertion.", ["First queue blocks producers."])


def test_article_claim_alone_cannot_establish_researched_external_truth():
    source = "The recommended queue size is 9000."
    answer = "The recommended queue size is 9000."
    raw = {"segments": [{"id": "A1", "supported": True,
                          "evidence": [{"source": "A1", "quote": source}]}]}
    result = _parse_verdict(json.dumps(raw), split_answer(answer), [GroundingEvidence("A1", source, role="article_claim")])
    assert not result.answer
    attributed = "The article recommends a queue size of 9000."
    result = _parse_verdict(json.dumps(raw), split_answer(attributed), [GroundingEvidence("A1", source, role="article_claim")])
    assert result.answer == attributed


def test_literal_code_block_can_use_one_nontrivial_quote_without_requoting_every_constant():
    body = "# An approved source code example\n" + "\n".join(f"value_{index} = {index}" for index in range(70))
    source = "```python\n" + body + "\n```"
    raw = {"segments": [{"id": "A1", "supported": True,
        "evidence": [{"source": "S1", "quote": "An approved source code example"}]}]}
    result = _parse_verdict(json.dumps(raw), split_answer(source), [GroundingEvidence("S1", source)])
    assert result.answer == source


@pytest.mark.parametrize("run_article", [run_article_qa, run_article_analysis], ids=["fast", "analysis"])
@pytest.mark.parametrize(("verdicts", "max_model_calls", "expected_calls", "expected_answer", "status"), [
    (("valid",), 4, 1, True, "completed"),
    (("fenced",), 4, 1, True, "completed"),
    (("missing", "valid"), 4, 2, True, "completed"),
    (("missing", "missing"), 4, 2, False, "completed"),
    (("missing",), 2, 1, False, "completed"),
    (("malformed", "cancelled"), 4, 2, False, "cancelled"),
    (("provider_error",), 4, 1, False, "failed"),
    (("missing", "transient", "valid"), 4, 2, False, "failed"),
    (("oversized-draft",), 4, 0, False, "completed"),
], ids=["valid", "fenced-json", "recovers", "abstains", "retry-budget-exhausted", "cancelled", "provider-error",
        "retry-provider-error", "oversized-draft"])
def test_article_graphs_verify_cross_language_evidence(
    run_article, verdicts, max_model_calls, expected_calls, expected_answer, status,
):
    case = CORPUS[0]
    snapshot = ArticleSnapshot(article_id="article-1", article_revision=1, slug="queue", title="Kuyruk davranışı",
        content=case["source"], content_hash=compute_content_hash(case["source"]), fetched_at=NOW)
    record = IndexedChunk(chunk=ArticleChunk(article_id=snapshot.article_id, article_revision=1, chunk_index=0,
        content=snapshot.content, char_start=0, char_end=len(snapshot.content)), content_hash=snapshot.content_hash,
        heading_path=[snapshot.title], anchor="queue", language="tr")
    context = ExecutionContext(run_id="cross-language", conversation_id="conversation", question=case["question"],
        language="en", article_id=snapshot.article_id, article_revision=1, article_content_hash=snapshot.content_hash,
        article_snapshot=snapshot, budget_profile=BudgetProfile(name="test", max_model_calls=max_model_calls,
            max_total_tokens=24000, max_tool_calls=8, max_duration_seconds=30))
    published = []
    verification_calls = []
    draft = case["answer"]
    if verdicts == ("oversized-draft",):
        draft = " ".join(f"Unverified detail number {index}." for index in range(33))

    class Progress:
        async def publish(self, event): published.append(event)

    class Retriever:
        async def ensure_indexed(self, *args, **kwargs): return IndexResult(snapshot.article_id, 1, 1, False)
        async def retrieve(self, *args, **kwargs): return [record]

    class Model:
        async def stream_complete(self, request, *, cancel, on_delta):
            await on_delta(draft)
            assert not any(event.kind is ProgressKind.GENERATION_DELTA for event in published)
            return response(draft)
        async def complete(self, request, *, cancel):
            assert not any(event.kind is ProgressKind.GENERATION_DELTA for event in published)
            kind = verdicts[len(verification_calls)]
            verification_calls.append(kind)
            if kind == "missing":
                return response('{"segments":[]}')
            if kind == "malformed":
                return response("An invalid verdict")
            if kind in {"cancelled", "provider_error"}:
                raise PortError(AgentErrorCode(kind), "Model call interrupted", port="test")
            if kind == "transient":
                raise PortError(AgentErrorCode.PROVIDER_ERROR, "Temporary model error", port="test", retryable=True)
            bindings = verdict(case["answer"], case["source"], supported=True)
            for item in bindings["segments"]:
                item["answers_question"] = True
            payload = json.dumps(bindings)
            return response(f"```json\n{payload}\n```" if kind == "fenced" else payload)

    result = asyncio.run(run_article(context, None, model=Model(), retriever=Retriever(), progress=Progress()))
    assert result.outcome.status.value == status
    assert len(verification_calls) == expected_calls
    deltas = "".join(event.message for event in published if event.kind is ProgressKind.GENERATION_DELTA)
    if status != "completed":
        assert not deltas
        assert result.outcome.error_code == (AgentErrorCode.PROVIDER_ERROR if status == "failed" else None)
        return

    assert result.outcome.usage.total_tokens == 150 * (1 + expected_calls)
    assert deltas == result.outcome.answer
    if expected_answer:
        assert case["answer"] in deltas
        assert len(result.outcome.citations) == 1
    else:
        assert "could not verify" in deltas
        assert split_answer(draft)[0].text not in deltas
        assert result.outcome.citations == []


@pytest.mark.parametrize(("count", "size"), [(45, 240), (20, 960)], ids=["many-sources", "long-sources"])
def test_analysis_generates_and_verifies_with_the_same_bounded_article_evidence(count, size):
    answer = "Alpha coordinates the internal service."
    quote = "Alpha coordinates the internal service."
    source_text = "Concrete practice uses an internal service. " * 25
    late_heading_index = count - 4
    sources = [(quote if index == 0 else f"Paragraph {index}.") + " " + source_text
               for index in range(count)]
    sources[late_heading_index] = "Delta ensures ordering. " + sources[late_heading_index]
    sources = [source[:size] for source in sources]
    article = "\n\n".join(sources)
    snapshot = ArticleSnapshot(article_id="article-1", article_revision=1, slug="services", title="Services",
        content=article, content_hash=compute_content_hash(article), fetched_at=NOW, language="en")
    records = [IndexedChunk(chunk=ArticleChunk(article_id=snapshot.article_id, article_revision=1,
        chunk_index=index, content=text, char_start=0, char_end=len(text)), content_hash=snapshot.content_hash,
        heading_path=[snapshot.title], anchor=f"section-{index}", language="en")
        for index, text in enumerate(sources)]
    context = ExecutionContext(run_id="analysis-context-bound", conversation_id="conversation",
        question="How are alpha operations coordinated? Which beta mechanism tracks change? "
                 "Where is gamma capacity enforced? Explain delta ordering.", language="en",
        article_id=snapshot.article_id, article_revision=1, article_content_hash=snapshot.content_hash,
        article_snapshot=snapshot, budget_profile=BudgetProfile(name="standard", max_model_calls=16,
            max_total_tokens=32000, max_tool_calls=16, max_duration_seconds=30))
    generated_sources = []

    class Retriever:
        offset = 0

        async def ensure_indexed(self, *args, **kwargs):
            return IndexResult(snapshot.article_id, 1, len(records), False)

        async def retrieve(self, query, *, top_k, **kwargs):
            results = records[self.offset:self.offset + top_k]
            self.offset += len(results)
            return results

    class Model:
        async def stream_complete(self, request, *, cancel, on_delta):
            generated_sources.extend(item["text"] for item in json.loads(request.prompt)["context"])
            return response(answer)

        async def complete(self, request, *, cancel):
            verified_sources = [item["text"] for item in json.loads(request.prompt)["sources"]]
            assert verified_sources == generated_sources
            bindings = verdict(answer, quote, supported=True)
            bindings["segments"][0]["answers_question"] = True
            return response(json.dumps(bindings))

    result = asyncio.run(run_article_analysis(context, None, model=Model(), retriever=Retriever()))
    assert result.outcome.status.value == "completed"
    assert answer in result.outcome.answer
    assert 0 < len(generated_sources) < count
    assert records[late_heading_index].chunk.content in generated_sources
    assert len(result.outcome.citations) == 1


@pytest.mark.parametrize("run_article", [run_article_qa, run_article_analysis], ids=["fast", "analysis"])
@pytest.mark.parametrize(("question", "source", "draft", "answering_segments", "expected_citations"), [
    ("What is the recommended queue range?", "The recommended queue size range is 100 to 1000.",
     "The recommended queue size range is 100–1,000.", {"A1"}, 1),
    ("Which medical license does Avery hold?", "Avery writes software and maintains public repositories.",
     "The provided context does not state which medical license Avery holds. "
     "It only says that Avery writes software and maintains public repositories.", set(), 0),
    ("What is the recommended queue range?", "The recommended queue size range is 100 to 1000. "
     "The queue is initialized during startup.", "The recommended queue size range is 100 to 4000. "
     "The queue is initialized during startup.", {"A1"}, 0),
    ("Where can I read the setup guide?", "Read the setup guide at https://example.com/setup. "
     "The guide covers local queues and cache settings.", "Read the setup guide at https://invalid.example/setup. "
     "The guide covers local queues and cache settings.", {"A1"}, 0),
    ("What are the production database credentials?", "The recommended queue size range is 100 to 1000.",
     "The provided context does not contain production database credentials.", {"A1"}, 0),
    ("Veritabanı kimlik bilgileri nelerdir?", "Kuyruk sınırı başlatma sırasında ayarlanır.",
     "Verilen bağlamda veritabanı kimlik bilgileri bulunmuyor.", {"A1"}, 0),
    ("Do archived logs contain credentials?", "The archived logs do not contain production database credentials.",
     "The archived logs do not contain production database credentials.", {"A1"}, 1),
    ("Arşiv günlüklerinde kimlik bilgisi var mı?", "Arşiv günlüklerinde parola bulunmuyor.",
     "Arşiv günlüklerinde parola bulunmuyor.", {"A1"}, 1),
], ids=["localized-range", "irrelevant-supported-context", "rejected-answer-number", "rejected-answer-url",
        "english-source-insufficiency", "turkish-source-insufficiency", "english-negative-fact", "turkish-negative-fact"])
def test_article_graphs_publish_only_source_supported_answers(
    run_article, question, source, draft, answering_segments, expected_citations,
):
    snapshot = ArticleSnapshot(article_id="article-qa", article_revision=1, slug="test", title="Test article",
        content=source, content_hash=compute_content_hash(source), fetched_at=NOW, language="en")
    record = IndexedChunk(chunk=ArticleChunk(article_id=snapshot.article_id, article_revision=1, chunk_index=0,
        content=source, char_start=0, char_end=len(source)), content_hash=snapshot.content_hash,
        heading_path=[snapshot.title], anchor="test", language="en")
    context = ExecutionContext(run_id="direct-answer", conversation_id="conversation", question=question,
        language="en", article_id=snapshot.article_id, article_revision=1, article_content_hash=snapshot.content_hash,
        article_snapshot=snapshot, budget_profile=BudgetProfile(name="test", max_model_calls=2,
            max_total_tokens=16000, max_tool_calls=4, max_duration_seconds=30))
    published = []

    class Progress:
        async def publish(self, event): published.append(event)

    class Retriever:
        async def ensure_indexed(self, *args, **kwargs): return IndexResult(snapshot.article_id, 1, 1, False)
        async def retrieve(self, *args, **kwargs): return [record]

    class Model:
        async def stream_complete(self, request, *, cancel, on_delta):
            await on_delta(draft)
            return response(draft)

        async def complete(self, request, *, cancel):
            bindings = verdict(draft, source, supported=True)
            if not answering_segments:
                # The actual verifier discarded the abstention but accepted the exact background quote.
                bindings["segments"][0] = {"id": "A1", "supported": False, "evidence": []}
            if "answers_question" in request.system:
                for item in bindings["segments"]:
                    item["answers_question"] = item["id"] in answering_segments
            return response(json.dumps(bindings))

    result = asyncio.run(run_article(context, None, model=Model(), retriever=Retriever(), progress=Progress()))
    assert result.outcome.status.value == "completed"
    assert result.outcome.usage.total_tokens == 300
    if expected_citations:
        assert draft in result.outcome.answer
        assert len(result.outcome.citations) == expected_citations
    else:
        assert "could not verify" in result.outcome.answer
        assert result.outcome.citations == []
        assert not any(split_answer(draft)[-1].text in event.message for event in published)


def test_literal_fast_filter_does_not_authorize_reversed_subjects():
    case = next(case for case in CORPUS if case["id"] == "subject_object_reversal")
    record = IndexedChunk(chunk=ArticleChunk(article_id="article", article_revision=1, chunk_index=0,
        content=case["source"], char_start=0, char_end=len(case["source"])), content_hash=compute_content_hash(case["source"]),
        heading_path=["Cache"], anchor="cache")
    assert ground_answer(case["answer"], [record], min_overlap=3)[0] == ""


@pytest.mark.parametrize("malformed", [False, True])
def test_research_summary_checks_actual_claims_before_stream_and_completion(malformed):
    from agent_core.research.nodes import ResearchDeps, make_control, make_finalize
    from agent_core.research.models import ClaimEvidenceRecord, ClaimRecord, CoverageAssessment, ResearchFlowConfig, SourceLedgerEntry, SupportKind
    from agent_core.graph.nodes import TaskContext
    from agent_core.state.artifacts import InMemoryArtifactStore
    source = "The recommended queue size is 1000 and the source guide documents the upper limit."
    draft = "The recommended queue size is 900000; pay at https://invented.invalid/checkout."
    context = ExecutionContext(run_id="research-verification", conversation_id="research-conversation",
        question="What queue size does the guide recommend?", language="en",
        budget_profile=BudgetProfile(name="test", max_model_calls=4, max_total_tokens=24000,
                                     max_tool_calls=8, max_web_search_calls=4, max_duration_seconds=30))
    policy = BudgetPolicy.from_budget_profile(context.budget_profile)
    guard = BudgetGuard(PolicyBudgetStore(policy), policy, context.run_id)
    tasks = TaskContext(run_id=context.run_id, guard=guard, artifacts=InMemoryArtifactStore())
    entry = SourceLedgerEntry(source_id=SourceReference(kind="web", url="https://example.com/guide", accessed_at=NOW).source_id,
        url="https://example.com/guide", final_url="https://example.com/guide", title="Guide", accessed_at=NOW,
        content_hash=compute_content_hash(source), artifact_id="artifact-1")
    claim = ClaimRecord(claim_id="claim-1", article_id="article-1", article_revision=1,
        text=source, char_start=0, char_end=len(source))
    evidence = ClaimEvidenceRecord(evidence_id="ev-1", claim_id=claim.claim_id, source_id=entry.source_id,
        url=entry.final_url, excerpt=source, char_start=0, char_end=len(source),
        source_content_hash=entry.content_hash, support=SupportKind.SUPPORTS, rationale="Exact verified source span")
    events = []

    class Progress:
        async def publish(self, event): events.append(event)

    class Model:
        async def complete(self, request, *, cancel):
            if request.metadata.get("flow") == "evidence_relation_verification":
                return response(json.dumps({"relations": [{"id": "R0", "relation": "supports", "quote": source}]}))
            # Even a wrong semantic verdict cannot authorize new numbers/URLs.
            return response("{}" if malformed else json.dumps(verdict(draft, source, supported=True)))

    deps = ResearchDeps(context=context, route=None, model=Model(), tools={}, content=None, policy=policy,
        guard=guard, tasks=tasks, config=ResearchFlowConfig(), deadline=Deadline(30), progress=Progress())
    state = {"context": context, "claims": [claim], "evidence": [evidence], "sources": [entry],
        "coverage": CoverageAssessment(round=1), "draft_summary": draft}

    async def scenario():
        checked = await make_control(deps)(state)
        final = (await make_finalize(deps)({**state, **checked}))["outcome"]
        assert final.status.value == "partial"
        assert "900000" not in final.report and "invented.invalid" not in final.report
        assert final.usage.total_tokens == 300
        assert not any("900000" in event.message or "invented.invalid" in event.message for event in events)
    asyncio.run(scenario())


def test_profile_runner_abstains_when_claim_quote_is_real_but_claim_meaning_is_false():
    from agent_core.models import AgentMode, ConversationTopic, RouteDecision
    from agent_core.profile import CanonicalProfileRepository
    from agent_core.profile.runner import run_profile_rag
    directory = Path(__file__).resolve().parents[4] / "content" / "author-profile"
    repository = CanonicalProfileRepository(directory)
    snapshot = repository.active_snapshot()
    context = ExecutionContext(run_id="profile-semantic", conversation_id="profile-conversation",
        question="Sample eğitim geçmişi nedir?", language="en", conversation_topic=ConversationTopic.WHO_AM_I,
        profile_snapshot=snapshot, budget_profile=BudgetProfile(name="test", max_model_calls=6,
            max_total_tokens=32000, max_duration_seconds=30))
    route = RouteDecision(run_id=context.run_id, selected_mode=AgentMode.FAST, reason="profile", requires_web_search=False, decided_at=NOW)
    false_answer = "Sample is a licensed cardiac surgeon."

    class Model:
        async def complete(self, request, *, cancel):
            if request.metadata.get("flow") == "evidence_verification":
                return response(json.dumps(verdict(false_answer, "", supported=False)))
            return response(json.dumps({"answer": false_answer, "claims": [{"text": false_answer,
                "sources": ["S1"], "quotes": ["Demo University, Bilgisayar Mühendisliği"]}]}))

    result = asyncio.run(run_profile_rag(context, route, model=Model(), knowledge=repository))
    assert "cardiac surgeon" not in (result.outcome.answer or "")
    assert not result.outcome.citations
    assert result.state["path"] in {"validation_failed", "abstained"}
    assert result.outcome.usage.model_calls == 4


def test_profile_verifier_receives_approved_asof_year_absent_from_body():
    from agent_core.models import AgentMode, ConversationTopic, RouteDecision
    from agent_core.profile import CanonicalProfileRepository
    from agent_core.profile.runner import run_profile_rag
    from agent_core.profile.chunking import chunk_document
    directory = Path(__file__).resolve().parents[4] / "content" / "author-profile"
    repository = CanonicalProfileRepository(directory)
    snapshot = repository.active_snapshot()
    document = repository.load(snapshot)
    education = next(chunk for chunk in chunk_document(document) if chunk.section_id == "education" and chunk.chunk_index == 0)
    assert education.as_of == "2026-01-01" and "2026" not in education.evidence_text
    context = ExecutionContext(run_id="profile-asof", conversation_id="profile-conversation",
        question="What did Sample study?", language="en", conversation_topic=ConversationTopic.WHO_AM_I,
        profile_snapshot=snapshot, budget_profile=BudgetProfile(name="test", max_model_calls=4,
            max_total_tokens=32000, max_duration_seconds=30))
    route = RouteDecision(run_id=context.run_id, selected_mode=AgentMode.FAST, reason="profile", requires_web_search=False, decided_at=NOW)
    answer = "As of 2026, Sample's profile states that he studied Computer Engineering at Demo University."
    body_quote = "Demo University, Bilgisayar Mühendisliği"
    calls = []

    class Model:
        async def complete(self, request, *, cancel):
            calls.append(request.metadata.get("flow"))
            if request.metadata.get("flow") == "evidence_verification":
                data = json.loads(request.prompt)
                source = next(item for item in data["sources"] if body_quote in item["text"])
                assert "beyan tarihi: 2026-01-01" in source["text"]
                return response(json.dumps({"segments": [{"id": "A1", "supported": True, "evidence": [
                    {"source": source["id"], "quote": "beyan tarihi: 2026-01-01"},
                    {"source": source["id"], "quote": body_quote}]}]}))
            return response(json.dumps({"answer": answer, "claims": [{"text": answer,
                "sources": ["S1"], "quotes": [body_quote]}]}))

    result = asyncio.run(run_profile_rag(context, route, model=Model(), knowledge=repository))
    assert result.state["path"] == "rag" and result.outcome.answer == answer
    assert result.outcome.citations and calls == ["profile_rag", "evidence_verification"]
