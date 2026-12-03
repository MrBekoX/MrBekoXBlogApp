'use client';

import { ReactNode, useEffect } from 'react';
import { SidebarProvider } from './ide-sidebar-context';
import { MobileSidebarLeft } from './ide-mobile-sidebar-left';
import { MobileSidebarRight } from './ide-mobile-sidebar-right';
import { IdeTitleBar } from './ide-title-bar';
import { IdeStatusBar } from './ide-status-bar';
import { IdeEditorArea } from './ide-editor-area';
import { IdeTabSync } from './ide-tab-sync';

interface IdeLayoutWrapperProps {
  leftSidebar: ReactNode;
  rightSidebar: ReactNode;
  children: ReactNode;
}

export function IdeLayoutWrapper({ leftSidebar, rightSidebar, children }: IdeLayoutWrapperProps) {
  // IDE chrome h-screen; document/html scroll'u kapat (hash / router kaymasını önler).
  useEffect(() => {
    const html = document.documentElement;
    const { body } = document;
    const prevHtmlOverflow = html.style.overflow;
    const prevBodyOverflow = body.style.overflow;
    const prevHtmlHeight = html.style.height;
    const prevBodyHeight = body.style.height;
    html.style.overflow = 'hidden';
    body.style.overflow = 'hidden';
    html.style.height = '100%';
    body.style.height = '100%';
    html.scrollTop = 0;
    body.scrollTop = 0;
    return () => {
      html.style.overflow = prevHtmlOverflow;
      body.style.overflow = prevBodyOverflow;
      html.style.height = prevHtmlHeight;
      body.style.height = prevBodyHeight;
    };
  }, []);

  return (
    <SidebarProvider>
      <div className="flex flex-col h-screen overflow-hidden border border-ide-border bg-ide-bg text-gray-400 font-mono selection:bg-ide-primary selection:text-black">
        {/* CRT scanlines overlay */}
        <div className="scanlines" aria-hidden="true" />
        <IdeTabSync />

        {/* Title bar */}
        <IdeTitleBar />

        {/* Main 3-column layout */}
        <div className="flex flex-1 overflow-hidden">
          {/* Left sidebar — file explorer */}
          <MobileSidebarLeft>
            {leftSidebar}
          </MobileSidebarLeft>

          {/* Editor area — manages tab bar + content + terminal panel */}
          <IdeEditorArea>{children}</IdeEditorArea>

          {/* Right sidebar — inspector */}
          <MobileSidebarRight>
            {rightSidebar}
          </MobileSidebarRight>
        </div>

        {/* Status bar */}
        <IdeStatusBar />
      </div>
    </SidebarProvider>
  );
}
