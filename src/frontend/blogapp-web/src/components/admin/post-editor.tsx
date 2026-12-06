'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import dynamic from 'next/dynamic';
import { ArrowLeft, Eye, Loader2, Save, Send, X } from 'lucide-react';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog, DialogContent, DialogTitle, DialogTrigger } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';
import { MarkdownEditor } from '@/components/markdown-editor';
import { ImageUpload } from '@/components/image-upload';
import { editorSnapshotSchema } from '@/lib/post-editor-drafts';
import { usePostEditorDraft, type DraftReceipt, type SaveEditorDraft } from './use-post-editor-draft';
import type { Category, PostEditorSnapshot, PostStatus, Tag } from '@/types';

const MarkdownPreview = dynamic(() => import('@/components/markdown-renderer').then((module) => module.MarkdownRenderer));

interface PostEditorProps {
  initialSnapshot: PostEditorSnapshot;
  initialReceipt?: DraftReceipt;
  status?: PostStatus;
  returnTo: string;
  categories: Category[];
  tags: Tag[];
  saveDraft: SaveEditorDraft;
  commitPost: (snapshot: PostEditorSnapshot, status: PostStatus, version: string | null) => Promise<boolean>;
}

const statusLabels: Record<PostStatus, string> = { Draft: 'Taslak', Published: 'Yayında', Archived: 'Arşivde' };

