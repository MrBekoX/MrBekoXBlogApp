'use client';

import { Suspense, useEffect, useState, type FormEvent } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Archive, Calendar, Eye, EyeOff, FileText, MoreHorizontal, Pencil, Plus, Send, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { useHasRole } from '@/components/auth/auth-guard';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { POST_STATUS_LABELS, POSTS_LIST_PATH, parsePostsListParams, postsListHref } from '@/lib/admin-posts-navigation';
import { postsApi } from '@/lib/api';
import { getImageUrl } from '@/lib/utils';
import { usePostsStore } from '@/stores/posts-store';
import type { BlogPost, PaginatedResult } from '@/types';

const PAGE_SIZE = 20;
const dateFormatter = new Intl.DateTimeFormat('tr-TR', { day: 'numeric', month: 'long', year: 'numeric' });

const postActions = {
  archive: { success: 'Yazı arşivlendi', failure: 'Yazı arşivlenemedi' },
  delete: { success: 'Yazı silindi', failure: 'Yazı silinemedi' },
  unpublish: { success: 'Yazı yayından kaldırıldı', failure: 'Yazı yayından kaldırılamadı' },
};

export default function PostsPage() {
  return (
    <Suspense fallback={<PostsSkeleton />}>
      <PostsList />
    </Suspense>
  );
}

