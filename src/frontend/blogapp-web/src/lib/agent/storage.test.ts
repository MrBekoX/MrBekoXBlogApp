import { describe, expect, it } from 'vitest';
import {
  clearObsoleteArticleRuns,
  clearStoredRunId,
  isValidRunId,
  profileRunStorageKey,
  readStoredRunId,
  writeStoredRunId,
  type StorageLike,
} from './storage';

class MemoryStorage implements StorageLike {
  readonly map = new Map<string, string>();
  getItem(key: string): string | null {
    return this.map.has(key) ? (this.map.get(key) as string) : null;
  }
  setItem(key: string, value: string): void {
    this.map.set(key, value);
  }
  removeItem(key: string): void {
    this.map.delete(key);
  }
}

const ARTICLE = '1aaaaaaa-0000-4000-8000-000000000001';
const RUN_A = '11111111-1111-4111-8111-111111111111';
const RUN_B = '22222222-2222-4222-8222-222222222222';

describe('profile storage key', () => {
  it('profil kapsamını doğrular', () => {
    expect(profileRunStorageKey('sample-author')).toBe('agent-run:v2:profile:sample-author:who_am_i');
    expect(() => profileRunStorageKey('')).toThrow();
    expect(() => profileRunStorageKey('a:b')).toThrow();
    expect(() => profileRunStorageKey('a b')).toThrow();
  });
});

describe('clearObsoleteArticleRuns', () => {
  it('yalnız açılan makalenin eski çalışma kimliklerini siler', () => {
    const storage = new MemoryStorage();
    const legacy = `agent-run:${ARTICLE}`;
    const auto = `agent-run:v2:article:${ARTICLE}:auto`;
    const whoAmI = `agent-run:v2:article:${ARTICLE}:who_am_i`;
    const otherArticle = 'agent-run:v2:article:other-article:auto';
    const profile = profileRunStorageKey('sample-author');

    storage.setItem(legacy, RUN_A);
    storage.setItem(auto, RUN_B);
    storage.setItem(whoAmI, 'bad/value');
    storage.setItem(otherArticle, RUN_A);
    storage.setItem(profile, RUN_B);

    clearObsoleteArticleRuns(storage, ARTICLE);
    clearObsoleteArticleRuns(storage, ARTICLE);

    expect(storage.map).toEqual(new Map([
      [otherArticle, RUN_A],
      [profile, RUN_B],
    ]));
  });

  it('tarayıcı depolamayı engellediğinde hata vermez', () => {
    const storage = new MemoryStorage();
    storage.removeItem = () => { throw new Error('SecurityError'); };
    expect(() => clearObsoleteArticleRuns(storage, ARTICLE)).not.toThrow();
  });
});

describe('read/write/clear', () => {
  it('geçerli kimliği yazar/okur; biçim dışı değeri siler', () => {
    const storage = new MemoryStorage();
    const key = profileRunStorageKey('sample-author');
    writeStoredRunId(storage, key, RUN_A);
    expect(readStoredRunId(storage, key)).toBe(RUN_A);

    storage.setItem(key, 'bad/value');
    expect(readStoredRunId(storage, key)).toBeNull();
    expect(storage.getItem(key)).toBeNull();

    writeStoredRunId(storage, key, 'x/../y');
    expect(storage.getItem(key)).toBeNull();
  });

  it('clear yalnız beklenen run hâlâ kayıtlıysa siler (yarış güvenli)', () => {
    const storage = new MemoryStorage();
    const key = profileRunStorageKey('sample-author');
    storage.setItem(key, RUN_B);
    clearStoredRunId(storage, key, RUN_A); // eski run'ın temizliği yeni kaydı silmez
    expect(storage.getItem(key)).toBe(RUN_B);
    clearStoredRunId(storage, key, RUN_B);
    expect(storage.getItem(key)).toBeNull();
  });

  it('isValidRunId', () => {
    expect(isValidRunId(RUN_A)).toBe(true);
    expect(isValidRunId('')).toBe(false);
    expect(isValidRunId('a/b')).toBe(false);
    expect(isValidRunId(42)).toBe(false);
  });
});
