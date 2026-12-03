'use client';

import { useEffect, useRef } from 'react';
import { findScrollParent } from '@/lib/find-scroll-parent';
import {
  countWords,
  estimateReadingTimeMinutes,
  extractMarkdownHeadings,
} from '@/lib/markdown-headings';
import { useIdeReadingStore } from '@/stores/ide-reading-store';

export interface UseReadingTrackerOptions {
  pathname: string;
  content: string;
  title?: string;
  readingTimeMinutes?: number | null;
  enabled?: boolean;
  /** Makale gövdesinin sarıldığı kök (başlık id'leri burada aranır). */
  rootRef: React.RefObject<HTMLElement | null>;
}

/**
 * Makale scroll ilerlemesi + IntersectionObserver ile aktif başlık takibi.
 * Sağ panel Outline ve Status Bar aynı store'u okur.
 */
export function useReadingTracker({
  pathname,
  content,
  title,
  readingTimeMinutes,
  enabled = true,
  rootRef,
}: UseReadingTrackerOptions) {
  const setDocument = useIdeReadingStore((s) => s.setDocument);
  const setActiveHeading = useIdeReadingStore((s) => s.setActiveHeading);
  const setProgress = useIdeReadingStore((s) => s.setProgress);
  const clear = useIdeReadingStore((s) => s.clear);
  const headingsRef = useRef(extractMarkdownHeadings(content));

  useEffect(() => {
    if (!enabled) {
      clear();
      return;
    }

    const headings = extractMarkdownHeadings(content);
    headingsRef.current = headings;
    const words = countWords(content);
    const minutes =
      typeof readingTimeMinutes === 'number' && readingTimeMinutes > 0
        ? readingTimeMinutes
        : estimateReadingTimeMinutes(content);

    setDocument({
      pathname,
      mode: 'post',
      title: title ?? null,
      headings,
      wordCount: words,
      readingTimeMinutes: minutes,
    });

    return () => {
      clear();
    };
  }, [pathname, content, title, readingTimeMinutes, enabled, setDocument, clear]);

  useEffect(() => {
    if (!enabled) return;

    const root = rootRef.current;
    if (!root) return;

    const scrollParent = findScrollParent(root) ?? document.documentElement;

    const updateProgress = () => {
      const scrollTop =
        scrollParent === document.documentElement
          ? window.scrollY
          : scrollParent.scrollTop;
      const scrollHeight =
        scrollParent === document.documentElement
          ? document.documentElement.scrollHeight - window.innerHeight
          : scrollParent.scrollHeight - scrollParent.clientHeight;
      if (scrollHeight <= 0) {
        setProgress(100);
        return;
      }
      setProgress((scrollTop / scrollHeight) * 100);
    };

    updateProgress();
    const target: EventTarget =
      scrollParent === document.documentElement ? window : scrollParent;
    target.addEventListener('scroll', updateProgress, { passive: true });
    window.addEventListener('resize', updateProgress);

    return () => {
      target.removeEventListener('scroll', updateProgress);
      window.removeEventListener('resize', updateProgress);
    };
  }, [enabled, pathname, content, rootRef, setProgress]);

  useEffect(() => {
    if (!enabled) return;
    const root = rootRef.current;
    if (!root) return;

    const headingNodes = headingsRef.current
      .map((heading) => root.querySelector<HTMLElement>(`#${CSS.escape(heading.id)}`))
      .filter((node): node is HTMLElement => Boolean(node));

    if (headingNodes.length === 0) return;

    const scrollRoot = findScrollParent(root);
    const visibility = new Map<string, number>();

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          visibility.set(entry.target.id, entry.isIntersecting ? entry.intersectionRatio : 0);
        }
        let bestId: string | null = null;
        let bestRatio = 0;
        for (const [id, ratio] of visibility) {
          if (ratio > bestRatio) {
            bestRatio = ratio;
            bestId = id;
          }
        }
        if (bestId) setActiveHeading(bestId);
      },
      {
        root: scrollRoot,
        rootMargin: '-10% 0px -55% 0px',
        threshold: [0, 0.25, 0.5, 0.75, 1],
      },
    );

    headingNodes.forEach((node) => observer.observe(node));
    return () => observer.disconnect();
  }, [enabled, pathname, content, rootRef, setActiveHeading]);
}
