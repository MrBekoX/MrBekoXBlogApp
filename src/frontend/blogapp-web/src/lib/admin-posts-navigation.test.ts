import { describe, expect, it } from 'vitest';
import { POSTS_LIST_PATH, parsePostsListParams, postsListHref, sanitizePostsReturnTo } from './admin-posts-navigation';

describe('admin post list navigation', () => {
  it('uses the unfiltered first page by default', () => {
    const state = parsePostsListParams(new URLSearchParams());

    expect(state).toEqual({ search: '', status: undefined, page: 1 });
    expect(postsListHref(state)).toBe(POSTS_LIST_PATH);
  });

  it('preserves the status, page and encoded title search on the list route', () => {
    const search = 'Çözüm & yöntem + % #';
    const href = postsListHref({ search: ` ${search} `, status: 'Archived', page: 2 });
    const url = new URL(href, 'https://example.org');

    expect(url.pathname).toBe(POSTS_LIST_PATH);
    expect(url.hash).toBe('');
    expect(parsePostsListParams(url.searchParams)).toEqual({ search, status: 'Archived', page: 2 });
    expect(sanitizePostsReturnTo(href)).toBe(href);
  });

  it.each(['0', '-2', '1.5', '1e3', '2posts'])('defaults invalid page %s to page one', (page) => {
    const params = new URLSearchParams({ page, status: 'Unknown' });

    expect(parsePostsListParams(params)).toEqual({ search: '', status: undefined, page: 1 });
  });

  it('caps page and title search at supported API lengths', () => {
    const title = 'ı'.repeat(200);
    const params = new URLSearchParams({ search: `  ${title}excess  `, page: '2147483648' });

    expect(parsePostsListParams(params)).toEqual({ search: title, status: undefined, page: 2147483647 });
  });

  it.each([
    null,
    undefined,
    `/unexpected?search=queue`,
    `${POSTS_LIST_PATH}/edit?id=example`,
    `https://example.org${POSTS_LIST_PATH}?search=queue`,
    `//example.org${POSTS_LIST_PATH}?search=queue`,
  ])('defaults an unsupported return route %s to the list', (value) => {
    expect(sanitizePostsReturnTo(value)).toBe(POSTS_LIST_PATH);
  });

  it('keeps only recognized valid list parameters from a return link', () => {
    expect(sanitizePostsReturnTo(`${POSTS_LIST_PATH}?search=+queue+&status=Unknown&page=1&extra=old#details`))
      .toBe(`${POSTS_LIST_PATH}?search=queue`);
  });
});
