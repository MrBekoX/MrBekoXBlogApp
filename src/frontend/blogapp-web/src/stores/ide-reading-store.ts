import { create } from 'zustand';
import type { MarkdownHeading } from '@/lib/markdown-headings';

export type IdeReadingMode = 'post' | 'page' | 'idle';

interface IdeReadingState {
  pathname: string | null;
  mode: IdeReadingMode;
  title: string | null;
  headings: MarkdownHeading[];
  activeHeadingId: string | null;
  /** Outline tıklaması sonrası observer'ın hemen ezmesini engeller (ms epoch). */
  activeHeadingPinnedUntil: number;
  progressPercent: number;
  wordCount: number;
  readingTimeMinutes: number;
  setDocument: (input: {
    pathname: string;
    mode: IdeReadingMode;
    title?: string | null;
    headings?: MarkdownHeading[];
    wordCount?: number;
    readingTimeMinutes?: number;
  }) => void;
  setActiveHeading: (id: string | null, options?: { pinMs?: number }) => void;
  setProgress: (percent: number) => void;
  clear: () => void;
}

const initialState = {
  pathname: null as string | null,
  mode: 'idle' as IdeReadingMode,
  title: null as string | null,
  headings: [] as MarkdownHeading[],
  activeHeadingId: null as string | null,
  activeHeadingPinnedUntil: 0,
  progressPercent: 0,
  wordCount: 0,
  readingTimeMinutes: 0,
};

export const useIdeReadingStore = create<IdeReadingState>()((set) => ({
  ...initialState,

  setDocument: ({ pathname, mode, title, headings, wordCount, readingTimeMinutes }) =>
    set({
      pathname,
      mode,
      title: title ?? null,
      headings: headings ?? [],
      activeHeadingId: null,
      activeHeadingPinnedUntil: 0,
      progressPercent: 0,
      wordCount: wordCount ?? 0,
      readingTimeMinutes: readingTimeMinutes ?? 0,
    }),

  setActiveHeading: (id, options) =>
    set((state) => {
      const pinMs = options?.pinMs ?? 0;
      if (pinMs > 0) {
        return {
          activeHeadingId: id,
          activeHeadingPinnedUntil: Date.now() + pinMs,
        };
      }
      if (Date.now() < state.activeHeadingPinnedUntil) {
        return state;
      }
      return { activeHeadingId: id };
    }),

  setProgress: (percent) =>
    set({
      progressPercent: Math.max(0, Math.min(100, Math.round(percent))),
    }),

  clear: () => set(initialState),
}));
