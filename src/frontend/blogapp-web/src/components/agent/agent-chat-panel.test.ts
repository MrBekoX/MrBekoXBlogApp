import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { agentTexts } from '@/lib/agent-i18n';
import type { AgentRunResult } from '@/types/agent';
import { AgentChatPanel } from './agent-chat-panel';

const fixture = vi.hoisted(() => ({ result: null as AgentRunResult | null }));

vi.mock('@/stores/auth-store', () => ({ useAuthStore: () => undefined }));
vi.mock('@/lib/agent-api', () => ({ agentApi: {} }));
vi.mock('@/hooks/use-agent-session', () => ({
  useAgentSession: () => {
    const turn = {
      runId: 'failed-run', question: 'Bu yazı ne anlatıyor?', phase: 'failed',
      status: { status: 'Failed', result: fixture.result },
    };
    return {
      turns: [turn], steps: [], stepsOpen: false, activeTurn: turn, channel: 'connecting',
      isRunActive: false, activeIsProvisional: false, finalVerificationUnavailable: false,
    };
  },
}));

const renderPanel = () => renderToStaticMarkup(createElement(AgentChatPanel, {
  lang: 'tr', topic: 'auto', restoreScope: { topic: 'auto' },
}));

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
