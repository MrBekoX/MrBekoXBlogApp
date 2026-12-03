import type { Root } from 'hast';
import { toString } from 'hast-util-to-string';
import { visit } from 'unist-util-visit';
import { slugifyHeading } from '@/lib/markdown-headings';

/**
 * Markdown AST'ye h1–h3 için deterministik id yazar.
 * Render sırasında mutable sayaç kullanmaz → Strict Mode / hydration kayması olmaz.
 */
export function rehypeHeadingIds() {
  return (tree: Root) => {
    const seen = new Map<string, number>();

    visit(tree, 'element', (node) => {
      if (node.tagName !== 'h1' && node.tagName !== 'h2' && node.tagName !== 'h3') {
        return;
      }

      const text = toString(node)
        .replace(/#+\s*$/, '')
        .replace(/[*_`]/g, '')
        .trim();
      if (!text) return;

      const base = slugifyHeading(text);
      const count = seen.get(base) ?? 0;
      seen.set(base, count + 1);
      const id = count === 0 ? base : `${base}-${count + 1}`;

      node.properties = { ...node.properties, id };
    });
  };
}
