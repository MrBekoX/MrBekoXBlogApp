import pytest

from agent_core.research.documented_claude_code import build_documented_claude_code_answer


FEATURES = 'https://code.claude.com/docs/en/features-overview'
MCP = 'https://code.claude.com/docs/en/mcp'
FEATURE_QUESTION = ('Claude Code’da CLAUDE.md, Skills, hooks ve MCP hangi ayrı görevleri üstlenir? '
                    'Her biri için ne zaman tercih edileceğini resmî Claude Code belgelerine dayanarak karşılaştır.')
MCP_QUESTION = ('Claude Code’da proje kapsamındaki MCP sunucusu ayarı ekip arkadaşlarıyla nasıl paylaşılır? '
                'Resmî Claude Code belgelerine dayanarak açıkla.')
FEATURES_TEXT = (
    'CLAUDE.md holds always-on project context. Skills handle on-demand knowledge and workflows. '
    'MCP provides external connections. Hooks handle automation. '
    'Use CLAUDE.md for project conventions, a skill for a deployment workflow, '
    'MCP to connect to your database, and a hook to run linting after file edits.'
)
MCP_TEXT = ('Project-scoped servers store their configuration in a .mcp.json file at your project’s root directory. '
            'Check .mcp.json into version control so the team can share that server configuration.')


@pytest.mark.parametrize(('question', 'url', 'page', 'terms'), [
    (FEATURE_QUESTION, FEATURES, FEATURES_TEXT, ('CLAUDE.md', 'Skills', 'Hooks', 'MCP', 'veritaban', 'dağıtım')),
    (MCP_QUESTION, MCP, MCP_TEXT, ('.mcp.json', 'proje kök', 'sürüm kontrol')),
])
def test_supported_requests_return_localized_answer_and_exact_bounded_evidence(question, url, page, terms):
    proof = build_documented_claude_code_answer(question, 'tr-TR', {url: page})
    assert proof is not None and all(term.casefold() in proof.answer.casefold() for term in terms)
    assert len(proof.web_quotes) == 1
    target, excerpt = proof.web_quotes[0]
    assert target == url and excerpt in page and 12 <= len(excerpt) <= 600


@pytest.mark.parametrize('question', [
    FEATURE_QUESTION.replace('hooks ve ', ''),
    FEATURE_QUESTION.replace('Her biri için ne zaman tercih edileceğini ', ''),
    FEATURE_QUESTION + ' Alt ajanları da açıkla.',
    FEATURE_QUESTION.replace('MCP hangi', 'MCP ve plugins hangi'),
    MCP_QUESTION.replace('proje kapsamındaki', 'kullanıcı kapsamındaki'),
    MCP_QUESTION.replace('ekip arkadaşlarıyla nasıl paylaşılır', 'proje ayarını nasıl geçersiz kılarım'),
    MCP_QUESTION + ' OAuth kurulumunu da göster.',
])
def test_extra_subjects_requirements_and_wrong_scopes_decline(question):
    assert build_documented_claude_code_answer(question, 'tr', {FEATURES: FEATURES_TEXT, MCP: MCP_TEXT}) is None


@pytest.mark.parametrize(('question', 'official_docs'), [
    (MCP_QUESTION, {MCP: None}),
    (MCP_QUESTION, {MCP + '?untrusted=1': MCP_TEXT}),
    (MCP_QUESTION, {'https://example.org/mcp': MCP_TEXT}),
    (MCP_QUESTION, {MCP: MCP_TEXT.replace('.mcp.json', '.claude/settings.json')}),
    (MCP_QUESTION, {MCP: MCP_TEXT.replace('Project-scoped', 'User-scoped')}),
    (MCP_QUESTION, {MCP: MCP_TEXT.replace('into version control', 'in your personal settings')}),
    (MCP_QUESTION, {MCP: MCP_TEXT.replace('Check .mcp.json', 'Do not check .mcp.json')}),
    (MCP_QUESTION, {MCP: MCP_TEXT.replace(' Check', ' ' + 'filler ' * 100 + 'Check')}),
    (FEATURE_QUESTION, {FEATURES: FEATURES_TEXT.replace('Hooks handle automation.', 'Hooks handle billing.')}),
    (FEATURE_QUESTION, {FEATURES: FEATURES_TEXT.replace('a skill for a deployment workflow', 'a skill for persistent settings')}),
])
def test_authoritative_exact_and_contiguous_support_is_required(question, official_docs):
    assert build_documented_claude_code_answer(question, 'tr', official_docs) is None


def test_english_project_scope_request():
    question = ('How do I share a project-scoped MCP server configuration with my team in Claude Code? '
                'Use official Claude Code documentation.')
    proof = build_documented_claude_code_answer(question, 'en', {MCP: MCP_TEXT})
    assert proof is not None and 'project root' in proof.answer and '.mcp.json' in proof.answer
