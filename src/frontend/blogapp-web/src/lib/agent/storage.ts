/**
 * Profil panelinin son çalışma kimliğini saklar. Makale paneli açılışta
 * önceki sürümlerin o makaleye ait çalışma kimliklerini temizler.
 */

import { hasControlOrSpace } from '@/lib/safe-url';

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

const KEY_PREFIX = 'agent-run:v2';

/** Run kimliği biçimi (GUID ve benzeri güvenli karakterler; yol ayracı yok). */
const RUN_ID_PATTERN = /^[A-Za-z0-9_-]{1,128}$/;
function assertSegment(value: string | null | undefined, name: string): string {
  // Anahtar segmenti: boş, ":" içeren veya boşluk/kontrol karakterli kimlik kabul edilmez.
  if (
    typeof value !== 'string' ||
    value.length === 0 ||
    value.length > 256 ||
    value.includes(':') ||
    hasControlOrSpace(value)
  ) {
    throw new Error(`invalid ${name} for agent storage key`);
  }
  return value;
}

export function isValidRunId(value: unknown): value is string {
  return typeof value === 'string' && RUN_ID_PATTERN.test(value);
}

/** /about profil paneli anahtarı (konu her zaman who_am_i). */
export function profileRunStorageKey(profileId: string): string {
  return `${KEY_PREFIX}:profile:${assertSegment(profileId, 'profileId')}:who_am_i`;
}

export function clearObsoleteArticleRuns(storage: StorageLike, articleId: string): void {
  const segment = assertSegment(articleId, 'articleId');
  const articleKey = `${KEY_PREFIX}:article:${segment}`;
  clearStoredRunId(storage, `agent-run:${segment}`);
  clearStoredRunId(storage, `${articleKey}:auto`);
  clearStoredRunId(storage, `${articleKey}:who_am_i`);
}

/** Kayıtlı run kimliğini okur; biçim dışı değer silinir ve null döner. */
export function readStoredRunId(storage: StorageLike, key: string): string | null {
  let value: string | null;
  try {
    value = storage.getItem(key);
  } catch {
    return null;
  }
  if (value === null) return null;
  if (!isValidRunId(value)) {
    try {
      storage.removeItem(key);
    } catch {
      // yok say
    }
    return null;
  }
  return value;
}

export function writeStoredRunId(storage: StorageLike, key: string, runId: string): void {
  if (!isValidRunId(runId)) return;
  try {
    storage.setItem(key, runId);
  } catch {
    // kota/gizli mod: kalıcılık yalnız kolaylıktır
  }
}

/** Anahtarı yalnız hâlâ beklenen run'ı gösteriyorsa siler (yarış güvenli). */
export function clearStoredRunId(storage: StorageLike, key: string, expectedRunId?: string): void {
  try {
    if (expectedRunId !== undefined && storage.getItem(key) !== expectedRunId) return;
    storage.removeItem(key);
  } catch {
    // yok say
  }
}

/** Tarayıcı localStorage'ı (erişim engelliyse null). */
export function getBrowserStorage(): StorageLike | null {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return null;
    return window.localStorage;
  } catch {
    return null;
  }
}
