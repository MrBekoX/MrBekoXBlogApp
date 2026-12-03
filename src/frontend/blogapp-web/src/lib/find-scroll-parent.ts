/** En yakın dikey scroll container; yoksa null (window/document kullanılır). */
export function findScrollParent(node: HTMLElement | null): HTMLElement | null {
  let current: HTMLElement | null = node;
  while (current) {
    const style = window.getComputedStyle(current);
    const overflowY = style.overflowY;
    if (
      (overflowY === 'auto' || overflowY === 'scroll' || overflowY === 'overlay') &&
      current.scrollHeight > current.clientHeight + 1
    ) {
      return current;
    }
    current = current.parentElement;
  }
  return null;
}

/** Hedef elementi IDE ana içerik scroll alanında (veya window'da) kaydırır. */
export function scrollElementIntoNearestScroller(
  element: HTMLElement,
  { offset = 8, behavior = 'smooth' as ScrollBehavior } = {},
): void {
  const scrollParent = findScrollParent(element);
  if (scrollParent && scrollParent !== document.documentElement && scrollParent !== document.body) {
    const parentRect = scrollParent.getBoundingClientRect();
    const elRect = element.getBoundingClientRect();
    const top = elRect.top - parentRect.top + scrollParent.scrollTop - offset;
    scrollParent.scrollTo({ top, behavior });
    return;
  }
  element.scrollIntoView({ behavior, block: 'start' });
}
