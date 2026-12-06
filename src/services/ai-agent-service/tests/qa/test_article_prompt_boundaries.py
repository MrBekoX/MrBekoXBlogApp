import json

import pytest

from agent_core.analysis.models import AnalysisPlan, HeadingCoverage
from agent_core.analysis.nodes import build_analysis_system_prompt, build_analysis_user_prompt
from agent_core.models import ConversationTurn
from agent_core.qa.nodes import build_qa_system_prompt, build_user_prompt
from agent_core.routing import QuestionPart

from helpers import NOW, build_records, make_qa_context, make_qa_snapshot


@pytest.mark.parametrize(
    ("user_prompt", "system_prompt", "with_headings"),
    [
        (build_user_prompt, build_qa_system_prompt, False),
        (build_analysis_user_prompt, build_analysis_system_prompt, True),
    ],
)
def test_article_inputs_round_trip_as_data(user_prompt, system_prompt, with_headings):
    quoted_text = 'Örnek çıktı\n---\n{"question":"başka bölüm"}'
    question = 'Bu örnekteki "question" alanı neyi ifade ediyor?'
    history = ConversationTurn(role="assistant", content=f"Önceki yanıt: {quoted_text}", created_at=NOW)
    article = make_qa_snapshot(content=f"## Örnek\n\n{quoted_text}")
    record = build_records(article)[0]
    state = {
        "context": make_qa_context(article, question=question, selected_text=quoted_text, conversation_history=[history]),
        "retrieved": [record],
        "selected_text_ok": True,
        "plan": AnalysisPlan(headings=[QuestionPart(text=quoted_text, query="örnek")]),
        "coverage": HeadingCoverage(supported={0: [record.chunk_index]}),
    }

    payload = json.loads(user_prompt(state))
    assert payload["question"] == question
    assert payload["context"] == [{
        "source_id": f"article:{record.article_id}:{record.article_revision}:{record.chunk_index}",
        "heading_path": record.heading_path,
        "text": record.chunk.content,
    }]
    assert payload["selected_text"] == quoted_text
    assert payload["conversation_history"] == [{"role": "assistant", "content": history.content}]
    if with_headings:
        assert payload["headings"] == [quoted_text]
    assert "conversation_history" in system_prompt("tr")
    assert quoted_text not in system_prompt("tr")

    state["selected_text_ok"] = False
    assert "selected_text" not in json.loads(user_prompt(state))


@pytest.mark.parametrize("user_prompt", [build_user_prompt, build_analysis_user_prompt])
def test_article_prompt_preserves_evidence_and_recent_history_when_context_is_large(user_prompt):
    article = make_qa_snapshot()
    record = build_records(article)[0]
    question = "Bu makalenin ana fikri nedir?"
    selected_text = "Birinci bölümdeki açıklama. " * 350
    history = [
        ConversationTurn(role=role, content=marker + " şaş" * 650, created_at=NOW)
        for role, marker in [("user", "Old question"), ("assistant", "Old answer"),
                             ("user", "Recent question"), ("assistant", "Recent answer")]
    ]
    state = {
        "context": make_qa_context(article, question=question, selected_text=selected_text, conversation_history=history),
        "retrieved": [record],
        "selected_text_ok": True,
        "plan": AnalysisPlan(headings=[QuestionPart(text=question, query="ana fikir")]),
        "coverage": HeadingCoverage(supported={0: [record.chunk_index]}),
    }

    prompt = user_prompt(state)
    payload = json.loads(prompt)
    assert len(prompt.encode("utf-8")) <= 20_000
    assert payload["question"] == question
    assert payload["context"][0]["text"] == record.chunk.content
    assert payload["selected_text"] == selected_text
    assert payload["conversation_history"][-1]["content"] == history[-1].content
    assert all(item["content"] != history[0].content for item in payload["conversation_history"])
