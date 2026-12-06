'use client';

/**
 * B10 yönetim gözlem sayfası (mrbekox-console/agent): plan admin listesinin
 * okuma görünümü — queue/job backlog + en eski iş yaşı, outbox yayın gecikmesi +
 * confirm hataları, duplicate/inbox + retry/DLQ sayıları, iş süreleri + lease
 * recovery + iptal gecikmesi, mod dağılımı ve geri bildirim özeti.
 * Veri kaynağı: GET /api/v1/agent/admin/observations (Admin rolüyle sınırlandırılmış;
 * backend tüm değerleri mevcut projection/outbox tablolarından okur).
 */

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { RefreshCw } from 'lucide-react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { apiClient, getErrorMessage } from '@/lib/api';

interface AgentObservations {
  generatedAt: string;
  windowHours: number;
  acceptance: {
    activeRuns: number;
    oldestActiveRunAgeMinutes?: number | null;
    runsLastWindow: number;
  };
  outbox: {
    pending: number;
    claimed: number;
    published: number;
    deadLettered: number;
    oldestPendingAgeMinutes?: number | null;
    averagePublishLatencySeconds?: number | null;
    p95PublishLatencySeconds?: number | null;
    recordsWithPublishErrors: number;
    attemptSum: number;
  };
  projection: { applied: number; duplicates: number; stale: number; quarantined: number };
  runs: {
    averageRunSeconds?: number | null;
    maxRunSeconds?: number | null;
    averageCancelLatencySeconds?: number | null;
    modeCounts: Record<string, number>;
    terminalCounts: Record<string, number>;
    completedWithUnresolvedQuestions: number;
  };
  feedback: { total: number; averageRating?: number | null; ratingCounts: Record<string, number> };
  contentGaps?: {
    sampleLimited: boolean;
    articles: Array<{
      articleId: string;
      title: string;
      partialRuns: number;
      unresolvedCompletedRuns: number;
    }>;
  };
  jobs?: {
    backlogByQueue: Record<string, number>;
    oldestBacklogAgeMinutes?: number | null;
    expiredLeaseRunning: number;
    statusCounts: Record<string, number>;
    jobsWithRetries: number;
  } | null;
}

const fmt = (value?: number | null, unit = '') =>
  value === null || value === undefined ? '—' : `${value.toFixed(value < 10 ? 1 : 0)}${unit}`;

const periods = [
  { hours: 24, label: '24 saat' },
  { hours: 168, label: '7 gün' },
  { hours: 720, label: '30 gün' },
] as const;

type ObservationRequest = { windowHours: (typeof periods)[number]['hours'] };
type ObservationResult = {
  request: ObservationRequest;
  observations?: AgentObservations;
  error?: string;
};

function readObservations(windowHours: ObservationRequest['windowHours'], signal: AbortSignal) {
  return apiClient.get<{ success: boolean; data?: AgentObservations; errors?: string[] }>(
    '/agent/admin/observations', { params: { windowHours }, signal },
  );
}

