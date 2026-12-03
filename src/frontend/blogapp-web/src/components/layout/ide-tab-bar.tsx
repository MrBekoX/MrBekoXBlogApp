'use client';

import { usePathname, useRouter } from 'next/navigation';
import { FileText, Terminal, X } from 'lucide-react';
import { getTabLabel } from '@/lib/ide-tab-label';
import { useIdeTabsStore } from '@/stores/ide-tabs-store';

interface IdeTabBarProps {
  isTerminalOpen?: boolean;
  onTerminalToggle?: () => void;
}

export function IdeTabBar({ isTerminalOpen = false, onTerminalToggle }: IdeTabBarProps) {
  const pathname = usePathname();
  const router = useRouter();
  const tabs = useIdeTabsStore((s) => s.tabs);
  const closeTab = useIdeTabsStore((s) => s.closeTab);
  const activeLabel = getTabLabel(pathname);

  const visibleTabs =
    tabs.length > 0
      ? tabs
      : pathname
        ? [{ href: pathname, label: activeLabel }]
        : [];

  const handleClose = (event: React.MouseEvent, href: string) => {
    event.preventDefault();
    event.stopPropagation();
    const nextHref = closeTab(href);
    if (pathname === href && nextHref) {
      router.push(nextHref);
    }
  };

  return (
    <div
      className="flex bg-ide-sidebar h-9 border-b border-ide-border items-center shrink-0 overflow-x-auto ide-scrollbar"
      data-testid="ide-tab-bar"
    >
      {visibleTabs.map((tab) => {
        const active = tab.href === pathname;
        return (
          <div
            key={tab.href}
            className={`group flex items-center h-full border-r border-ide-border font-mono ${
              active
                ? 'bg-ide-bg text-gray-300 border-t-2 border-t-ide-primary'
                : 'text-gray-500 opacity-70 hover:opacity-100 hover:text-gray-300'
            }`}
          >
            <button
              type="button"
              onClick={() => router.push(tab.href)}
              className="h-full px-3 flex items-center gap-2 text-xs max-w-[200px]"
              title={tab.label}
            >
              <FileText
                className={`w-3.5 h-3.5 shrink-0 ${active ? 'text-ide-primary' : 'text-gray-600'}`}
              />
              <span className="truncate">{tab.label}</span>
            </button>
            {tabs.length > 0 && (
              <button
                type="button"
                onClick={(event) => handleClose(event, tab.href)}
                className="pr-2 pl-0.5 py-1 text-gray-600 hover:text-red-400 opacity-0 group-hover:opacity-100 focus:opacity-100 transition-opacity"
                aria-label={`${tab.label} sekmesini kapat`}
                title="Kapat"
              >
                <X className="w-3 h-3" />
              </button>
            )}
          </div>
        );
      })}

      <button
        onClick={onTerminalToggle}
        className={`px-4 flex items-center text-xs gap-2 transition-all border-r border-ide-border h-full font-mono shrink-0 ${
          isTerminalOpen
            ? 'bg-ide-bg text-ide-primary border-t-2 border-t-ide-primary'
            : 'text-gray-500 opacity-60 hover:opacity-100 hover:text-gray-300'
        }`}
      >
        <Terminal className="w-3.5 h-3.5 shrink-0" />
        <span>terminal.sh</span>
      </button>
    </div>
  );
}
