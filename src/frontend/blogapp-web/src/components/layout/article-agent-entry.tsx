'use client';

import { useEffect } from 'react';
import { MessageSquare } from 'lucide-react';
import { useSidebar } from './ide-sidebar-context';

interface ArticleAgentEntryProps {
  articleId: string;
  articleSlug: string;
}

export function ArticleAgentEntry({ articleId, articleSlug }: ArticleAgentEntryProps) {
  const { registerArticleAgent, openArticleAgent } = useSidebar();

  useEffect(() => registerArticleAgent({
    pathname: `/posts/${encodeURIComponent(articleSlug)}`,
    articleId,
    articleSlug,
  }), [articleId, articleSlug, registerArticleAgent]);

  return (
    <button
      type="button"
      aria-haspopup="dialog"
      onClick={openArticleAgent}
      className="inline-flex min-h-10 items-center gap-2 rounded border border-ide-border px-3 text-xs text-ide-primary hover:border-ide-primary focus-visible:outline-2 focus-visible:outline-ide-primary lg:hidden"
    >
      <MessageSquare className="size-4" aria-hidden="true" />
      Bu yazıya sor
    </button>
  );
}
