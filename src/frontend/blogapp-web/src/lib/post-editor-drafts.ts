import { z } from 'zod/v4';
import { categoriesApi, tagsApi } from '@/lib/api';
import type { PostEditorSnapshot } from '@/types';

export const editorSnapshotSchema = z.object({
  title: z.string().max(200, 'Başlık en fazla 200 karakter olabilir.'),
  content: z.string().max(500000, 'İçerik en fazla 500.000 karakter olabilir.'),
  excerpt: z.string().max(500, 'Özet en fazla 500 karakter olabilir.'),
  featuredImageUrl: z.string().max(2048).refine(
    (value) => !value || (!value.startsWith('//') && !value.includes('\\') && /^(\/|https?:\/\/)/.test(value)),
    'Geçerli bir URL veya görsel yolu girin.',
  ),
  categoryIds: z.array(z.string()).max(1),
  tagNames: z.array(z.string().min(1).max(50)).max(100),
});

export async function fetchPostEditorOptions() {
  const [categories, tags] = await Promise.allSettled([categoriesApi.getAll(), tagsApi.getAll()]);
  return {
    categories: categories.status === 'fulfilled' && categories.value.success ? categories.value.data ?? [] : [],
    tags: tags.status === 'fulfilled' && tags.value.success ? tags.value.data ?? [] : [],
  };
}

const localDraftSchema = z.object({
  snapshot: editorSnapshotSchema,
  version: z.string(),
  updatedAt: z.iso.datetime(),
});

export function restoreNewPostDraft(userId: string) {
  try {
    const stored = window.localStorage.getItem(newPostDraftKey(userId));
    if (stored) {
      const draft = localDraftSchema.safeParse(JSON.parse(stored));
      if (draft.success) return draft.data;
    }
  } catch {
    // Browser storage may be disabled or contain data from an older version.
  }
  return undefined;
}

export function saveNewPostDraft(userId: string, snapshot: PostEditorSnapshot) {
  const draft = { snapshot, version: window.crypto.randomUUID(), updatedAt: new Date().toISOString() };
  window.localStorage.setItem(newPostDraftKey(userId), JSON.stringify(draft));
  return draft;
}

export function clearNewPostDraft(userId: string, version: string | null) {
  try {
    if (version && restoreNewPostDraft(userId)?.version === version) {
      window.localStorage.removeItem(newPostDraftKey(userId));
    }
  } catch {
    // A successful create stays successful when browser storage is unavailable.
  }
}

function newPostDraftKey(userId: string) {
  return `post-editor:new:v1:${userId}`;
}
