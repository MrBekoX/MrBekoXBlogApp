'use client';

import { useEffect, useRef, type ReactNode } from 'react';
import { usePathname } from 'next/navigation';
import * as Tabs from '@radix-ui/react-tabs';
import { X } from 'lucide-react';
import { ArticleAgentPanel } from '@/components/agent/article-agent-panel';
import { cn } from '@/lib/utils';
import { useSidebar } from './ide-sidebar-context';

interface MobileSidebarRightProps {
  children: ReactNode;
}

const tabClassName = 'min-h-10 whitespace-nowrap border-b-2 border-transparent px-3 text-[10px] font-bold uppercase tracking-wider text-gray-400 hover:text-white focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ide-primary data-[state=active]:border-ide-primary data-[state=active]:text-ide-primary';

export function MobileSidebarRight({ children }: MobileSidebarRightProps) {
  const {
    articleAgent,
    rightSidebarOpen,
    rightSidebarTab,
    closeRightSidebar,
    selectRightSidebarTab,
  } = useSidebar();
  const pathname = usePathname();
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    closeRightSidebar();
  }, [pathname, closeRightSidebar]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    const desktop = window.matchMedia('(min-width: 64rem)');
    const syncDialog = () => {
      if (rightSidebarOpen && !desktop.matches) {
        if (!dialog.open) dialog.showModal();
      } else if (dialog.open) {
        dialog.close();
      }
    };

    syncDialog();
    desktop.addEventListener('change', syncDialog);
    return () => desktop.removeEventListener('change', syncDialog);
  }, [rightSidebarOpen]);

  return (
    <dialog
      ref={dialogRef}
      role={rightSidebarOpen ? undefined : 'complementary'}
      aria-label="Sağ panel"
      onCancel={(event) => {
        event.preventDefault();
        closeRightSidebar();
      }}
      onClose={(event) => {
        if (!event.currentTarget.open) closeRightSidebar();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) closeRightSidebar();
      }}
      className={cn(
        'fixed inset-y-0 right-0 left-auto m-0 hidden h-dvh max-h-none max-w-none shrink-0 flex-col overflow-hidden border-l border-ide-border bg-ide-sidebar p-0 text-inherit backdrop:bg-black/60 backdrop:backdrop-blur-sm open:flex lg:static lg:flex lg:h-full',
        articleAgent ? 'w-[min(24rem,94vw)] lg:w-80 xl:w-96' : 'w-[min(18rem,92vw)] lg:w-72',
      )}
    >
      <button
        type="button"
        onClick={closeRightSidebar}
        className="absolute top-0 left-0 z-10 flex size-10 items-center justify-center text-gray-400 hover:bg-white/10 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ide-primary lg:hidden"
        aria-label="Close sidebar"
      >
        <X className="size-4" aria-hidden="true" />
      </button>

      {articleAgent ? (
        <Tabs.Root
          value={rightSidebarTab}
          onValueChange={(value) => selectRightSidebarTab(value === 'agent' ? 'agent' : 'info')}
          className="flex min-h-0 flex-1 flex-col"
        >
          <Tabs.List aria-label="Makale paneli" className="flex shrink-0 border-b border-ide-border pl-10 lg:pl-0">
            <Tabs.Trigger value="info" className={tabClassName}>INSPECTORS &amp; INFO</Tabs.Trigger>
            <Tabs.Trigger value="agent" className={tabClassName}>AI Agent</Tabs.Trigger>
          </Tabs.List>
          <Tabs.Content
            value="info"
            forceMount
            className="flex min-h-0 flex-1 flex-col data-[state=inactive]:hidden"
          >
            {children}
          </Tabs.Content>
          <Tabs.Content
            value="agent"
            forceMount
            className="flex min-h-0 flex-1 flex-col data-[state=inactive]:hidden"
          >
            <ArticleAgentPanel
              key={articleAgent.articleId}
              articleId={articleAgent.articleId}
              articleSlug={articleAgent.articleSlug}
              layout="sidebar"
            />
          </Tabs.Content>
        </Tabs.Root>
      ) : (
        <>
          <div className="flex min-h-10 shrink-0 items-center border-b border-ide-border pl-12 text-[10px] font-bold uppercase tracking-widest text-gray-500 lg:pl-3">
            INSPECTORS &amp; INFO
          </div>
          {children}
        </>
      )}
    </dialog>
  );
}
