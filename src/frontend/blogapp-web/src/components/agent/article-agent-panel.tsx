'use client';

import { useEffect } from 'react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { agentTexts } from '@/lib/agent-i18n';
import { clearObsoleteArticleRuns, getBrowserStorage } from '@/lib/agent/storage';
import { useAgentLang } from '@/hooks/use-agent-lang';
import { AgentChatPanel } from './agent-chat-panel';

interface ArticleAgentPanelProps {
  articleId: string;
  articleSlug: string;
  layout?: 'sidebar';
}

export function ArticleAgentPanel({ articleId, articleSlug, layout }: ArticleAgentPanelProps) {
  const lang = useAgentLang();
  const t = agentTexts[lang];
  const inSidebar = layout === 'sidebar';

  useEffect(() => {
    const storage = getBrowserStorage();
    if (storage) clearObsoleteArticleRuns(storage, articleId);
  }, [articleId]);

  return (
    <Card
      className={inSidebar
        ? 'min-h-0 flex-1 gap-3 rounded-none border-0 bg-transparent py-3 shadow-none'
        : 'border-ide-border bg-black/20'}
      data-testid="agent-panel"
    >
      <CardHeader className={inSidebar ? 'shrink-0 gap-1 px-3' : undefined}>
        <CardTitle className="text-lg text-white">{t.panelTitle}</CardTitle>
        <CardDescription>{t.panelDescription}</CardDescription>
      </CardHeader>
      <CardContent className={inSidebar ? 'flex min-h-0 flex-1 flex-col gap-3 px-3' : 'space-y-4'}>
        <AgentChatPanel
          key={articleId}
          lang={lang}
          article={{ articleId, articleSlug }}
          layout={layout}
        />
      </CardContent>
    </Card>
  );
}
