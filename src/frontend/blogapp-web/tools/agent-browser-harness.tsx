'use client';

/** Real React acceptance surface. Only the backend is replaced by a loopback fixture. */
import { useCallback, useEffect } from 'react';
import { createRoot } from 'react-dom/client';
import { useAgentSession, type AgentSubmitRequest } from '../src/hooks/use-agent-session';
import { AgentChatPanel } from '../src/components/agent/agent-chat-panel';
import { AgentChatMarkdown } from '../src/components/agent/agent-chat-markdown';
import { ArticleAgentPanel } from '../src/components/agent/article-agent-panel';
import { AuthSyncProvider } from '../src/components/auth/auth-sync-provider';
import { AUTH_CHANNEL_NAME } from '../src/lib/auth-events';
import { buildAgentRequest } from '../src/lib/agent/topic';
import { validateRestoredRun } from '../src/lib/agent/session-model';
import { useAuthStore } from '../src/stores/auth-store';
import type { AgentRunStatus } from '../src/types/agent';

declare global {
  interface Window {
    agentAcceptanceLogout?: () => Promise<void>;
    agentAcceptance?: {
      phase: string | null;
      active: boolean;
      provisional: boolean;
      verificationUnavailable: boolean;
      answer: string | null;
      announcement: string;
      channel: string;
      waitingInput: boolean;
      submit: () => Promise<boolean>;
      retry: () => Promise<boolean>;
      checkFinal: () => Promise<void>;
    };
  }
}

function AcceptancePanel() {
  const name = new URLSearchParams(location.search).get('case') ?? 'normal';
  const buildRequest = useCallback((input: AgentSubmitRequest) => buildAgentRequest({ ...input,
    language: 'en', topic: 'auto', modePreference: input.modePreference ?? 'auto' }), []);
  const validate = useCallback((status: AgentRunStatus, id: string) =>
    validateRestoredRun(status, id, { topic: 'auto' }).ok, []);
  const session = useAgentSession({ storageKey: `acceptance-${name}`, topic: 'auto', lang: 'en',
    buildRequest, validateRestoredRun: validate, streamLiveAnswer: true });
  const answer = session.activeTurn?.status?.result?.answer ?? session.activeTurn?.status?.result?.report ?? null;
  useEffect(() => {
    window.agentAcceptance = { phase: session.activeTurn?.phase ?? null, active: session.isRunActive,
      provisional: session.activeIsProvisional, answer, announcement: session.announcement, channel: session.channel,
      verificationUnavailable: session.finalVerificationUnavailable,
      waitingInput: session.activeWaitingInput,
      submit: () => session.submit('Please explain this article.', false), retry: session.retryLast,
      checkFinal: session.checkFinalResult };
  });
  return <main>
    <button id="submit" disabled={session.isRunActive} onClick={() => void session.submit('Please explain this article.', false)}>Ask</button>
    <button id="retry" disabled={session.isRunActive} onClick={() => void session.retryLast()}>Retry</button>
    {session.activeWaitingInput && session.activeTurn && (
      <button id="resume" disabled={session.resuming}
        onClick={() => void session.resumeRun(session.activeTurn!.runId, session.steps.at(-1)!.sequence)}>Resume</button>
    )}
    <p id="phase">{session.activeTurn?.phase ?? 'idle'}</p>
    <p id="provisional">{session.activeIsProvisional ? session.t.provisionalTerminalHint : ''}</p>
    <p id="unconfirmed">{session.finalVerificationUnavailable ? session.t.finalVerificationUnavailable : ''}</p>
    <p role="status">{session.announcement}</p>
    <section id="answer">{answer ? <AgentChatMarkdown content={answer} /> : null}</section>
  </main>;
}

const name = new URLSearchParams(location.search).get('case');
const root = createRoot(document.getElementById('root')!);
if (name === 'owner_change') {
  useAuthStore.setState({ user: { id: 'browser-fixture-owner', userName: 'fixture', email: 'fixture@example.invalid',
    fullName: 'Fixture Owner', role: 'Author' }, authStatus: 'authenticated' });
  window.agentAcceptanceLogout = () => new Promise<void>((resolve) => {
    const unsubscribe = useAuthStore.subscribe(({ user }) => {
      if (user) return;
      unsubscribe();
      resolve();
    });
    const channel = new BroadcastChannel(AUTH_CHANNEL_NAME);
    channel.postMessage({ type: 'logout', _tabId: 'browser-fixture-other-tab' });
    channel.close();
  });
  root.render(<AuthSyncProvider><AgentChatPanel lang="en" storageKey="acceptance-owner_change"
    article={{ articleId: 'fixture-article', articleSlug: 'fixture-article' }} /></AuthSyncProvider>);
} else if (name === 'article_scope') {
  root.render(<ArticleAgentPanel articleId="fixture-article" articleSlug="fixture-article" />);
} else {
  root.render(<AcceptancePanel />);
}
