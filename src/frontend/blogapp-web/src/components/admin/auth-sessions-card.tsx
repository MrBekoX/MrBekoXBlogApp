'use client';

import { useEffect, useState } from 'react';
import { MonitorSmartphone, MapPin, RefreshCw } from 'lucide-react';
import { apiClient, getErrorMessage } from '@/lib/api';
import type { ApiResponse } from '@/types';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';

const SESSIONS_PATH = '/auth/me/sessions';

export interface AuthSession {
  id: string;
  device: string;
  location: string;
  ipAddress?: string | null;
  createdAt: string;
  expiresAt: string;
  isCurrent: boolean;
}

function formatWhen(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('tr-TR', {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: 'Europe/Istanbul',
  });
}

export function AuthSessionsCard() {
  const [sessions, setSessions] = useState<AuthSession[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [loading, setLoading] = useState(true);

  const reload = () => {
    setLoading(true);
    setError(null);
    setRetry((value) => value + 1);
  };

  useEffect(() => {
    const controller = new AbortController();
    void apiClient
      .get<ApiResponse<AuthSession[]>>(SESSIONS_PATH, { signal: controller.signal })
      .then(({ data }) => {
        if (controller.signal.aborted) return;
        if (!data.success || !data.data) {
          setError(data.message || 'Oturumlar yüklenemedi.');
          setSessions(null);
          return;
        }
        setError(null);
        setSessions(data.data);
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          setError(getErrorMessage(err, 'Oturumlar yüklenemedi.'));
          setSessions(null);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [retry]);

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <MonitorSmartphone className="h-5 w-5 text-primary" />
            <CardTitle>Aktif oturumlar</CardTitle>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={reload}
            disabled={loading}
          >
            <RefreshCw className={`mr-2 h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Yenile
          </Button>
        </div>
        <CardDescription>
          Admin hesabınızın hangi cihazlardan ve konumlardan oturum açtığı
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {loading && !sessions ? (
          <div className="h-20 animate-pulse rounded-md bg-muted" aria-hidden />
        ) : null}

        {error ? (
          <div className="space-y-2">
            <p className="text-sm text-destructive" role="alert">{error}</p>
            <Button type="button" variant="outline" size="sm" onClick={reload}>
              Tekrar dene
            </Button>
          </div>
        ) : null}

        {!error && sessions && sessions.length === 0 ? (
          <p className="text-sm text-muted-foreground">Aktif oturum bulunamadı.</p>
        ) : null}

        {!error && sessions?.map((session) => (
          <div
            key={session.id}
            className="flex flex-col gap-2 rounded-md border border-border/70 bg-muted/20 p-3 sm:flex-row sm:items-start sm:justify-between"
          >
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <p className="font-medium">{session.device}</p>
                {session.isCurrent ? <Badge variant="secondary">Bu cihaz</Badge> : null}
              </div>
              <p className="flex items-start gap-1.5 text-sm text-muted-foreground">
                <MapPin className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>{session.location}</span>
              </p>
              <p className="text-xs text-muted-foreground">
                Giriş: {formatWhen(session.createdAt)} · Bitiş: {formatWhen(session.expiresAt)}
              </p>
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}
