/**
 * Tek run için canlı kanal yaşam döngüsü (SignalR AgentRunsHub + SON ÇARE yoklama).
 *
 * Eski ArticleAgentPanel effect'inin bağlantıdan bağımsız çekirdeği; bağlantı
 * nesnesi ve zamanlayıcılar enjekte edilir (birim test edilebilir):
 * - Bildirim TETİKLEYİCİDİR: "RunUpdated" yalnız replay (ingest) başlatır; başka
 *   run'ın ya da imleçten geride kalan (duplicate/geç) bildirim yok sayılır.
 * - start → SubscribeToRun → 'live' + aradaki olaylar için bir replay.
 * - Bağlantı ya da grup üyeliği gecikirse, hata verirse veya kapanırsa
 *   POLL ms aralıklı replay yoklaması ('polling').
 * - Canlı kanalda daha seyrek replay ve durum kontrolü, kaçan bildirimleri yakalar.
 * - Yeniden bağlanınca grup üyeliği yenilenir, replay + durum tazelenir.
 * - dispose: yoklama durur, bağlantı kapanır, kanal 'connecting'e döner.
 */

import type { AgentRunNotification } from '@/types/agent';
import { shouldIngestNotification } from './session-model';

export type ChannelState = 'connecting' | 'live' | 'polling';

/** @microsoft/signalr HubConnection'ın kullanılan alt kümesi. */
export interface RunHubConnection {
  on(methodName: string, handler: (payload: AgentRunNotification) => void): void;
  onreconnected(callback: (connectionId?: string) => void): void;
  onreconnecting?(callback: (error?: Error) => void): void;
  onclose(callback: (error?: Error) => void): void;
  start(): Promise<void>;
  invoke(methodName: string, ...args: unknown[]): Promise<unknown>;
  stop(): Promise<void>;
}

export interface RunChannelTimers {
  setTimeout: (callback: () => void, ms: number) => unknown;
  clearTimeout: (handle: unknown) => void;
}

export interface OpenRunChannelOptions {
  runId: string;
  connection: RunHubConnection;
  getLastSequence: () => number;
  /** Commit edilmiş replay'i oku (getEvents after=imleç). */
  ingest: () => Promise<void> | void;
  /** Yetkili durum/sonuç tazeleme (GET /runs/{id}). */
  refresh: () => Promise<unknown> | void;
  setChannel: (state: ChannelState) => void;
  pollMs: number;
  timers?: RunChannelTimers;
}

const defaultTimers: RunChannelTimers = {
  setTimeout: (callback, ms) => globalThis.setTimeout(callback, ms),
  clearTimeout: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>),
};

