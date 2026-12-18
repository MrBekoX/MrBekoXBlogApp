/**
 * Builds a disposable HTML document that hosts a Mermaid SVG for display
 * inside a scriptless sandbox iframe. Image context (`<img data:…>`) drops
 * foreignObject labels that Mermaid emits for multi-line nodes.
 */
export function mermaidSvgHostDocument(svg: string): string {
  const trimmed = svg.trim();
  if (!/^<svg[\s>]/i.test(trimmed) || trimmed.length > 10 * 1024 * 1024) {
    throw new Error('Geçersiz diyagram çıktısı.');
  }

  // Keep the SVG payload out of attribute/script contexts; the host iframe
  // never enables scripts, so chart markup cannot execute even if present.
  return '<!doctype html><html><head><meta charset="utf-8">'
    + '<style>html,body{margin:0;overflow:hidden;background:transparent}'
    + 'svg{max-width:100%;height:auto;display:block}</style></head><body>'
    + trimmed
    + '</body></html>';
}
