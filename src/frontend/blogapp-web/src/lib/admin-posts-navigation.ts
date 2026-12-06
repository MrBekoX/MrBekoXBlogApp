import type { PostStatus } from '@/types';

export const POSTS_LIST_PATH = '/mrbekox-console/dashboard/posts';
export const POST_STATUS_LABELS: Record<PostStatus, string> = {
  Published: 'Yayında',
  Draft: 'Taslak',
  Archived: 'Arşivde',
};

const MAX_PAGE = 2_147_483_647;
const MAX_SEARCH_LENGTH = 200;

type PostsListState = {
  search: string;
  status: PostStatus | undefined;
  page: number;
};

function normalizeSearch(search: string): string {
  return search.trim().slice(0, MAX_SEARCH_LENGTH).replace(/[\uD800-\uDBFF]$/, '').trimEnd();
}

function normalizePage(page: number): number {
  const bounded = Math.min(page, MAX_PAGE);
  return Number.isInteger(bounded) && bounded > 0 ? bounded : 1;
}

export function parsePostsListParams(params: Pick<URLSearchParams, 'get'>): PostsListState {
  const status = params.get('status');
  const page = params.get('page') ?? '';

  return {
    search: normalizeSearch(params.get('search') ?? ''),
    status: status === 'Draft' || status === 'Published' || status === 'Archived' ? status : undefined,
    page: /^\d+$/.test(page) ? normalizePage(Number(page)) : 1,
  };
}

export function postsListHref(state: PostsListState): string {
  const params = new URLSearchParams();
  const search = normalizeSearch(state.search);
  const page = normalizePage(state.page);

  if (search) params.set('search', search);
  if (state.status) params.set('status', state.status);
  if (page > 1) params.set('page', String(page));

  const query = params.toString();
  return query ? `${POSTS_LIST_PATH}?${query}` : POSTS_LIST_PATH;
}

export function sanitizePostsReturnTo(value: string | null | undefined): string {
  if (!value?.startsWith(`${POSTS_LIST_PATH}?`)) {
    return POSTS_LIST_PATH;
  }

  const [query] = value.slice(POSTS_LIST_PATH.length).split('#', 1);
  return postsListHref(parsePostsListParams(new URLSearchParams(query)));
}
