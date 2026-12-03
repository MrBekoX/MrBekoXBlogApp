'use client';

import { useRef } from 'react';
import { useReadingTracker } from '@/hooks/use-reading-tracker';

interface PostReadingTrackerProps {
  pathname: string;
  content: string;
  title: string;
  readingTimeMinutes?: number | null;
  children: React.ReactNode;
}

/** Makale gövdesini sarar; Outline + Status Bar için okuma durumunu yayınlar. */
export function PostReadingTracker({
  pathname,
  content,
  title,
  readingTimeMinutes,
  children,
}: PostReadingTrackerProps) {
  const rootRef = useRef<HTMLDivElement>(null);

  useReadingTracker({
    pathname,
    content,
    title,
    readingTimeMinutes,
    rootRef,
  });

  return (
    <div ref={rootRef} data-testid="post-reading-tracker">
      {children}
    </div>
  );
}
