'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useAuthStore } from '@/stores/auth-store';
import { postsApi } from '@/lib/api';
import { POST_STATUS_LABELS } from '@/lib/admin-posts-navigation';
import { getImageUrl } from '@/lib/utils';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Archive, Eye, FileText, PenSquare, TrendingUp } from 'lucide-react';
import type { BlogPost, MyPostStats } from '@/types';

const statCards = [
  { key: 'totalPosts', label: 'Toplam Yazı', icon: FileText },
  { key: 'publishedPosts', label: 'Yayınlanan', icon: TrendingUp },
  { key: 'draftPosts', label: 'Taslaklar', icon: PenSquare },
  { key: 'archivedPosts', label: 'Arşivlenen', icon: Archive },
  { key: 'totalViews', label: 'Toplam Görüntüleme', icon: Eye },
] as const;

export default function AdminDashboardPage() {
  const { user } = useAuthStore();
  const [stats, setStats] = useState<MyPostStats | null>(null);
  const [recentPosts, setRecentPosts] = useState<BlogPost[] | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.allSettled([
      postsApi.getMyStats(controller.signal),
      postsApi.getMyPosts({ pageSize: 5 }, controller.signal),
    ]).then(([statsResult, postsResult]) => {
      if (controller.signal.aborted) return;
      if (statsResult.status === 'fulfilled' && statsResult.value.success) {
        setStats(statsResult.value.data ?? null);
      }
      if (postsResult.status === 'fulfilled' && postsResult.value.success) {
        setRecentPosts(postsResult.value.data?.items ?? null);
      }
      setIsLoading(false);
    });
    return () => controller.abort();
  }, []);

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Kontrol Paneli</h1>
        <p className="text-muted-foreground">
          Hoş geldiniz, {user?.fullName || user?.userName}!
        </p>
      </div>

      {!isLoading && stats === null && (
        <p className="text-sm text-muted-foreground" role="status">Yazı istatistikleri yüklenemedi.</p>
      )}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        {statCards.map(({ key, label, icon: Icon }) => (
          <Card key={key}>
            <CardHeader className="flex flex-row items-center justify-between gap-2 pb-2">
              <CardTitle className="text-sm font-medium">{label}</CardTitle>
              <Icon className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            </CardHeader>
            <CardContent>
              {isLoading ? <Skeleton className="h-8 w-16" /> : (
                <div className="text-2xl font-bold">{stats?.[key].toLocaleString('tr-TR') ?? '—'}</div>
              )}
            </CardContent>
          </Card>
        ))}
      </div>

      {/* B10: agent yönetim gözlemleri bağlantısı (additive) */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <div>
              <CardTitle>Agent Gözlemleri</CardTitle>
              <CardDescription>İş kuyruğu, outbox gecikmesi, projection ve geri bildirim özetleri</CardDescription>
            </div>
            <Button asChild variant="outline" size="sm">
              <Link href="/mrbekox-console/dashboard/agent">Gözlemleri Aç</Link>
            </Button>
          </div>
        </CardHeader>
      </Card>

      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <div>
              <CardTitle>Son Yazılar</CardTitle>
              <CardDescription>En son eklediğiniz blog yazıları</CardDescription>
            </div>
            <Button asChild variant="outline" size="sm">
              <Link href="/mrbekox-console/dashboard/posts">Tümünü Gör</Link>
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          {isLoading ? (
            <div className="space-y-4">
              {Array.from({ length: 5 }).map((_, i) => (
                <div key={i} className="flex items-center gap-4">
                  <Skeleton className="h-12 w-12 rounded" />
                  <div className="flex-1 space-y-2">
                    <Skeleton className="h-4 w-3/4" />
                    <Skeleton className="h-3 w-1/2" />
                  </div>
                </div>
              ))}
            </div>
          ) : recentPosts === null ? (
            <p className="py-8 text-center text-muted-foreground" role="status">Son yazılar yüklenemedi.</p>
          ) : recentPosts.length > 0 ? (
            <div className="space-y-4">
              {recentPosts.map((post) => (
                <Link
                  key={post.id}
                  href={`/mrbekox-console/dashboard/posts/edit?id=${post.id}`}
                  className="flex items-center gap-4 rounded-lg p-2 transition-colors hover:bg-muted"
                >
                  {post.featuredImageUrl ? (
                    <img
                      src={getImageUrl(post.featuredImageUrl)}
                      alt={post.title}
                      className="h-12 w-12 rounded object-cover"
                    />
                  ) : (
                    <div className="flex h-12 w-12 items-center justify-center rounded bg-muted">
                      <FileText className="h-6 w-6 text-muted-foreground" />
                    </div>
                  )}
                  <div className="flex-1 min-w-0">
                    <p className="truncate font-medium">{post.title}</p>
                    <p className="text-sm text-muted-foreground">
                      {POST_STATUS_LABELS[post.status]} · {post.viewCount} görüntüleme
                    </p>
                  </div>
                </Link>
              ))}
            </div>
          ) : (
            <div className="py-8 text-center">
              <p className="text-muted-foreground">Henüz yazı yok</p>
              <Button asChild className="mt-4">
                <Link href="/mrbekox-console/dashboard/posts/new">İlk yazınızı oluşturun</Link>
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