function PostsList() {
  const params = useSearchParams();
  const router = useRouter();
  const { search, status, page } = parsePostsListParams(params);
  const href = postsListHref({ search, status, page });
  const [refresh, setRefresh] = useState(0);
  const [result, setResult] = useState<{ key: string; page: PaginatedResult<BlogPost> | null }>();
  const [actionPending, setActionPending] = useState(false);
  const canChangePublication = useHasRole(['Admin', 'Editor']);
  const canDelete = useHasRole(['Admin']);
  const invalidatePublicPostsCache = usePostsStore((state) => state.invalidateCache);
  const requestKey = `${href}:${refresh}`;
  const isLoading = result?.key !== requestKey;
  const data = isLoading ? undefined : result?.page;
  const hasFilters = search !== '' || status !== undefined;
  const newPostHref = { pathname: `${POSTS_LIST_PATH}/new`, query: { returnTo: href } };

  useEffect(() => {
    const controller = new AbortController();
    postsApi.getMyPosts({ pageNumber: page, pageSize: PAGE_SIZE, searchTerm: search || undefined, status }, controller.signal)
      .then((response) => {
        if (controller.signal.aborted) return;
        if (!response.success || !response.data) {
          setResult({ key: requestKey, page: null });
          return;
        }

        const lastPage = Math.max(1, response.data.totalPages);
        if (page > lastPage) {
          router.replace(postsListHref({ search, status, page: lastPage }), { scroll: false });
          return;
        }
        setResult({ key: requestKey, page: response.data });
      })
      .catch(() => {
        if (!controller.signal.aborted) setResult({ key: requestKey, page: null });
      });
    return () => controller.abort();
  }, [page, requestKey, router, search, status]);

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const filters = new FormData(event.currentTarget);
    const next = new URLSearchParams({
      search: String(filters.get('search') ?? ''),
      status: String(filters.get('status') ?? ''),
    });
    router.push(postsListHref(parsePostsListParams(next)), { scroll: false });
  }

  async function runPostAction(id: string, action: keyof typeof postActions) {
    if (actionPending) return;
    if (action === 'delete' && !window.confirm('Bu yazıyı silmek istediğinize emin misiniz?')) return;

    setActionPending(true);
    const messages = postActions[action];
    try {
      const response = await postsApi[action](id);
      if (!response.success) {
        toast.error(response.message || messages.failure);
        return;
      }
      toast.success(messages.success);
      invalidatePublicPostsCache();
      setRefresh((version) => version + 1);
    } catch {
      toast.error(messages.failure);
    } finally {
      setActionPending(false);
    }
  }

  return (
    <div className="min-w-0 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Yazılar</h1>
          {data && <p className="text-muted-foreground">{data.totalCount} yazı bulunuyor</p>}
        </div>
        <Button asChild>
          <Link href={newPostHref}><Plus className="h-4 w-4" />Yeni Yazı</Link>
        </Button>
      </div>

      <form key={`${search}:${status ?? ''}`} className="flex flex-wrap items-end gap-3" onSubmit={applyFilters}>
        <div className="min-w-44 flex-1 space-y-1">
          <label className="text-sm font-medium" htmlFor="post-search">Yazı başlığı</label>
          <Input id="post-search" name="search" type="search" defaultValue={search} maxLength={200} />
        </div>
        <div className="space-y-1">
          <label className="text-sm font-medium" htmlFor="post-status">Durum</label>
          <select id="post-status" name="status" defaultValue={status ?? ''}
            className="block h-9 rounded-md border border-input bg-background px-3 text-sm">
            <option value="">Tüm durumlar</option>
            {Object.entries(POST_STATUS_LABELS).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </div>
        <Button type="submit" variant="outline">Ara</Button>
        {hasFilters && <Button asChild variant="ghost"><Link href={POSTS_LIST_PATH}>Temizle</Link></Button>}
      </form>

      {isLoading ? <PostsSkeleton /> : data === null ? (
        <Card>
          <CardContent className="py-8 text-center">
            <p role="status">Yazılar yüklenemedi.</p>
            <Button variant="outline" className="mt-3" onClick={() => setRefresh((version) => version + 1)}>Tekrar Dene</Button>
          </CardContent>
        </Card>
      ) : data && data.items.length > 0 ? (
        <>
          <div className="space-y-4">
            {data.items.map((post) => {
              const editHref = { pathname: `${POSTS_LIST_PATH}/edit`, query: { id: post.id, returnTo: href } };
              const postDate = post.publishedAt ?? post.createdAt;
              const badgeVariant = { Published: 'default', Draft: 'secondary', Archived: 'outline' } as const;

              return (
                <Card key={post.id} className="transition-shadow hover:shadow-md">
                  <CardContent className="p-6">
                    <div className="flex items-start gap-4">
                      {post.featuredImageUrl ? (
                        <img src={getImageUrl(post.featuredImageUrl)} alt="" className="h-16 w-16 shrink-0 rounded object-cover" />
                      ) : (
                        <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded bg-muted">
                          <FileText className="h-8 w-8 text-muted-foreground" aria-hidden="true" />
                        </div>
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <h2 className="break-words font-semibold">{post.title}</h2>
                            <p className="line-clamp-1 text-sm text-muted-foreground">{post.excerpt}</p>
                          </div>
                          <DropdownMenu>
                            <DropdownMenuTrigger asChild>
                              <Button variant="ghost" size="icon" disabled={actionPending} aria-label="Yazı işlemleri">
                                <MoreHorizontal className="h-4 w-4" />
                              </Button>
                            </DropdownMenuTrigger>
                            <DropdownMenuContent align="end">
                              <DropdownMenuItem asChild>
                                <Link href={editHref}><Pencil />Düzenle</Link>
                              </DropdownMenuItem>
                              {canChangePublication && post.status !== 'Published' && (
                                <DropdownMenuItem asChild>
                                  <Link href={editHref}><Send />Yayınlamaya Aç</Link>
                                </DropdownMenuItem>
                              )}
                              {canChangePublication && post.status === 'Published' && (
                                <DropdownMenuItem onSelect={() => void runPostAction(post.id, 'unpublish')}>
                                  <EyeOff />Yayından Kaldır
                                </DropdownMenuItem>
                              )}
                              {canChangePublication && post.status !== 'Archived' && (
                                <DropdownMenuItem onSelect={() => void runPostAction(post.id, 'archive')}>
                                  <Archive />Arşivle
                                </DropdownMenuItem>
                              )}
                              {canDelete && (
                                <DropdownMenuItem variant="destructive" onSelect={() => void runPostAction(post.id, 'delete')}>
                                  <Trash2 />Sil
                                </DropdownMenuItem>
                              )}
                            </DropdownMenuContent>
                          </DropdownMenu>
                        </div>
                        <div className="mt-2 flex flex-wrap items-center gap-3 text-sm text-muted-foreground">
                          <Badge variant={badgeVariant[post.status]}>{POST_STATUS_LABELS[post.status]}</Badge>
                          <span className="flex items-center gap-1">
                            <Eye className="h-3.5 w-3.5" aria-label="Görüntüleme" />{post.viewCount}
                          </span>
                          {postDate && <time dateTime={postDate} className="flex items-center gap-1">
                            <Calendar className="h-3.5 w-3.5" />{dateFormatter.format(new Date(postDate))}
                          </time>}
                          {post.category && <Badge variant="outline">{post.category.name}</Badge>}
                        </div>
                      </div>
                    </div>
                  </CardContent>
                </Card>
              );
            })}
          </div>
          {data.totalPages > 1 && (
            <nav aria-label="Sayfalama" className="flex flex-wrap items-center justify-between gap-3">
              {page > 1 ? (
                <Button asChild variant="outline">
                  <Link href={postsListHref({ search, status, page: page - 1 })}>Önceki</Link>
                </Button>
              ) : <Button variant="outline" disabled>Önceki</Button>}
              <p className="text-sm text-muted-foreground">Sayfa {page} / {data.totalPages}</p>
              {page < data.totalPages ? (
                <Button asChild variant="outline">
                  <Link href={postsListHref({ search, status, page: page + 1 })}>Sonraki</Link>
                </Button>
              ) : <Button variant="outline" disabled>Sonraki</Button>}
            </nav>
          )}
        </>
      ) : (
        <Card>
          <CardContent className="py-10 text-center">
            <p>{hasFilters ? 'Bu filtrelerle eşleşen yazı bulunamadı.' : 'Henüz yazı yok.'}</p>
            {!hasFilters && <Button asChild className="mt-4"><Link href={newPostHref}>İlk Yazıyı Oluştur</Link></Button>}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function PostsSkeleton() {
  return (
    <div className="space-y-4" aria-busy="true">
      {Array.from({ length: 5 }, (_, index) => (
        <Card key={index}>
          <CardContent className="flex items-center gap-4 p-6">
            <Skeleton className="h-16 w-16 shrink-0 rounded" />
            <div className="flex-1 space-y-2">
              <Skeleton className="h-5 w-3/4" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