export default function AgentObservationsPage() {
  const [request, setRequest] = useState<ObservationRequest>({ windowHours: 24 });
  const [result, setResult] = useState<ObservationResult | null>(null);
  const current = result?.request === request ? result : null;
  const observations = current?.observations;
  const error = current?.error;
  const isLoading = current === null;

  useEffect(() => {
    const controller = new AbortController();
    void readObservations(request.windowHours, controller.signal)
      .then(({ data }) => {
        if (controller.signal.aborted) return;
        if (data.success && data.data?.windowHours === request.windowHours) {
          setResult({ request, observations: data.data });
        } else {
          setResult({ request, error: data.errors?.[0] ?? 'Gözlemler okunamadı' });
        }
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          setResult({ request, error: getErrorMessage(err, 'Gözlemler okunamadı') });
        }
      });
    return () => controller.abort();
  }, [request]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Agent Gözlemleri</h1>
          <p className="text-sm text-muted-foreground">İş kuyruğu, yanıtlar ve geri bildirim</p>
          {observations && (
            <time dateTime={observations.generatedAt} className="text-xs text-muted-foreground">
              Son güncelleme {new Date(observations.generatedAt).toLocaleString('tr-TR')}
            </time>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div role="group" aria-label="Gözlem süresi" className="flex flex-wrap gap-1">
            {periods.map(({ hours, label }) => (
              <Button
                key={hours}
                type="button"
                variant={request.windowHours === hours ? 'default' : 'outline'}
                size="sm"
                aria-pressed={request.windowHours === hours}
                onClick={() => setRequest((selected) => selected.windowHours === hours
                  ? selected
                  : { windowHours: hours })}
              >
                {label}
              </Button>
            ))}
          </div>
          <Button type="button" variant="outline" size="sm" onClick={() => setRequest({ windowHours: request.windowHours })}
            disabled={isLoading}>
            <RefreshCw className={`mr-1 h-4 w-4 ${isLoading ? 'animate-spin' : ''}`} />
            Yenile
          </Button>
        </div>
      </div>

      {error && <p role="alert" className="text-sm text-red-500">{error}</p>}
      {observations?.contentGaps?.sampleLimited && (
        <p className="text-sm text-muted-foreground">
          İş istatistikleri ve içerik açıkları için seçilen dönemde sonlanan en yeni 5.000 iş değerlendirildi.
        </p>
      )}

      {isLoading ? (
        <div role="status" className="grid gap-4 md:grid-cols-2">
          <span className="sr-only">Gözlemler yükleniyor</span>
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-40" />
          ))}
        </div>
      ) : observations ? (
        <div className="grid gap-4 md:grid-cols-2">
          {observations.contentGaps && <ArticleGaps gaps={observations.contentGaps} />}
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Kabul / İş Backlog&apos;u</CardTitle>
              <CardDescription>Çözümlenmemiş run sayısı ve en eski iş yaşı</CardDescription>
            </CardHeader>
            <CardContent className="space-y-1 text-sm">
              <Row label="Aktif (Accepted) run" value={String(observations.acceptance.activeRuns)} />
              <Row
                label="En eski aktif iş yaşı"
                value={fmt(observations.acceptance.oldestActiveRunAgeMinutes, ' dk')}
              />
              <Row label="Penceredeki yeni run" value={String(observations.acceptance.runsLastWindow)} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Outbox Yayını</CardTitle>
              <CardDescription>Gecikme ve confirm/attempt hataları</CardDescription>
            </CardHeader>
            <CardContent className="space-y-1 text-sm">
              <Row label="Pending / Claimed" value={`${observations.outbox.pending} / ${observations.outbox.claimed}`} />
              <Row label="En eski bekleyen kayıt" value={fmt(observations.outbox.oldestPendingAgeMinutes, ' dk')} />
              <Row label="Published / DLQ" value={`${observations.outbox.published} / ${observations.outbox.deadLettered}`} />
              <Row label="Ort. yayın gecikmesi" value={fmt(observations.outbox.averagePublishLatencySeconds, ' sn')} />
              <Row label="p95 yayın gecikmesi" value={fmt(observations.outbox.p95PublishLatencySeconds, ' sn')} />
              <Row label="Hatalı kayıt / deneme" value={`${observations.outbox.recordsWithPublishErrors} / ${observations.outbox.attemptSum}`} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Projection / Inbox</CardTitle>
              <CardDescription>Tüm projection kayıtlarının toplamı</CardDescription>
            </CardHeader>
            <CardContent className="space-y-1 text-sm">
              <Row label="Uygulanan olay" value={String(observations.projection.applied)} />
              <Row label="Duplicate (yeniden uygulanmadı)" value={String(observations.projection.duplicates)} />
              <Row label="Stale (sıra gerilemesi)" value={String(observations.projection.stale)} />
              <Row label="Quarantined (bilinmeyen run)" value={String(observations.projection.quarantined)} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">İş Süreleri ve İptal</CardTitle>
              <CardDescription>Kabul→terminal ve iptal gecikmesi</CardDescription>
            </CardHeader>
            <CardContent className="space-y-1 text-sm">
              <Row label="Ort. iş süresi" value={fmt(observations.runs.averageRunSeconds, ' sn')} />
              <Row label="En uzun iş" value={fmt(observations.runs.maxRunSeconds, ' sn')} />
              <Row label="Ort. iptal gecikmesi" value={fmt(observations.runs.averageCancelLatencySeconds, ' sn')} />
              <Row label="Yanıtsız nokta kalan tamamlanmış işler"
                value={String(observations.runs.completedWithUnresolvedQuestions)} />
              <Row
                label="Mod dağılımı"
                value={Object.entries(observations.runs.modeCounts).map(([k, v]) => `${k}:${v}`).join(' ') || '—'}
              />
              <Row
                label="Terminal dağılımı"
                value={Object.entries(observations.runs.terminalCounts).map(([k, v]) => `${k}:${v}`).join(' ') || '—'}
              />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Agent İş Kuyruğu</CardTitle>
              <CardDescription>agent şeması (Python); yoksa bölüm boş</CardDescription>
            </CardHeader>
            <CardContent className="space-y-1 text-sm">
              {observations.jobs ? (
                <>
                  <Row
                    label="Bekleyen iş (queue)"
                    value={Object.entries(observations.jobs.backlogByQueue).map(([k, v]) => `${k}:${v}`).join(' ') || '0'}
                  />
                  <Row label="En eski bekleyen iş yaşı" value={fmt(observations.jobs.oldestBacklogAgeMinutes, ' dk')} />
                  <Row label="Lease'i bitmiş running (recovery adayı)" value={String(observations.jobs.expiredLeaseRunning)} />
                  <Row label="Retry'lı bekleyen iş" value={String(observations.jobs.jobsWithRetries)} />
                </>
              ) : (
                <p className="text-xs text-muted-foreground">agent şeması bu ortamda yok (B4 migration bekleniyor)</p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Geri Bildirim</CardTitle>
              <CardDescription>Son 2.000 geri bildirim kaydındaki kullanıcı puanları</CardDescription>
            </CardHeader>
            <CardContent className="space-y-1 text-sm">
              <Row label="Toplam kayıt" value={String(observations.feedback.total)} />
              <Row label="Ortalama puan" value={fmt(observations.feedback.averageRating, ' / 5')} />
              <Row
                label="Dağılım"
                value={
                  Object.entries(observations.feedback.ratingCounts)
                    .sort(([a], [b]) => Number(a) - Number(b))
                    .map(([k, v]) => `${k}★:${v}`)
                    .join(' ') || '—'
                }
              />
            </CardContent>
          </Card>
        </div>
      ) : null}

      <div className="text-xs">
        <Link href="/mrbekox-console/dashboard" className="text-muted-foreground hover:text-foreground">
          ← Kontrol paneli
        </Link>
      </div>
    </div>
  );
}

function ArticleGaps({ gaps }: { gaps: NonNullable<AgentObservations['contentGaps']> }) {
  return (
    <Card className="md:col-span-2">
      <CardHeader>
        <CardTitle className="text-base">İçerik Açıkları</CardTitle>
        <CardDescription>
          Bu dönemde en az iki kez kısmi yanıt üretilen veya yanıtsız soru kalan yayındaki yazılar.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {gaps.articles.length === 0 ? (
          <p className="text-muted-foreground">Tekrarlanan içerik açığı bulunamadı.</p>
        ) : (
          <ul className="divide-y">
            {gaps.articles.map((article) => (
              <li key={article.articleId} className="flex flex-wrap justify-between gap-x-4 gap-y-1 py-2">
                <Link
                  href={`/mrbekox-console/dashboard/posts/edit?id=${encodeURIComponent(article.articleId)}`}
                  className="font-medium underline-offset-4 hover:underline"
                >
                  {article.title}
                </Link>
                <span className="text-muted-foreground">
                  {article.partialRuns} kısmi iş · {article.unresolvedCompletedRuns} yanıtsız sorulu tamamlanmış iş
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-4">
      <span className="text-muted-foreground">{label}</span>
      <span className="font-mono">{value}</span>
    </div>
  );
}
