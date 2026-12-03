'use client';

import { useState, useEffect, useRef, useCallback } from 'react';
import { useRouter } from 'next/navigation';
import { X, Minus } from 'lucide-react';
import { API_BASE_URL } from '@/lib/env.client';
import { GITHUB_URL, LINKEDIN_URL, SITE_NAME, AUTHOR_NAME, SITE_URL } from '@/lib/site-config';
import {
  completeTerminalInput,
  parseTerminalCommand,
} from '@/lib/ide-terminal-commands';
import { normalizeAuthorProfile } from '@/lib/author-profile';

/* ─── Output line types ─────────────────────────────────────── */
type LineKind = 'cmd' | 'out' | 'err' | 'blank';

interface OutLine {
  id: number;
  kind: LineKind;
  text: string;
  color?: string;
  href?: string;
}

let _id = 0;
const line = (kind: LineKind, text: string, color?: string, href?: string): OutLine =>
  ({ id: _id++, kind, text, color, href });

const HELP_LINES: OutLine[] = [
  line('out', 'Kullanılabilir komutlar:', 'text-ide-primary'),
  line('blank', ''),
  line('out', '  help          → bu listeyi göster'),
  line('out', '  whoami        → geliştirici hakkında (profil API)'),
  line('out', '  skills        → teknoloji stack'),
  line('out', '  contact       → sosyal linkler'),
  line('out', '  ls            → yazı listesi (API\'den çekilir)'),
  line('out', '  ls posts/     → ↑ aynı'),
  line('out', '  cat <slug>    → yazıya git (ör: cat vim-shortcuts)'),
  line('out', '  grep <terim>  → yazılarda ara (API)'),
  line('out', '  grep -r <t>   → ↑ aynı'),
  line('out', '  stats         → blog istatistikleri'),
  line('out', '  clear         → terminali temizle'),
  line('out', '  exit          → terminali kapat'),
  line('blank', ''),
  line('out', '  Tab           → komut / slug otomatik tamamlama', 'text-gray-500'),
  line('blank', ''),
];

const SKILLS_LINES: OutLine[] = [
  line('out', 'Tech Stack', 'text-ide-primary'),
  line('blank', ''),
  line('out', '  Programlama Dilleri', 'text-white'),
  line('out', '    →  C# · TypeScript · Python · JavaScript'),
  line('blank', ''),
  line('out', '  .NET Ekosistemi', 'text-white'),
  line('out', '    →  ASP.NET Core · Entity Framework Core · MediatR'),
  line('out', '    →  SignalR · Fluent Validation · Auto Mapper'),
  line('blank', ''),
  line('out', '  Frontend Teknolojileri', 'text-white'),
  line('out', '    →  Next.js · React · React Native'),
  line('blank', ''),
  line('out', '  Veritabanları & Önbellekleme', 'text-white'),
  line('out', '    →  PostgreSQL · SQL Server · SQLite · Redis'),
  line('blank', ''),
  line('out', '  Mimari', 'text-white'),
  line('out', '    →  Clean Architecture · N-Tier Architecture'),
  line('blank', ''),
  line('out', '  Bulut & DevOps', 'text-white'),
  line('out', '    →  Docker · Docker Compose · AWS EC2 · Linux · Git'),
  line('blank', ''),
  line('out', '  API & Güvenlik', 'text-white'),
  line('out', '    →  RESTful API · JWT Auth · RBAC · CORS · Rate Limiting'),
  line('blank', ''),
  line('out', '  Gözlemlenebilirlik', 'text-white'),
  line('out', '    →  Serilog · OpenTelemetry'),
  line('blank', ''),
];

const CONTACT_LINES: OutLine[] = [
  line('out', 'Sosyal Linkler', 'text-ide-primary'),
  line('blank', ''),
  ...(GITHUB_URL ? [line('out', `  GitHub    →  ${GITHUB_URL.replace('https://', '')}`, 'text-blue-400', GITHUB_URL)] : []),
  ...(LINKEDIN_URL ? [line('out', `  LinkedIn  →  ${LINKEDIN_URL.replace('https://www.', '')}`, 'text-blue-400', LINKEDIN_URL)] : []),
  line('blank', ''),
];

const WELCOME: OutLine[] = [
  line('out', `${SITE_NAME} IDE v2.0.4 — terminal.sh`, 'text-green-500'),
  line('out', "Type 'help' for available commands. Tab completes.", 'text-gray-600'),
  line('blank', ''),
];

