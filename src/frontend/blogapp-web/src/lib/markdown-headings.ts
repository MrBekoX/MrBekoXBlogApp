/**
 * Markdown başlık çıkarma ve okuma metrikleri (saf util; IDE Outline/Status Bar).
 */

export interface MarkdownHeading {
  id: string;
  text: string;
  level: number;
}

const HEADING_RE = /^(#{1,3})\s+(.+?)\s*$/gm;
const FENCE_RE = /^```[\s\S]*?^```/gm;
const INLINE_CODE_RE = /`[^`]*`/g;
const LINK_RE = /\[([^\]]+)\]\([^)]+\)/g;
const IMAGE_RE = /!\[[^\]]*]\([^)]+\)/g;
const HTML_TAG_RE = /<\/?[^>]+>/g;

/** Başlık metninden URL-dostu id üretir (locale bağımsız; SSR/CSR aynı). */
export function slugifyHeading(text: string): string {
  return text
    .trim()
    .replace(/İ/g, 'i')
    .replace(/I/g, 'i')
    .replace(/ı/g, 'i')
    .toLowerCase()
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/ğ/g, 'g')
    .replace(/ü/g, 'u')
    .replace(/ş/g, 's')
    .replace(/ö/g, 'o')
    .replace(/ç/g, 'c')
    .replace(/[^a-z0-9\s-]/g, '')
    .replace(/\s+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-|-$/g, '')
    .slice(0, 80) || 'section';
}

function stripMarkdownNoise(content: string): string {
  return content
    .replace(FENCE_RE, ' ')
    .replace(IMAGE_RE, ' ')
    .replace(LINK_RE, '$1')
    .replace(INLINE_CODE_RE, ' ')
    .replace(HTML_TAG_RE, ' ')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/[*_>~|-]/g, ' ');
}

/** Markdown içeriğinden h1–h3 başlıklarını çıkarır; id'ler tekildir. */
export function extractMarkdownHeadings(content: string): MarkdownHeading[] {
  if (!content.trim()) return [];

  // Kod çitleri içindeki # satırlarını başlık sayma
  const withoutFences = content.replace(FENCE_RE, (block) => block.replace(/^/gm, ' '));
  const seen = new Map<string, number>();
  const headings: MarkdownHeading[] = [];

  for (const match of withoutFences.matchAll(HEADING_RE)) {
    const level = match[1].length;
    const text = match[2].replace(/#+\s*$/, '').replace(/[*_`]/g, '').trim();
    if (!text) continue;

    const base = slugifyHeading(text);
    const count = seen.get(base) ?? 0;
    seen.set(base, count + 1);
    const id = count === 0 ? base : `${base}-${count + 1}`;
    headings.push({ id, text, level });
  }

  return headings;
}

export function countWords(content: string): number {
  const plain = stripMarkdownNoise(content).trim();
  if (!plain) return 0;
  return plain.split(/\s+/).filter(Boolean).length;
}

export function estimateReadingTimeMinutes(content: string, wordsPerMinute = 200): number {
  const words = countWords(content);
  if (words === 0) return 0;
  return Math.max(1, Math.ceil(words / wordsPerMinute));
}
