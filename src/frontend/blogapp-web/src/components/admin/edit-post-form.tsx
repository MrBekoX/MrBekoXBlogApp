'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { PostEditor } from '@/components/admin/post-editor';
import { postsApi } from '@/lib/api';
import { fetchPostEditorOptions } from '@/lib/post-editor-drafts';
import { useAuthStore } from '@/stores/auth-store';
import { usePostsStore } from '@/stores/posts-store';
import type { BlogPost, Category, PostEditorDraft, PostEditorSnapshot, Tag } from '@/types';

interface LoadedEditor {
  post: BlogPost;
  draft?: PostEditorDraft;
  categories: Category[];
  tags: Tag[];
}

export function EditPostForm({ postId, returnTo }: { postId: string; returnTo: string }) {
  const [editor, setEditor] = useState<LoadedEditor | null>();
  const owner = useAuthStore((state) => state.user?.id);
  const updatePost = usePostsStore((state) => state.updatePost);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [post, draft, options] = await Promise.all([
          postsApi.getById(postId), postsApi.getEditorDraft(postId), fetchPostEditorOptions(),
        ]);
        if (cancelled) return;
        if (!post.success || !post.data || !draft.success) throw new Error('Editör verileri alınamadı.');
        setEditor({ post: post.data, draft: draft.data ?? undefined, ...options });
      } catch {
        if (!cancelled) setEditor(null);
      }
    }
    void load();
    return () => { cancelled = true; };
  }, [postId]);

  const saveDraft = useCallback(async (snapshot: PostEditorSnapshot, version: string | null) => {
    if (!owner || useAuthStore.getState().user?.id !== owner) throw new Error('Oturum değişti.');
    const response = await postsApi.saveEditorDraft(postId, snapshot, version);
    if (!response.success || !response.data) throw new Error('Taslak kaydedilemedi.');
    return response.data;
  }, [owner, postId]);

  if (editor === undefined) {
    return <div className="flex min-h-80 items-center justify-center"><Loader2 className="animate-spin" /></div>;
  }
  if (!editor) {
    return (
      <div className="flex min-h-80 flex-col items-center justify-center gap-4">
        <p>Yazı düzenleyicisi yüklenemedi.</p>
        <Button variant="outline" asChild><Link href={returnTo}>Yazılara dön</Link></Button>
      </div>
    );
  }

  const { post } = editor;
  const initialSnapshot: PostEditorSnapshot = editor.draft?.snapshot ?? {
    title: post.title,
    content: post.content,
    excerpt: post.excerpt || '',
    featuredImageUrl: post.featuredImageUrl || '',
    categoryIds: post.category ? [post.category.id] : [],
    tagNames: post.tags?.map((tag) => tag.name) ?? [],
  };

  return (
    <PostEditor
      initialSnapshot={initialSnapshot}
      initialReceipt={editor.draft}
      status={post.status}
      categories={editor.categories}
      tags={editor.tags}
      returnTo={returnTo}
      saveDraft={saveDraft}
      commitPost={async (snapshot, status, version) => {
        if (!owner || useAuthStore.getState().user?.id !== owner) return false;
        const updated = await updatePost(postId, {
          id: postId,
          ...snapshot,
          status,
          featuredImageUrl: snapshot.featuredImageUrl || undefined,
          editorDraftVersion: version ?? undefined,
          requireDraft: status === 'Draft',
          isFeatured: post.isFeatured,
          metaTitle: post.metaTitle,
          metaDescription: post.metaDescription,
          metaKeywords: post.metaKeywords,
        });
        if (!updated) toast.error(usePostsStore.getState().error || 'Yazı yayınlanamadı.');
        return Boolean(updated);
      }}
    />
  );
}
