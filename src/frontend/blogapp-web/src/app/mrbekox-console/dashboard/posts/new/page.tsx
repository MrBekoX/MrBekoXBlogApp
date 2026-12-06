'use client';

import { Suspense, useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { PostEditor } from '@/components/admin/post-editor';
import { sanitizePostsReturnTo } from '@/lib/admin-posts-navigation';
import { clearNewPostDraft, fetchPostEditorOptions, restoreNewPostDraft, saveNewPostDraft } from '@/lib/post-editor-drafts';
import { useAuthStore } from '@/stores/auth-store';
import { usePostsStore } from '@/stores/posts-store';
import type { PostEditorSnapshot } from '@/types';

const EMPTY_SNAPSHOT: PostEditorSnapshot = {
  title: '', content: '', excerpt: '', featuredImageUrl: '', categoryIds: [], tagNames: [],
};

function NewPostEditor({ owner }: { owner: string }) {
  const params = useSearchParams();
  const createPost = usePostsStore((state) => state.createPost);
  const [editor, setEditor] = useState<{
    options: Awaited<ReturnType<typeof fetchPostEditorOptions>>;
    draft: ReturnType<typeof restoreNewPostDraft>;
  }>();

  useEffect(() => {
    let cancelled = false;
    void fetchPostEditorOptions().then((options) => {
      if (!cancelled) setEditor({ options, draft: restoreNewPostDraft(owner) });
    });
    return () => { cancelled = true; };
  }, [owner]);

  const saveDraft = useCallback(async (snapshot: PostEditorSnapshot) => {
    if (useAuthStore.getState().user?.id !== owner) throw new Error('Oturum değişti.');
    return saveNewPostDraft(owner, snapshot);
  }, [owner]);

  if (!editor) return <EditorLoading />;

  return (
    <PostEditor
      initialSnapshot={editor.draft?.snapshot ?? EMPTY_SNAPSHOT}
      initialReceipt={editor.draft}
      {...editor.options}
      returnTo={sanitizePostsReturnTo(params.get('returnTo'))}
      saveDraft={saveDraft}
      commitPost={async (snapshot, status, version) => {
        if (useAuthStore.getState().user?.id !== owner) return false;
        const created = await createPost({ ...snapshot, featuredImageUrl: snapshot.featuredImageUrl || undefined, status });
        if (created) clearNewPostDraft(owner, version);
        else toast.error(usePostsStore.getState().error || 'Yazı oluşturulamadı.');
        return Boolean(created);
      }}
    />
  );
}

function EditorLoading() {
  return <div className="flex min-h-80 items-center justify-center"><Loader2 className="animate-spin" /></div>;
}

export default function NewPostPage() {
  const owner = useAuthStore((state) => state.user?.id);
  return <Suspense fallback={<EditorLoading />}>{owner && <NewPostEditor key={owner} owner={owner} />}</Suspense>;
}
