'use client';

import type { MouseEvent } from 'react';
import Link from 'next/link';
import { Github, Linkedin } from 'lucide-react';
import { scrollElementIntoNearestScroller } from '@/lib/find-scroll-parent';
import { GITHUB_URL, LINKEDIN_URL } from '@/lib/site-config';
import { useIdeReadingStore } from '@/stores/ide-reading-store';
import { useSidebar } from './ide-sidebar-context';
import type { Tag } from '@/types';

const TAG_COLORS = [
  'bg-blue-500/10 text-blue-400 border-blue-500/20',
  'bg-yellow-500/10 text-yellow-400 border-yellow-500/20',
  'bg-green-500/10 text-green-400 border-green-500/20',
  'bg-purple-500/10 text-purple-400 border-purple-500/20',
  'bg-red-500/10 text-red-400 border-red-500/20',
  'bg-cyan-500/10 text-cyan-400 border-cyan-500/20',
  'bg-orange-500/10 text-orange-400 border-orange-500/20',
  'bg-pink-500/10 text-pink-400 border-pink-500/20',
];

interface IdeInspectorClientProps {
  tags: Tag[];
}

export function IdeInspectorClient({ tags }: IdeInspectorClientProps) {
  const mode = useIdeReadingStore((s) => s.mode);
  const headings = useIdeReadingStore((s) => s.headings);
  const activeHeadingId = useIdeReadingStore((s) => s.activeHeadingId);
  const progressPercent = useIdeReadingStore((s) => s.progressPercent);
  const readingTimeMinutes = useIdeReadingStore((s) => s.readingTimeMinutes);
  const wordCount = useIdeReadingStore((s) => s.wordCount);
  const title = useIdeReadingStore((s) => s.title);
  const setActiveHeading = useIdeReadingStore((s) => s.setActiveHeading);
  const { closeRightSidebar } = useSidebar();

  const jumpToHeading = (headingId: string) => (event: MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    const target = document.getElementById(headingId);
    if (!target) return;
    scrollElementIntoNearestScroller(target);
    setActiveHeading(headingId, { pinMs: 1200 });
    if (typeof window !== 'undefined' && window.history.replaceState) {
      const path = `${window.location.pathname}${window.location.search}`;
      window.history.replaceState(null, '', `${path}#${headingId}`);
    }
    // Mobil drawer makaleyi kapatmasın — Outline tıklanınca paneli kapat.
    if (typeof window !== 'undefined' && window.matchMedia('(max-width: 1023px)').matches) {
      closeRightSidebar();
    }
  };

  const visibleTags = tags.slice(0, 12);
  const socialLinks = [
    { href: GITHUB_URL, icon: Github, label: 'GitHub' },
    { href: LINKEDIN_URL, icon: Linkedin, label: 'LinkedIn' },
  ].filter(({ href }) => Boolean(href));

  const showOutline = mode === 'post' && headings.length > 0;

  return (
    <aside className="w-full max-w-72 lg:w-72 bg-ide-sidebar border-l border-ide-border flex flex-col shrink-0 h-full">
      <div className="p-3 pl-12 lg:pl-3 uppercase text-[10px] font-bold tracking-widest text-gray-500 border-b border-ide-border/50 font-mono">
        Inspector &amp; Info
      </div>

      <div className="flex-1 overflow-y-auto ide-scrollbar p-4 space-y-6">
        {showOutline ? (
          <div className="space-y-3" data-testid="ide-outline">
            <div className="text-[10px] text-gray-500 font-bold uppercase flex items-center justify-between font-mono">
              <span>Outline</span>
              <span className="text-ide-primary normal-case tracking-normal">
                {progressPercent}%
              </span>
            </div>

            {title && (
              <p className="text-[11px] text-gray-400 line-clamp-2 font-mono leading-snug">
                {title}
              </p>
            )}

            <div className="bg-black/20 rounded p-3 border border-ide-border space-y-2 font-mono">
              <div className="flex justify-between text-xs">
                <span className="opacity-60">Okuma</span>
                <span className="text-ide-primary">{progressPercent}%</span>
              </div>
              <div className="w-full bg-gray-900 h-1.5 rounded-full overflow-hidden">
                <div
                  className="bg-ide-primary h-full transition-[width] duration-150"
                  style={{ width: `${progressPercent}%` }}
                />
              </div>
              <div className="flex justify-between text-xs mt-2">
                <span className="opacity-60">Süre</span>
                <span className="text-gray-300">{readingTimeMinutes} dk</span>
              </div>
              <div className="flex justify-between text-xs">
                <span className="opacity-60">Kelime</span>
                <span className="text-gray-300">{wordCount}</span>
              </div>
            </div>

            <nav aria-label="İçindekiler" className="space-y-0.5">
              {headings.map((heading) => {
                const active = heading.id === activeHeadingId;
                return (
                  <a
                    key={heading.id}
                    href={`#${heading.id}`}
                    onClick={jumpToHeading(heading.id)}
                    className={`block rounded px-2 py-1 text-[11px] font-mono transition-colors ${
                      active
                        ? 'bg-ide-primary/15 text-ide-primary border border-ide-primary/40'
                        : 'text-gray-500 hover:text-gray-200 hover:bg-white/5 border border-transparent'
                    }`}
                    style={{ paddingLeft: `${(heading.level - 1) * 0.65 + 0.5}rem` }}
                  >
                    {heading.text}
                  </a>
                );
              })}
            </nav>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="text-[10px] text-gray-500 font-bold uppercase flex items-center justify-between font-mono">
              <span>System Stats</span>
              <span className="text-green-500">Stable</span>
            </div>
            <div className="bg-black/20 rounded p-3 border border-ide-border space-y-2 font-mono">
              <div className="flex justify-between text-xs">
                <span className="opacity-60">Panel</span>
                <span className="text-ide-primary">Explorer</span>
              </div>
              <div className="flex justify-between text-xs mt-2">
                <span className="opacity-60">Mode</span>
                <span className="text-gray-300">Browse</span>
              </div>
            </div>
          </div>
        )}

        {socialLinks.length > 0 && (
          <div className="space-y-3">
            <div className="text-[10px] text-gray-500 font-bold uppercase font-mono">
              Quick Actions
            </div>
            <div className="grid grid-cols-1 gap-2">
              {socialLinks.map(({ href, icon: Icon, label }) => (
                <a
                  key={label}
                  href={href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-3 p-2 rounded bg-white/5 hover:bg-white/10 text-xs transition-colors border border-ide-border/50 text-gray-400 hover:text-white font-mono"
                >
                  <Icon className="w-4 h-4 text-gray-500 shrink-0" />
                  {label}
                </a>
              ))}
            </div>
          </div>
        )}

        {visibleTags.length > 0 && (
          <div className="space-y-3">
            <div className="text-[10px] text-gray-500 font-bold uppercase font-mono">
              Active Tags
            </div>
            <div className="flex flex-wrap gap-1.5">
              {visibleTags.map((tag, i) => (
                <Link
                  key={tag.id}
                  href={`/posts?tagId=${tag.id}`}
                  className={`px-2 py-0.5 border text-[10px] rounded font-mono transition-opacity hover:opacity-80 ${
                    TAG_COLORS[i % TAG_COLORS.length]
                  }`}
                >
                  {tag.name}
                </Link>
              ))}
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}
