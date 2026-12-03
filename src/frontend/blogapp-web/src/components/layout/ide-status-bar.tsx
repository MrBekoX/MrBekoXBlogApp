'use client';

import { useIdeReadingStore } from '@/stores/ide-reading-store';

export function IdeStatusBar() {
  const mode = useIdeReadingStore((s) => s.mode);
  const progressPercent = useIdeReadingStore((s) => s.progressPercent);
  const readingTimeMinutes = useIdeReadingStore((s) => s.readingTimeMinutes);
  const wordCount = useIdeReadingStore((s) => s.wordCount);
  const activeHeadingId = useIdeReadingStore((s) => s.activeHeadingId);
  const headings = useIdeReadingStore((s) => s.headings);

  const activeHeading = headings.find((h) => h.id === activeHeadingId);
  const isReading = mode === 'post';

  return (
    <footer
      className="h-7 sm:h-6 bg-ide-primary flex items-center justify-between gap-2 px-2 sm:px-3 text-[10px] font-bold text-black shrink-0 font-mono overflow-hidden whitespace-nowrap"
      data-testid="ide-status-bar"
    >
      <div className="flex min-w-0 items-center divide-x divide-black/20">
        <div className="hidden sm:flex items-center gap-1.5 pr-2 sm:pr-3 shrink-0">
          <span>⑂</span>
          <span className="hidden md:inline">main*</span>
        </div>
        <div className="flex items-center gap-1.5 px-2 sm:px-3 shrink-0">
          <span className="hidden sm:inline">⟳</span>
          <span>
            {isReading ? `Reading ${progressPercent}%` : 'Synchronized'}
          </span>
        </div>
        {isReading && activeHeading && (
          <div className="hidden md:flex items-center gap-1.5 px-3 max-w-[180px] lg:max-w-[220px]">
            <span className="truncate">§ {activeHeading.text}</span>
          </div>
        )}
      </div>

      <div className="flex min-w-0 items-center divide-x divide-black/20 shrink-0">
        {isReading ? (
          <>
            <div
              className="hidden sm:block px-3"
              data-testid="status-reading-progress"
            >
              {progressPercent}%
            </div>
            <div className="px-2 sm:px-3" data-testid="status-reading-time">
              {readingTimeMinutes} dk
            </div>
            <div className="hidden sm:block px-3" data-testid="status-word-count">
              {wordCount} kelime
            </div>
          </>
        ) : (
          <>
            <div className="px-2 sm:px-3">Ready</div>
            <div className="hidden sm:block px-3">UTF-8</div>
          </>
        )}
        <div className="hidden md:flex pl-3 items-center gap-1">
          <span>⬡</span>
          <span>Markdown</span>
        </div>
      </div>
    </footer>
  );
}
