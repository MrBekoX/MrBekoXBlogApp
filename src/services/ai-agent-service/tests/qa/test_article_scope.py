"""The article relevance gate uses bounded, verified article data before routing."""

import json

import pytest

from agent_core.errors import AgentErrorCode, PortError
from agent_core.ports import ModelResponse, ModelUsage
from helpers import NOW, build_records, make_qa_context, make_qa_snapshot, run, turn


class ScopeModel:
    def __init__(self, result):
        self.result = result
        self.requests = []

    async def complete(self, request, *, cancel=None):
        self.requests.append(request)
        if isinstance(self.result, PortError):
            raise self.result
        return ModelResponse(text=self.result, usage=ModelUsage(prompt_tokens=20, completion_tokens=6), finished_at=NOW)


class ScopeRetriever:
    def __init__(self, records):
        self.records = records
        self.indexed = []
        self.queries = []

    async def ensure_indexed(self, snapshot, *, cancel=None):
        self.indexed.append(snapshot)

    async def retrieve(self, query, *, article_id, article_revision, top_k, cancel=None):
        self.queries.append((query, article_id, article_revision, top_k))
        return self.records


@pytest.mark.parametrize(
    ("question", "response", "related"),
    [
        ("Bir Python fonksiyonu yaz. Girdi doğrulamasını açıkla ve sınır durumları için test örnekleri ver.",
         '{"related":false}', False),
        ("Claude Mods'u bilimsel analizde nasıl kullanabilirim?", '{"related":true}', True),
        ("Bu makaleyi özetler misin?", '{"related":true}', True),
        ("Peki bunu ekipte nasıl kullanabilirim?", '{"related":true}', True),
    ],
)
def test_model_distinguishes_relevance_from_the_presence_of_candidates(question, response, related):
    from agent_core.qa.scope import check_article_question

    article = make_qa_snapshot(title="Claude Code Mods", content="Mods, Claude Code içinde özel komutlar sağlar.")
    other = make_qa_snapshot(article_id="another-post", content="A different article discusses Python functions.")
    history = [
        turn("user", "Eski ve ilgisiz bir soru"),
        turn("assistant", "Eski yanıt"),
        turn("user", "Claude Mods nedir?"),
        turn("assistant", "Claude Code'un özel komutlarını ele aldık."),
    ]
    context = make_qa_context(article, question=question, conversation_history=history)
    model = ScopeModel(response)
    retriever = ScopeRetriever([*build_records(article), *build_records(other)])

    actual, usage = run(check_article_question(context, model=model, content=None, retriever=retriever,
                                               budget=None, cancel=None))

    assert actual is related
    assert retriever.indexed == [article]
    [(query, article_id, revision, top_k)] = retriever.queries
    assert question in query and article_id == article.article_id and revision == article.article_revision
    assert 4 <= top_k <= 6
    [request] = model.requests
    payload = json.loads(request.prompt)
    assert payload["article_title"] == article.title
    assert payload["question"] == question
    assert any("özel komutlar" in item["text"] for item in payload["context"])
    assert "A different article" not in request.prompt
    assert "Eski ve ilgisiz" not in request.prompt
    assert usage.model_calls == 1 and usage.tool_calls == 2
    assert usage.total_tokens == 26 and usage.web_search_calls == 0


@pytest.mark.parametrize("bad", ['{"related":"false"}', '{"related":false,"related":true}',
                                 '{"related":false,"answer":"text"}', '[{"related":true}]',
                                 'Verdict: {"related":true}'])
def test_invalid_relevance_output_is_a_provider_error(bad):
    from agent_core.qa.scope import check_article_question

    article = make_qa_snapshot()
    with pytest.raises(PortError) as error:
        run(check_article_question(make_qa_context(article), model=ScopeModel(bad), content=None,
                                   retriever=ScopeRetriever(build_records(article)), budget=None, cancel=None))

    assert error.value.code is AgentErrorCode.PROVIDER_ERROR


def test_provider_outage_is_not_an_unrelated_verdict():
    from agent_core.qa.scope import check_article_question

    article = make_qa_snapshot()
    outage = PortError(AgentErrorCode.PROVIDER_ERROR, "Provider unavailable", port="test")
    with pytest.raises(PortError) as error:
        run(check_article_question(make_qa_context(article), model=ScopeModel(outage), content=None,
                                   retriever=ScopeRetriever(build_records(article)), budget=None, cancel=None))

    assert error.value is outage


def test_content_is_verified_before_indexing_or_classifying_a_pinned_reference():
    from agent_core.qa.scope import check_article_question

    article = make_qa_snapshot()
    context = make_qa_context(article).model_copy(update={"article_snapshot": None})
    retriever = ScopeRetriever([])
    model = ScopeModel('{"related":false}')

    class StaleContent:
        async def get_article(self, article_id):
            assert article_id == article.article_id
            return article.model_copy(update={"content": "Changed bytes with the original hash"})

    with pytest.raises(PortError) as error:
        run(check_article_question(context, model=model, content=StaleContent(), retriever=retriever,
                                   budget=None, cancel=None))

    assert error.value.code is AgentErrorCode.STALE_SNAPSHOT
    assert not retriever.indexed and not model.requests


def test_oversized_serialized_question_has_a_sanitized_error():
    from agent_core.qa.scope import check_article_question

    article = make_qa_snapshot()
    question = "private-marker" + "\x00" * 7990
    model = ScopeModel('{"related":false}')
    context = make_qa_context(article, question=question)

    with pytest.raises(PortError) as error:
        run(check_article_question(context, model=model, content=None,
                                   retriever=ScopeRetriever(build_records(article)), budget=None, cancel=None))

    assert error.value.code is AgentErrorCode.VALIDATION_ERROR
    assert "private-marker" not in error.value.message
    assert not model.requests