export function PostEditor({ initialSnapshot, initialReceipt, status, returnTo, categories, tags, saveDraft, commitPost }: PostEditorProps) {
  const router = useRouter();
  const [snapshot, setSnapshot] = useState(initialSnapshot);
  const [tagInput, setTagInput] = useState('');
  const draft = usePostEditorDraft(initialSnapshot, initialReceipt, snapshot, saveDraft);
  const { isSaving, isCommitting } = draft;

  function edit<K extends keyof PostEditorSnapshot>(field: K, value: PostEditorSnapshot[K]) {
    setSnapshot((previous) => ({ ...previous, [field]: value }));
  }

  function addTag(value: string) {
    const name = value.trim().replace(/[\x00-\x1f\x7f<>"'&]/g, '').slice(0, 50).trim();
    if (name && !snapshot.tagNames.includes(name) && snapshot.tagNames.length < 100) {
      edit('tagNames', [...snapshot.tagNames, name]);
      setTagInput('');
    }
  }

  async function commit(statusToSave: PostStatus) {
    const validation = editorSnapshotSchema.safeParse(snapshot);
    if (!validation.success) {
      toast.error(validation.error.issues[0]?.message || 'Yazı alanlarını kontrol edin.');
      return;
    }
    if (!snapshot.title.trim() || !snapshot.content.trim()) {
      toast.error('Başlık ve içerik gerekli.');
      return;
    }
    const success = await draft.commit((version) => commitPost(snapshot, statusToSave, version));
    if (success) {
      toast.success(statusToSave === 'Published' ? 'Yazı yayınlandı' : 'Taslak kaydedildi');
      router.push(returnTo);
    }
  }

  async function saveWorkingDraft() {
    if (!status || status === 'Draft') {
      await commit('Draft');
      return;
    }
    if (await draft.saveNow(true)) toast.success('Taslak kaydedildi');
  }

  const saveStatus = isSaving ? 'Taslak kaydediliyor…'
    : draft.saveError ? 'Taslak kaydedilemedi. Değişiklikleriniz bu ekranda duruyor.'
    : draft.dirty ? 'Kaydedilmemiş değişiklikler var'
    : draft.receipt ? 'Taslak kaydedildi'
    : '';

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Button asChild variant="ghost" size="icon">
          <Link href={returnTo} aria-label="Yazılara dön"><ArrowLeft aria-hidden="true" /></Link>
        </Button>
        <h1 className="text-3xl font-bold tracking-tight">{status ? 'Yazıyı Düzenle' : 'Yeni Yazı Oluştur'}</h1>
        {status && <Badge variant={status === 'Published' ? 'default' : 'secondary'}>{statusLabels[status]}</Badge>}
      </div>

      <div className="sticky top-[calc(4rem+1px)] z-10 flex flex-wrap items-center gap-2 rounded-lg border bg-background/95 p-3 shadow-sm">
        <p role="status" className="min-w-0 flex-1 basis-40 text-sm text-muted-foreground">{saveStatus}</p>
        <Button type="button" variant="outline" disabled={isCommitting || isSaving} onClick={() => void saveWorkingDraft()}>
          {isSaving ? <Loader2 className="animate-spin" /> : <Save />} Taslak Kaydet
        </Button>
        <Dialog>
          <DialogTrigger asChild>
            <Button variant="outline"><Eye /> Önizle</Button>
          </DialogTrigger>
          <DialogContent className="max-h-[85dvh] overflow-y-auto sm:max-w-4xl">
            <DialogTitle>Taslak önizlemesi</DialogTitle>
            <MarkdownPreview title={snapshot.title || 'Başlıksız yazı'} content={snapshot.content} />
          </DialogContent>
        </Dialog>
        <Button type="button" disabled={isCommitting} onClick={() => void commit('Published')}>
          {isCommitting ? <Loader2 className="animate-spin" /> : <Send />}
          {status === 'Published' ? 'Değişiklikleri Yayınla' : 'Yayınla'}
        </Button>
      </div>

      <fieldset disabled={isCommitting} className="grid min-w-0 gap-6 lg:grid-cols-3">
        <div className="min-w-0 space-y-6 lg:col-span-2">
          <Card>
            <CardHeader><CardTitle>İçerik</CardTitle></CardHeader>
            <CardContent className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="title">Başlık</Label>
                <Input id="title" value={snapshot.title} maxLength={200} onChange={(event) => edit('title', event.target.value)} />
              </div>
              <div className="space-y-2">
                <Label>İçerik</Label>
                <MarkdownEditor
                  value={snapshot.content}
                  onChange={(content) => edit('content', content)}
                  placeholder="Yazı içeriğinizi Markdown formatında yazın..."
                  height={500}
                />
                <p className="text-right text-xs text-muted-foreground">{snapshot.content.length} / 500.000</p>
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Özet</CardTitle></CardHeader>
            <CardContent className="space-y-2">
              <Label htmlFor="excerpt">Kısa Açıklama</Label>
              <Textarea id="excerpt" value={snapshot.excerpt} maxLength={500} onChange={(event) => edit('excerpt', event.target.value)} />
            </CardContent>
          </Card>
        </div>

        <div className="min-w-0 space-y-6">
          <Card>
            <CardHeader><CardTitle>Kategori</CardTitle></CardHeader>
            <CardContent>
              <Select
                value={snapshot.categoryIds[0] || 'none'}
                onValueChange={(value) => edit('categoryIds', value === 'none' ? [] : [value])}
                disabled={isCommitting}
              >
                <SelectTrigger aria-label="Kategori"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">Kategori yok</SelectItem>
                  {categories.map((category) => <SelectItem key={category.id} value={category.id}>{category.name}</SelectItem>)}
                </SelectContent>
              </Select>
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle>Etiketler</CardTitle></CardHeader>
            <CardContent className="space-y-4">
              <div className="flex flex-wrap gap-2">
                {snapshot.tagNames.map((tag) => (
                  <Badge key={tag} variant="secondary" className="gap-1">
                    {tag}
                    <button type="button" aria-label={`${tag} etiketini kaldır`} onClick={() => edit('tagNames', snapshot.tagNames.filter((name) => name !== tag))}>
                      <X className="size-3" />
                    </button>
                  </Badge>
                ))}
              </div>
              {tags.length > 0 && (
                <Select value="" onValueChange={addTag} disabled={isCommitting}>
                  <SelectTrigger aria-label="Etiket seçin"><SelectValue placeholder="Etiket seçin" /></SelectTrigger>
                  <SelectContent>
                    {tags.filter((tag) => !snapshot.tagNames.includes(tag.name)).map((tag) => (
                      <SelectItem key={tag.id} value={tag.name}>{tag.name}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
              <div className="flex gap-2">
                <Input
                  aria-label="Yeni etiket"
                  placeholder="Yeni etiket ekle"
                  value={tagInput}
                  maxLength={50}
                  onChange={(event) => setTagInput(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter') addTag(tagInput);
                  }}
                />
                <Button type="button" variant="outline" onClick={() => addTag(tagInput)}>Ekle</Button>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle>Öne Çıkan Görsel</CardTitle></CardHeader>
            <CardContent className="space-y-4">
              <ImageUpload
                value={editorSnapshotSchema.shape.featuredImageUrl.safeParse(snapshot.featuredImageUrl).success ? snapshot.featuredImageUrl : undefined}
                onChange={(url) => edit('featuredImageUrl', url ?? '')}
                disabled={isCommitting}
              />
              <Label htmlFor="featured-image-url">Görsel URL&apos;si</Label>
              <Input id="featured-image-url" value={snapshot.featuredImageUrl} maxLength={2048} onChange={(event) => edit('featuredImageUrl', event.target.value)} />
            </CardContent>
          </Card>
        </div>
      </fieldset>
    </div>
  );
}
