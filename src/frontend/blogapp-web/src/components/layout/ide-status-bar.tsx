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
      className="h-6 bg-ide-primary flex items-center justify-between px-3 text-[10px] font-bold text-black shrink-0 font-mono"
      data-testid="ide-status-bar"
    >
      <div className="flex items-center divide-x divide-black/20">
        <div className="flex items-center gap-1.5 pr-3">
          <span>⑂</span>
          <span>main*</span>
        </div>
        <div className="flex items-center gap-1.5 px-3">
          <span>⟳</span>
          <span>{isReading ? `Reading ${progressPercent}%` : 'Synchronized'}</span>
        </div>
        {isReading && activeHeading && (
          <div className="hidden sm:flex items-center gap-1.5 px-3 max-w-[220px]">
            <span className="truncate">§ {activeHeading.text}</span>
          </div>
        )}
      </div>

      <div className="flex items-center divide-x divide-black/20">
        {isReading ? (
          <>
            <div className="px-3" data-testid="status-reading-progress">
              {progressPercent}%
            </div>
            <div className="px-3" data-testid="status-reading-time">
              {readingTimeMinutes} dk
            </div>
            <div className="px-3" data-testid="status-word-count">
              {wordCount} kelime
            </div>
          </>
        ) : (
          <>
            <div className="px-3">Ready</div>
            <div className="px-3">UTF-8</div>
          </>
        )}
        <div className="pl-3 flex items-center gap-1">
          <span>⬡</span>
          <span>Markdown</span>
        </div>
      </div>
    </footer>
  );
}
