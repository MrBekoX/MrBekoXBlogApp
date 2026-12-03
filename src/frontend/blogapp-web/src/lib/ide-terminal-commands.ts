/**
 * terminal.sh komut ayrıştırma / tamamlama (saf; AI agent komutu yok).
 */

export type TerminalCommandKind =
  | 'help'
  | 'whoami'
  | 'skills'
  | 'contact'
  | 'ls'
  | 'stats'
  | 'cat'
  | 'grep'
  | 'clear'
  | 'exit'
  | 'unknown'
  | 'empty';

export interface ParsedTerminalCommand {
  kind: TerminalCommandKind;
  raw: string;
  args: string[];
  /** cat için slug; grep için arama terimi */
  value?: string;
}

const KNOWN_COMMANDS = [
  'help',
  'whoami',
  'skills',
  'contact',
  'ls',
  'ls posts/',
  'ls ./posts/',
  'stats',
  'cat',
  'grep',
  'clear',
  'exit',
] as const;

export function parseTerminalCommand(raw: string): ParsedTerminalCommand {
  const trimmed = raw.trim();
  if (!trimmed) return { kind: 'empty', raw, args: [] };

  const lower = trimmed.toLowerCase();
  const parts = trimmed.split(/\s+/);
  const head = parts[0]?.toLowerCase() ?? '';
  const args = parts.slice(1);

  if (head === 'help') return { kind: 'help', raw: trimmed, args };
  if (head === 'whoami') return { kind: 'whoami', raw: trimmed, args };
  if (head === 'skills') return { kind: 'skills', raw: trimmed, args };
  if (head === 'contact') return { kind: 'contact', raw: trimmed, args };
  if (head === 'stats') return { kind: 'stats', raw: trimmed, args };
  if (head === 'clear') return { kind: 'clear', raw: trimmed, args };
  if (head === 'exit') return { kind: 'exit', raw: trimmed, args };

  if (lower === 'ls' || lower === 'ls posts/' || lower === 'ls ./posts/') {
    return { kind: 'ls', raw: trimmed, args };
  }

  if (head === 'cat') {
    const slug = args.join(' ').replace(/\.md$/i, '').trim();
    return { kind: 'cat', raw: trimmed, args, value: slug || undefined };
  }

  if (head === 'grep') {
    // grep -r <term> | grep <term>
    const withoutFlag = args[0]?.toLowerCase() === '-r' ? args.slice(1) : args;
    const term = withoutFlag.join(' ').replace(/^["']|["']$/g, '').trim();
    return { kind: 'grep', raw: trimmed, args, value: term || undefined };
  }

  return { kind: 'unknown', raw: trimmed, args };
}

/** Tab ile komut / slug tamamlama önerisi. */
export function completeTerminalInput(
  input: string,
  slugCandidates: string[] = [],
): string | null {
  const trimmed = input.trimStart();
  if (!trimmed) return 'help';

  const parts = trimmed.split(/\s+/);
  const head = parts[0] ?? '';
  const rest = parts.slice(1).join(' ');

  // Yalnız komut adı
  if (parts.length === 1 && !trimmed.endsWith(' ')) {
    const lowerHead = head.toLowerCase();
    const match = KNOWN_COMMANDS.find((cmd) => cmd.startsWith(lowerHead));
    if (match && match !== lowerHead) return match;
    // Tam komut + Tab → argüman alanına geç (slug tamamlamaya hazırla)
    if (lowerHead === 'cat' && slugCandidates[0]) return `cat ${slugCandidates[0]}`;
    if (lowerHead === 'grep') return 'grep -r ';
    if (lowerHead === 'ls') return 'ls posts/';
    return null;
  }

  // cat <partial-slug>
  if (head.toLowerCase() === 'cat') {
    const partial = rest.replace(/\.md$/i, '').toLowerCase();
    if (!partial && slugCandidates[0]) return `cat ${slugCandidates[0]}`;
    const match = slugCandidates.find((slug) => slug.toLowerCase().startsWith(partial));
    return match ? `cat ${match}` : null;
  }

  // grep / grep -r
  if (head.toLowerCase() === 'grep' && parts.length === 1 && trimmed.endsWith(' ')) {
    return 'grep -r ';
  }

  if (head.toLowerCase() === 'ls' && parts.length === 1 && trimmed.endsWith(' ')) {
    return 'ls posts/';
  }

  return null;
}

export function filterSlugsByPrefix(slugs: string[], prefix: string): string[] {
  const normalized = prefix.trim().toLowerCase().replace(/\.md$/i, '');
  if (!normalized) return slugs.slice(0, 12);
  return slugs.filter((slug) => slug.toLowerCase().startsWith(normalized)).slice(0, 12);
}