const FALLBACK_WHOAMI: OutLine[] = [
  line('out', AUTHOR_NAME, 'text-white'),
  line('out', 'Backend Developer & AI Enthusiast'),
  line('blank', ''),
  line('out', '  role      →  Software Developer'),
  line('out', '  location  →  Türkiye'),
  line('out', '  focus     →  .NET · Python · AI Agents · Microservices'),
  line('blank', ''),
  line('out', `  profil    →  /about (Who am I · ${AUTHOR_NAME})`, 'text-blue-400', '/about'),
  line('blank', ''),
];

interface IdeTerminalProps {
  onClose: () => void;
}

export function IdeTerminal({ onClose }: IdeTerminalProps) {
  const router = useRouter();
  const [output, setOutput] = useState<OutLine[]>(WELCOME);
  const [input, setInput] = useState('');
  const [history, setHistory] = useState<string[]>([]);
  const [historyIdx, setHistoryIdx] = useState(-1);
  const [isFetching, setIsFetching] = useState(false);
  const [slugCache, setSlugCache] = useState<string[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // Yalnız terminal paneli içinde kaydır; sayfa layout'ını kaydırma.
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'nearest' });
  }, [output]);

  useEffect(() => {
    if (!isFetching) {
      inputRef.current?.focus();
    }
  }, [isFetching]);

  const append = useCallback((lines: OutLine[]) => {
    setOutput((prev) => [...prev, ...lines]);
  }, []);

  const loadSlugCache = useCallback(async (): Promise<string[]> => {
    if (slugCache.length > 0) return slugCache;
    try {
      const res = await fetch(
        `${API_BASE_URL}/posts?status=Published&pageSize=50&sortBy=publishedat&sortDescending=true`,
      );
      if (!res.ok) return [];
      const json = await res.json();
      const posts: Array<{ slug: string }> = json?.data?.items ?? [];
      const slugs = posts.map((p) => p.slug).filter(Boolean);
      setSlugCache(slugs);
      return slugs;
    } catch {
      return [];
    }
  }, [slugCache]);

  const fetchPosts = useCallback(async () => {
    setIsFetching(true);
    append([line('out', 'yazılar yükleniyor...', 'text-gray-600')]);
    try {
      const res = await fetch(
        `${API_BASE_URL}/posts?status=Published&pageSize=20&sortBy=publishedat&sortDescending=true`,
      );
      if (!res.ok) throw new Error('API hatası');
      const json = await res.json();
      const posts: Array<{ title: string; slug: string; publishedAt?: string; createdAt: string }> =
        json?.data?.items ?? [];

      if (!posts.length) {
        append([line('out', 'henüz yayınlanmış yazı yok.', 'text-gray-500')]);
        return;
      }

      setSlugCache(posts.map((p) => p.slug));
      const header: OutLine[] = [
        line('out', `${posts.length} yazı bulundu:`, 'text-ide-primary'),
        line('blank', ''),
      ];
      const rows: OutLine[] = posts.map((p) => {
        const date = p.publishedAt || p.createdAt;
        const d = date ? new Date(date).toLocaleDateString('tr-TR') : '';
        return line(
          'out',
          `  📄  ${p.slug}.md${' '.repeat(Math.max(1, 40 - p.slug.length))}${d}`,
          'text-gray-300',
          `/posts/${p.slug}`,
        );
      });
      append([...header, ...rows, line('blank', '')]);
    } catch {
      append([line('err', 'yazılar alınamadı — API bağlantısını kontrol edin.')]);
    } finally {
      setIsFetching(false);
    }
  }, [append]);

  const fetchStats = useCallback(async () => {
    setIsFetching(true);
    append([line('out', 'istatistikler alınıyor...', 'text-gray-600')]);
    try {
      const res = await fetch(`${API_BASE_URL}/posts?status=Published&pageSize=1`);
      if (!res.ok) throw new Error();
      const json = await res.json();
      const total: number = json?.data?.totalCount ?? 0;

      append([
        line('out', 'Blog İstatistikleri', 'text-ide-primary'),
        line('blank', ''),
        line('out', `  total_posts   →  ${total}`),
        line('out', `  status        →  ● ONLINE`, 'text-green-500'),
        line('out', `  domain        →  ${SITE_URL.replace(/^https?:\/\//, '')}`),
        line('blank', ''),
      ]);
    } catch {
      append([line('err', 'istatistikler alınamadı.')]);
    } finally {
      setIsFetching(false);
    }
  }, [append]);

  const fetchWhoami = useCallback(async () => {
    setIsFetching(true);
    append([line('out', 'profil yükleniyor...', 'text-gray-600')]);
    try {
      const res = await fetch(`${API_BASE_URL}/profile`, { cache: 'no-store' });
      if (!res.ok) throw new Error('profile unavailable');
      const json = await res.json();
      const profile = normalizeAuthorProfile(json?.data ?? json);
      if (!profile) throw new Error('invalid profile');

      const summary = profile.sections[0];
      const bodyPreview = summary?.body
        ?.replace(/[#>*_`]/g, '')
        .replace(/\s+/g, ' ')
        .trim()
        .slice(0, 160);

      append([
        line('out', profile.ownerName || AUTHOR_NAME, 'text-white'),
        line('out', `profil r${profile.revision} · ${profile.contentHash.slice(0, 12)}`, 'text-gray-500'),
        line('blank', ''),
        line('out', `  sections  →  ${profile.sections.length}`),
        line('out', `  language  →  ${profile.language}`),
        ...(bodyPreview ? [line('out', `  summary   →  ${bodyPreview}${(summary?.body.length ?? 0) > 160 ? '…' : ''}`)] : []),
        line('blank', ''),
        ...profile.contactChannels.slice(0, 4).map((channel) =>
          line('out', `  ${channel.label.padEnd(10)}→  ${channel.url.replace(/^https?:\/\//, '')}`, 'text-blue-400', channel.url),
        ),
        line('blank', ''),
        line('out', `  profil    →  /about`, 'text-blue-400', '/about'),
        line('blank', ''),
      ]);
    } catch {
      append([
        line('out', 'profil API kullanılamıyor — yerel özet:', 'text-yellow-500'),
        line('blank', ''),
        ...FALLBACK_WHOAMI,
      ]);
    } finally {
      setIsFetching(false);
    }
  }, [append]);

  const fetchGrep = useCallback(async (term: string) => {
    setIsFetching(true);
    append([line('out', `grep -r "${term}" ./posts/ ...`, 'text-gray-600')]);
    try {
      const res = await fetch(
        `${API_BASE_URL}/posts?status=Published&pageSize=15&searchTerm=${encodeURIComponent(term)}`,
      );
      if (!res.ok) throw new Error('API hatası');
      const json = await res.json();
      const posts: Array<{ title: string; slug: string; excerpt?: string }> =
        json?.data?.items ?? [];
      const total: number = json?.data?.totalCount ?? posts.length;

      if (!posts.length) {
        append([
          line('out', `eşleşme yok: "${term}"`, 'text-red-400'),
          line('blank', ''),
        ]);
        return;
      }

      append([
        line('out', `${total} sonuç:`, 'text-ide-primary'),
        line('blank', ''),
        ...posts.map((p) =>
          line(
            'out',
            `  ${p.slug}.md  —  ${p.title}`,
            'text-gray-300',
            `/posts/${p.slug}`,
          ),
        ),
        line('blank', ''),
      ]);
    } catch {
      append([line('err', 'arama başarısız — API bağlantısını kontrol edin.')]);
    } finally {
      setIsFetching(false);
    }
  }, [append]);

  const execute = useCallback(
    (raw: string) => {
      const parsed = parseTerminalCommand(raw);
      const cmdLine = line('cmd', `$ ${raw.trim()}`);

      if (parsed.kind === 'empty') return;

      setHistory((h) => [raw.trim(), ...h.slice(0, 49)]);
      setHistoryIdx(-1);
      append([cmdLine]);

      switch (parsed.kind) {
        case 'help':
          append(HELP_LINES);
          break;
        case 'whoami':
          void fetchWhoami();
          break;
        case 'skills':
          append(SKILLS_LINES);
          break;
        case 'contact':
          append(CONTACT_LINES);
          break;
        case 'ls':
          void fetchPosts();
          break;
        case 'stats':
          void fetchStats();
          break;
        case 'grep':
          if (!parsed.value) {
            append([
              line('err', 'kullanım: grep <terim>'),
              line('out', '  örnek: grep docker', 'text-gray-600'),
              line('blank', ''),
            ]);
          } else {
            void fetchGrep(parsed.value);
          }
          break;
        case 'cat':
          if (!parsed.value) {
            append([line('err', 'kullanım: cat <slug>')]);
          } else {
            append([line('out', `→ /posts/${parsed.value} sayfasına gidiliyor...`, 'text-ide-primary')]);
            setTimeout(() => {
              document.documentElement.scrollTop = 0;
              document.body.scrollTop = 0;
              void router.push(`/posts/${parsed.value}`, { scroll: false });
            }, 400);
          }
          break;
        case 'clear':
          setOutput([]);
          break;
        case 'exit':
          onClose();
          break;
        case 'unknown':
          append([
            line('err', `komut bulunamadı: ${raw.trim()}`),
            line('out', "  'help' yazarak komut listesine bakabilirsiniz.", 'text-gray-600'),
            line('blank', ''),
          ]);
          break;
        default: {
          const _exhaustive: never = parsed.kind;
          void _exhaustive;
          break;
        }
      }
    },
    [append, fetchPosts, fetchStats, fetchWhoami, fetchGrep, router, onClose],
  );

  const handleTabComplete = async () => {
    const slugs = await loadSlugCache();
    const suggestion = completeTerminalInput(input, slugs);
    if (suggestion) setInput(suggestion);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      execute(input);
      setInput('');
    } else if (e.key === 'Tab') {
      e.preventDefault();
      void handleTabComplete();
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      const next = Math.min(historyIdx + 1, history.length - 1);
      setHistoryIdx(next);
      setInput(history[next] ?? '');
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      const next = Math.max(historyIdx - 1, -1);
      setHistoryIdx(next);
      setInput(next === -1 ? '' : history[next] ?? '');
    }
  };

  return (
    <div
      className="h-[min(13rem,38dvh)] sm:h-52 flex flex-col border-t border-ide-border bg-ide-bg shrink-0 font-mono text-xs"
      data-testid="ide-terminal"
    >
      <div className="h-8 sm:h-7 bg-ide-sidebar border-b border-ide-border flex items-center justify-between px-2 sm:px-3 shrink-0 gap-2">
        <div className="flex items-center gap-2 sm:gap-3 min-w-0">
          <span className="text-[10px] text-gray-500 uppercase tracking-widest shrink-0">Terminal</span>
          <span className="text-[10px] bg-ide-bg border border-ide-border/60 px-2 py-0.5 rounded text-ide-primary truncate">
            terminal.sh
          </span>
        </div>
        <div className="flex items-center gap-0.5 shrink-0">
          <button
            type="button"
            onMouseDown={(e) => e.preventDefault()}
            onPointerDown={(e) => e.preventDefault()}
            onClick={() => {
              void handleTabComplete().finally(() => inputRef.current?.focus());
            }}
            title="Tab tamamla"
            className="sm:hidden min-w-10 min-h-8 px-2 text-[10px] uppercase tracking-wide text-ide-primary border border-ide-primary/40 rounded hover:bg-ide-primary/10"
            data-testid="terminal-tab-complete"
          >
            Tab
          </button>
          <button
            onClick={() => setOutput([])}
            title="Temizle"
            className="min-w-9 min-h-9 sm:min-w-0 sm:min-h-0 sm:p-1 flex items-center justify-center text-gray-600 hover:text-gray-400 transition-colors"
          >
            <Minus className="w-3.5 h-3.5 sm:w-3 sm:h-3" />
          </button>
          <button
            onClick={onClose}
            title="Kapat"
            className="min-w-9 min-h-9 sm:min-w-0 sm:min-h-0 sm:p-1 flex items-center justify-center text-gray-600 hover:text-red-400 transition-colors"
          >
            <X className="w-3.5 h-3.5 sm:w-3 sm:h-3" />
          </button>
        </div>
      </div>

      <div
        className="flex-1 overflow-y-auto overflow-x-hidden ide-scrollbar px-3 py-2 space-y-0.5 cursor-text"
        onClick={() => inputRef.current?.focus()}
      >
        {output.map((l) => {
          if (l.kind === 'blank') return <div key={l.id} className="h-2" />;

          const base =
            l.kind === 'cmd'
              ? 'text-ide-primary'
              : l.kind === 'err'
                ? 'text-red-400'
                : l.color ?? 'text-gray-400';

          if (l.href) {
            return (
              <div key={l.id}>
                <a
                  href={l.href}
                  target={l.href.startsWith('http') ? '_blank' : undefined}
                  rel="noopener noreferrer"
                  className={`${base} hover:underline hover:text-white cursor-pointer block whitespace-pre-wrap break-words`}
                  onClick={(e) => {
                    if (!l.href!.startsWith('http')) {
                      e.preventDefault();
                      router.push(l.href!);
                    }
                  }}
                >
                  {l.text}
                </a>
              </div>
            );
          }

          return (
            <div key={l.id} className={`${base} whitespace-pre-wrap break-words leading-relaxed`}>
              {l.text}
            </div>
          );
        })}

        <div className="flex items-center gap-1.5 pt-0.5">
          <span className="text-ide-primary shrink-0 text-base sm:text-xs">$</span>
          <input
            ref={inputRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={isFetching}
            placeholder={isFetching ? 'bekleniyor...' : ''}
            className="flex-1 min-w-0 bg-transparent text-white outline-none placeholder:text-gray-700 caret-ide-primary text-base sm:text-xs"
            autoComplete="off"
            spellCheck={false}
            enterKeyHint="go"
          />
        </div>

        <div ref={bottomRef} />
      </div>
    </div>
  );
}
