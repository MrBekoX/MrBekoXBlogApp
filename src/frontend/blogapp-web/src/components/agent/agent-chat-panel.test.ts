import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { UseAgentSessionOptions } from '@/hooks/use-agent-session';
import { agentStepKindLabels, agentTexts } from '@/lib/agent-i18n';
import type { AgentRunEvent, AgentRunResult } from '@/types/agent';
import { AgentChatPanel } from './agent-chat-panel';
import { buildAgentSteps } from './agent-steps-model';
import { ArticleAgentPanel } from './article-agent-panel';

const fixture = vi.hoisted(() => ({
  phase: 'failed' as 'failed' | 'completed' | 'started' | 'cancelled',
  result: null as AgentRunResult | null,
  events: [] as AgentRunEvent[],
  error: null as string | null,
  buildRequest: null as UseAgentSessionOptions['buildRequest'] | null,
}));

vi.mock('@/stores/auth-store', () => ({ useAuthStore: () => undefined }));
vi.mock('@/lib/agent-api', () => ({ agentApi: {} }));
vi.mock('@/hooks/use-agent-session', () => ({
  useAgentSession: ({ buildRequest }: UseAgentSessionOptions) => {
    fixture.buildRequest = buildRequest;
    const active = fixture.phase === 'started';
    const turn = {
      runId: 'fixture-run', question: 'Bu yazı ne anlatıyor?', phase: fixture.phase,
      status: { result: fixture.result, selectedMode: fixture.result?.selectedMode },
    };
    return {
      turns: [turn],
      steps: buildAgentSteps(fixture.events), stepsOpen: true, activeTurn: turn, channel: 'connecting',
      error: fixture.error, activeWaitingInput: active, isRunActive: active,
      activeIsProvisional: false, finalVerificationUnavailable: false,
    };
  },
}));

const renderPanel = () => renderToStaticMarkup(createElement(AgentChatPanel, {
  lang: 'tr', article: { articleId: 'current-article', articleSlug: 'current-article-slug' },
}));

beforeEach(() => {
  fixture.phase = 'failed';
  fixture.result = null;
  fixture.events = [];
  fixture.error = null;
});

describe('article Agent scope', () => {
  const renderArticle = () => renderToStaticMarkup(createElement(ArticleAgentPanel, {
    articleId: 'current-article',
    articleSlug: 'current-article-slug',
  }));

  it('explains the current-article scope and offers only article answer modes', () => {
    const html = renderArticle();
    expect(html).toContain('Yalnızca bu yazının içeriğine dayanarak yanıt verir.');
    expect(html).not.toContain('value="who_am_i"');
    expect(html).not.toContain('value="deep_research"');
    expect(html).not.toContain('type="checkbox"');
    expect(html).not.toContain('Derin araştırma');
    expect(html).toContain('value="fast"');
    expect(html).toContain('value="analysis"');
  });

  it('binds all new submissions and stale research retry requests to the current article', () => {
    renderArticle();
    const buildRequest = fixture.buildRequest!;
    const input = { question: 'Bu yazı ne anlatıyor?', idempotencyKey: '1', conversationId: 'current-chat' };
    expect(buildRequest({ ...input, deepResearch: false, modePreference: 'analysis' })).toMatchObject({
      ok: true,
      endpoint: 'messages',
      body: { articleId: 'current-article', conversationTopic: 'auto', modePreference: 'analysis' },
    });
    expect(buildRequest({ ...input, deepResearch: true, modePreference: 'deep_research' })).toMatchObject({
      ok: true,
      endpoint: 'messages',
      body: { articleId: 'current-article', conversationTopic: 'auto', modePreference: 'auto' },
    });
  });

  it('shows the completed out-of-scope answer without interpreting the wire mode as a choice', () => {
    fixture.phase = 'completed';
    fixture.events = [{
      messageType: 'agent.run.completed', messageId: 'completed-1', eventSequence: 1, occurredAt: '2026-01-01T00:00:00Z',
    }];
    fixture.result = {
      status: 'Completed', selectedMode: 'fast', sourceScope: 'general', citations: [],
      answer: 'Sadece bu makale bağlamındaki sorulara cevap verebilirim.',
    };
    const html = renderArticle();
    expect(html).toContain(fixture.result.answer);
    expect(html).toContain(agentStepKindLabels.tr.completed);
    expect(html).not.toContain(agentStepKindLabels.tr.mode_selected);
    expect(html).not.toContain(' · fast');
  });

  it('lets the user cancel a waiting legacy run and ask a new article question after cancellation', () => {
    fixture.phase = 'started';
    fixture.events = [
      { messageType: 'agent.action.proposed', messageId: 'proposed-1', eventSequence: 1, occurredAt: '2026-01-01T00:00:00Z' },
      { messageType: 'agent.run.needs_input', messageId: 'needs-input-2', eventSequence: 2, occurredAt: '2026-01-01T00:00:01Z' },
    ];
    fixture.error = 'İptal isteği gönderilemedi.';
    const waitingHtml = renderArticle();
    expect(waitingHtml).not.toContain(agentTexts.tr.resumeAction);
    expect(waitingHtml).not.toContain(agentStepKindLabels.tr.action_proposed);
    expect(waitingHtml).toContain(agentTexts.tr.cancel);
    expect(waitingHtml).toContain('Yeni bir soru sormak için bekleyen çalışmayı iptal edin.');
    expect(waitingHtml).toContain(fixture.error);
    expect(waitingHtml).not.toContain('<textarea');

    fixture.phase = 'cancelled';
    fixture.error = null;
    expect(renderArticle()).toContain('<textarea');
  });
});

describe('failed agent result', () => {
  it.each([null, { status: 'Failed', selectedMode: 'fast', sourceScope: 'article', citations: [] }])(
    'shows a visible failure and retry for result %j', (result) => {
      fixture.result = result;
      const html = renderPanel();
      expect(html).toContain(`>${agentTexts.tr.statusFailed}</p>`);
      expect(html).toContain(agentTexts.tr.retryFailed);
    },
  );

  it('preserves a masked result instead of showing a generic error', () => {
    fixture.result = {
      status: 'Failed', citations: [], unavailableReason: 'profile_updated', answer: 'Masked fixture answer',
    };
    const html = renderPanel();
    expect(html).toContain(agentTexts.tr.unavailableProfileUpdated);
    expect(html).not.toContain('Masked fixture answer');
    expect(html).not.toContain(`>${agentTexts.tr.statusFailed}</p>`);
  });
});