/** Kanalı açar; dönen fonksiyon kanalı kapatır (effect cleanup). */
export function openRunChannel(options: OpenRunChannelOptions): () => void {
  const { runId, connection, pollMs } = options;
  const timers = options.timers ?? defaultTimers;

  let disposed = false;
  let polling = false;
  let pollingEpoch = 0;
  let pollTimer: unknown = null;
  let connectionWaitTimer: unknown = null;
  let subscriptionTimer: unknown = null;
  let subscriptionEpoch = 0;
  let liveTimer: unknown = null;
  let liveEpoch = 0;

  const reconcile = () => Promise.allSettled([
    Promise.resolve().then(() => options.ingest()),
    Promise.resolve().then(() => options.refresh()),
  ]);

  const stopLiveReconciliation = () => {
    liveEpoch += 1;
    if (liveTimer !== null) timers.clearTimeout(liveTimer);
    liveTimer = null;
  };

  const startLiveReconciliation = () => {
    stopLiveReconciliation();
    const epoch = liveEpoch;
    const interval = Math.max(pollMs * 4, 10000);
    const schedule = () => {
      liveTimer = timers.setTimeout(() => {
        liveTimer = null;
        if (disposed || liveEpoch !== epoch) return;
        // Recover both committed events whose notification was lost and
        // backend-only status changes while group membership appears healthy.
        void reconcile().finally(() => {
          if (!disposed && liveEpoch === epoch) schedule();
        });
      }, interval);
    };
    schedule();
  };

  const stopPollingFallback = () => {
    polling = false;
    pollingEpoch += 1;
    if (pollTimer !== null) {
      timers.clearTimeout(pollTimer);
      pollTimer = null;
    }
  };

  const stopConnectionWait = () => {
    if (connectionWaitTimer !== null) timers.clearTimeout(connectionWaitTimer);
    connectionWaitTimer = null;
  };

  const startPollingFallback = () => {
    stopConnectionWait();
    if (disposed || polling) return;
    stopLiveReconciliation();
    polling = true;
    const epoch = ++pollingEpoch;
    options.setChannel('polling');
    const poll = () => {
      pollTimer = timers.setTimeout(() => {
        pollTimer = null;
        if (disposed || !polling || pollingEpoch !== epoch) return;
        // Status remains authoritative even when terminal replay was already consumed.
        void reconcile()
          .finally(() => {
            if (!disposed && polling && pollingEpoch === epoch) poll();
          });
      }, pollMs);
    };
    poll();
  };

  const watchPendingConnection = () => {
    if (!polling) connectionWaitTimer = timers.setTimeout(startPollingFallback, pollMs);
  };

  const invalidateSubscription = () => {
    subscriptionEpoch += 1;
    stopConnectionWait();
    if (subscriptionTimer !== null) timers.clearTimeout(subscriptionTimer);
    subscriptionTimer = null;
  };

  const subscribe = () => {
    invalidateSubscription();
    stopLiveReconciliation();
    const epoch = subscriptionEpoch;
    let attempts = 0;
    const isCurrent = () => !disposed && subscriptionEpoch === epoch;
    if (!polling) options.setChannel('connecting');
    const attempt = async () => {
      if (!isCurrent()) return;
      watchPendingConnection();
      try {
        await connection.invoke('SubscribeToRun', runId);
        if (!isCurrent()) return;
        stopConnectionWait();
        stopPollingFallback();
        options.setChannel('live');
        startLiveReconciliation();
        await reconcile();
      } catch {
        if (!isCurrent()) return;
        // A transport connection without group membership cannot deliver this run.
        startPollingFallback();
        const retryDelay = [1000, 3000][attempts++];
        if (retryDelay !== undefined) {
          subscriptionTimer = timers.setTimeout(() => {
            subscriptionTimer = null;
            void attempt();
          }, retryDelay);
        }
      }
    };
    void attempt();
  };

  // 1) Canlı kanal: AgentRunsHub (B5) — sahipliği backend doğrulayan grup üyeliği.
  connection.on('RunUpdated', (payload: AgentRunNotification) => {
    if (disposed) return;
    // Başka run / duplicate-geç bildirim: replay imlecinden geride kalmışsa yok say.
    if (!shouldIngestNotification(payload, runId, options.getLastSequence())) return;
    void Promise.resolve().then(() => options.ingest()).catch(() => undefined);
  });

  connection.onreconnected(() => {
    if (disposed) return;
    // A new connection loses its old groups. Only successful membership is live.
    subscribe();
  });

  connection.onreconnecting?.(() => {
    if (disposed) return;
    invalidateSubscription();
    startPollingFallback();
  });

  connection.onclose(() => {
    if (disposed) return;
    // Yeniden bağlanma denemeleri tükendi: SON ÇARE yoklama.
    invalidateSubscription();
    startPollingFallback();
  });

  watchPendingConnection();
  connection
    .start()
    .then(() => {
      if (!disposed) subscribe();
    })
    .catch(() => {
      // Canlı kanal hiç kurulamadı: SON ÇARE replay yoklaması.
      if (!disposed) startPollingFallback();
    });

  return () => {
    disposed = true;
    invalidateSubscription();
    stopPollingFallback();
    stopLiveReconciliation();
    connection.stop().catch(() => undefined);
    options.setChannel('connecting');
  };
}
