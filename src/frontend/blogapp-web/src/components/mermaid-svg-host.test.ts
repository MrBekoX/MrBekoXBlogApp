import { describe, expect, it } from 'vitest';
import { mermaidSvgHostDocument } from './mermaid-svg-host';

describe('mermaidSvgHostDocument', () => {
  it('wraps a valid SVG in a scriptless host document', () => {
    const document = mermaidSvgHostDocument('<svg xmlns="http://www.w3.org/2000/svg"><text>A</text></svg>');
    expect(document).toContain('<svg xmlns="http://www.w3.org/2000/svg"><text>A</text></svg>');
    expect(document).toContain('overflow:hidden');
    expect(document).not.toContain('<script');
  });

  it('keeps foreignObject labels that image data URLs would drop', () => {
    const svg = '<svg xmlns="http://www.w3.org/2000/svg"><foreignObject width="40" height="20"><div xmlns="http://www.w3.org/1999/xhtml">Skill<br/>Talimat</div></foreignObject></svg>';
    expect(mermaidSvgHostDocument(svg)).toContain('foreignObject');
    expect(mermaidSvgHostDocument(svg)).toContain('Skill<br/>Talimat');
  });

  it('rejects non-svg payloads', () => {
    expect(() => mermaidSvgHostDocument('<div>nope</div>')).toThrow('Geçersiz diyagram çıktısı.');
    expect(() => mermaidSvgHostDocument('')).toThrow('Geçersiz diyagram çıktısı.');
  });
});
