import { describe, expect, it } from 'vitest';
import {
  countWords,
  estimateReadingTimeMinutes,
  extractMarkdownHeadings,
  slugifyHeading,
} from './markdown-headings';

describe('slugifyHeading', () => {
  it('Türkçe karakterleri asciiye yakınlaştırır', () => {
    expect(slugifyHeading('Giriş ve Özet')).toBe('giris-ve-ozet');
  });
});

describe('extractMarkdownHeadings', () => {
  it('h1-h3 başlıklarını id ile çıkarır', () => {
    const content = `# Başlık\n\n## Alt Başlık\n\n### Detay\n\n#### Atlanır\n`;
    expect(extractMarkdownHeadings(content)).toEqual([
      { id: 'baslik', text: 'Başlık', level: 1 },
      { id: 'alt-baslik', text: 'Alt Başlık', level: 2 },
      { id: 'detay', text: 'Detay', level: 3 },
    ]);
  });

  it('yinelenen başlıklara benzersiz id verir', () => {
    const content = '## Aynı\n\n## Aynı\n';
    expect(extractMarkdownHeadings(content).map((h) => h.id)).toEqual(['ayni', 'ayni-2']);
  });

  it('kod çitindeki # satırlarını başlık saymaz', () => {
    const content = '```\n# not-a-heading\n```\n\n## Gerçek\n';
    expect(extractMarkdownHeadings(content)).toEqual([
      { id: 'gercek', text: 'Gerçek', level: 2 },
    ]);
  });
});

describe('countWords / estimateReadingTimeMinutes', () => {
  it('kelime sayar ve okuma süresi üretir', () => {
    const content = Array.from({ length: 250 }, (_, i) => `kelime${i}`).join(' ');
    expect(countWords(content)).toBe(250);
    expect(estimateReadingTimeMinutes(content)).toBe(2);
  });
});
