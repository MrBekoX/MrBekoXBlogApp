'use client';

/**
 * Makale agent paneli — ortak AgentChatPanel'in makale bağlamı veren ince sarmalayıcısı.
 *
 * Props ve yerleşim değişmedi (posts/[slug]/page.tsx aynen kullanır). Ek olarak:
 * - "Konu" seçici (Otomatik / Who am I · configured author) "Çalışma tercihi"
 *   seçicisinden AYRIDIR. Konu değişimi yeni sohbet bağlamıdır: sohbet alt ağacı
 *   konu başına yeniden kurulur (yeni conversationId);
 *   seçici bu alt ağacın DIŞINDA olduğundan klavye odağı korunur. Çalışma
 *   sürerken konu değiştirilemez.
 * - who_am_i'de makale bağlamı kutusu ve "Derin araştırma" düğmesi gösterilmez;
 *   istek articleId/selectedText taşımaz.
 * - Oturum makale açıkken bellekte kalır. Önceki sürümlerin bu makaleye ait
 *   çalışma kimlikleri açılışta tarayıcı depolamasından temizlenir.
 */

import { useEffect, useId, useMemo, useState } from 'react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { agentTexts, agentTopicTexts } from '@/lib/agent-i18n';
import { normalizeTopic } from '@/lib/agent/topic';
import { clearObsoleteArticleRuns, getBrowserStorage } from '@/lib/agent/storage';
import type { RestoreScope } from '@/lib/agent/session-model';
import { useAgentLang } from '@/hooks/use-agent-lang';
import type { AgentConversationTopic } from '@/types/agent';
import { AgentChatPanel } from './agent-chat-panel';

interface ArticleAgentPanelProps {
  /** Panelin bağlandığı makale (AÇIK bağlam tercihi için). */
  articleId: string;
  articleSlug: string;
  layout?: 'sidebar';
}

export function ArticleAgentPanel({ articleId, articleSlug, layout }: ArticleAgentPanelProps) {
  const lang = useAgentLang();
  const t = agentTexts[lang];
  const inSidebar = layout === 'sidebar';
  const topicSelectId = useId();
  const topicHintId = useId();

  const [topic, setTopic] = useState<AgentConversationTopic>('auto');
  const [runActive, setRunActive] = useState(false);
  const [topicNotice, setTopicNotice] = useState('');

  const topicTexts = agentTopicTexts(lang, topic);
  const restoreScope = useMemo<RestoreScope>(() => ({ topic, articleId }), [topic, articleId]);
  const article = useMemo(() => ({ articleId, articleSlug }), [articleId, articleSlug]);

  useEffect(() => {
    const storage = getBrowserStorage();
    if (storage) clearObsoleteArticleRuns(storage, articleId);
  }, [articleId]);

  const changeTopic = (value: string) => {
    const next = normalizeTopic(value);
    if (runActive || next === topic) return;
    setRunActive(false);
    setTopic(next);
    setTopicNotice(t.topicChanged);
  };

  return (
    <Card
      className={inSidebar
        ? 'min-h-0 flex-1 gap-3 rounded-none border-0 bg-transparent py-3 shadow-none'
        : 'border-ide-border bg-black/20'}
      data-testid="agent-panel"
      data-topic={topic}
    >
      <CardHeader className={inSidebar ? 'shrink-0 gap-1 px-3' : undefined}>
        <CardTitle className="text-lg text-white">{topicTexts.title}</CardTitle>
        <CardDescription>{topicTexts.description}</CardDescription>
      </CardHeader>
      <CardContent className={inSidebar ? 'flex min-h-0 flex-1 flex-col gap-3 px-3' : 'space-y-4'}>
        {/* Konu seçimi: kaynak kapsamı (çalışma derinliğinden ayrı kavram) */}
        <div className="shrink-0 space-y-1">
          <Label htmlFor={topicSelectId} className="text-xs text-gray-400">
            {t.topicLabel}
          </Label>
          <select
            id={topicSelectId}
            value={topic}
            onChange={(event) => changeTopic(event.target.value)}
            disabled={runActive}
            aria-describedby={topicHintId}
            className="w-full rounded border border-ide-border bg-black/30 px-2 py-2 text-sm text-gray-200 disabled:cursor-not-allowed disabled:opacity-60 sm:max-w-sm"
          >
            <option value="auto">{t.topicAuto}</option>
            <option value="who_am_i">{t.topicWhoAmI}</option>
          </select>
          <p id={topicHintId} className="text-[10px] text-gray-600">
            {runActive ? t.topicLockedHint : t.topicHint}
          </p>
          <div aria-live="polite" role="status" className="sr-only">
            {topicNotice}
          </div>
        </div>

        <AgentChatPanel
          key={`${articleId}:${topic}`}
          lang={lang}
          topic={topic}
          restoreScope={restoreScope}
          article={article}
          onRunActiveChange={setRunActive}
          layout={layout}
        />
      </CardContent>
    </Card>
  );
}
