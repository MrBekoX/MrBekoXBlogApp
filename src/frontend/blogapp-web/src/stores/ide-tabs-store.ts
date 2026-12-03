import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';

export interface IdeTab {
  href: string;
  label: string;
}

const MAX_TABS = 8;
const STORAGE_KEY = 'mrbekox-ide-tabs';

interface IdeTabsState {
  tabs: IdeTab[];
  openTab: (tab: IdeTab) => void;
  closeTab: (href: string) => string | null;
  clearTabs: () => void;
}

function upsertTab(tabs: IdeTab[], tab: IdeTab): IdeTab[] {
  const without = tabs.filter((entry) => entry.href !== tab.href);
  const next = [...without, tab];
  if (next.length <= MAX_TABS) return next;
  return next.slice(next.length - MAX_TABS);
}

export const useIdeTabsStore = create<IdeTabsState>()(
  persist(
    (set, get) => ({
      tabs: [],

      openTab: (tab) => {
        const href = tab.href.trim();
        const label = tab.label.trim();
        if (!href || !label) return;
        set({ tabs: upsertTab(get().tabs, { href, label }) });
      },

      closeTab: (href) => {
        const tabs = get().tabs;
        const index = tabs.findIndex((tab) => tab.href === href);
        if (index < 0) return null;

        const next = tabs.filter((tab) => tab.href !== href);
        set({ tabs: next });

        if (next.length === 0) return '/';
        if (index >= next.length) return next[next.length - 1]?.href ?? '/';
        return next[index]?.href ?? '/';
      },

      clearTabs: () => set({ tabs: [] }),
    }),
    {
      name: STORAGE_KEY,
      storage: createJSONStorage(() => {
        if (typeof window === 'undefined') {
          return {
            getItem: () => null,
            setItem: () => undefined,
            removeItem: () => undefined,
          };
        }
        return sessionStorage;
      }),
      partialize: (state) => ({ tabs: state.tabs }),
    },
  ),
);
