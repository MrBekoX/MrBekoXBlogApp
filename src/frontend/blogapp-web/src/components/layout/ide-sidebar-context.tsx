'use client';

import { createContext, useContext, useState, useCallback, ReactNode } from 'react';
import { usePathname } from 'next/navigation';

export type RightSidebarTab = 'info' | 'agent';

interface ArticleAgentTarget {
  pathname: string;
  articleId: string;
  articleSlug: string;
}

interface SidebarContextType {
  leftSidebarOpen: boolean;
  rightSidebarOpen: boolean;
  toggleLeftSidebar: () => void;
  toggleRightSidebar: () => void;
  closeLeftSidebar: () => void;
  closeRightSidebar: () => void;
  articleAgent: ArticleAgentTarget | null;
  rightSidebarTab: RightSidebarTab;
  registerArticleAgent: (target: ArticleAgentTarget) => () => void;
  selectRightSidebarTab: (tab: RightSidebarTab) => void;
  openArticleAgent: () => void;
}

const SidebarContext = createContext<SidebarContextType | null>(null);

export function useSidebar() {
  const context = useContext(SidebarContext);
  if (!context) {
    throw new Error('useSidebar must be used within SidebarProvider');
  }
  return context;
}

export function SidebarProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [leftSidebarOpen, setLeftSidebarOpen] = useState(false);
  const [rightSidebarOpen, setRightSidebarOpen] = useState(false);
  const [agentTarget, setAgentTarget] = useState<ArticleAgentTarget | null>(null);
  const [agentTabPath, setAgentTabPath] = useState<string | null>(null);
  const articleAgent = agentTarget?.pathname === pathname ? agentTarget : null;
  const rightSidebarTab = articleAgent && agentTabPath === pathname ? 'agent' : 'info';

  const toggleLeftSidebar = useCallback(() => {
    setLeftSidebarOpen((prev) => !prev);
  }, []);

  const toggleRightSidebar = useCallback(() => {
    setRightSidebarOpen((prev) => !prev);
  }, []);

  const closeLeftSidebar = useCallback(() => {
    setLeftSidebarOpen(false);
  }, []);

  const closeRightSidebar = useCallback(() => {
    setRightSidebarOpen(false);
  }, []);

  const registerArticleAgent = useCallback((target: ArticleAgentTarget) => {
    setAgentTarget(target);
    return () => {
      setAgentTarget((current) => current === target ? null : current);
      setAgentTabPath((current) => current === target.pathname ? null : current);
    };
  }, []);

  const selectRightSidebarTab = useCallback((tab: RightSidebarTab) => {
    setAgentTabPath(tab === 'agent' ? pathname : null);
  }, [pathname]);

  const openArticleAgent = useCallback(() => {
    selectRightSidebarTab('agent');
    setRightSidebarOpen(true);
  }, [selectRightSidebarTab]);

  return (
    <SidebarContext.Provider
      value={{
        leftSidebarOpen,
        rightSidebarOpen,
        toggleLeftSidebar,
        toggleRightSidebar,
        closeLeftSidebar,
        closeRightSidebar,
        articleAgent,
        rightSidebarTab,
        registerArticleAgent,
        selectRightSidebarTab,
        openArticleAgent,
      }}
    >
      {children}
    </SidebarContext.Provider>
  );
}
