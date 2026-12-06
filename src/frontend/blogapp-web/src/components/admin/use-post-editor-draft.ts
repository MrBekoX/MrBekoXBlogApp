'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import type { PostEditorSnapshot } from '@/types';

export type DraftReceipt = { version: string; updatedAt: string };
export type SaveEditorDraft = (snapshot: PostEditorSnapshot, version: string | null) => Promise<DraftReceipt>;

const AUTOSAVE_DELAY = 900;

function snapshotsEqual(left: PostEditorSnapshot, right: PostEditorSnapshot) {
  return left === right || (
    left.title === right.title &&
    left.content === right.content &&
    left.excerpt === right.excerpt &&
    left.featuredImageUrl === right.featuredImageUrl &&
    left.categoryIds.length === right.categoryIds.length &&
    left.categoryIds.every((value, index) => value === right.categoryIds[index]) &&
    left.tagNames.length === right.tagNames.length &&
    left.tagNames.every((value, index) => value === right.tagNames[index])
  );
}

export function usePostEditorDraft(
  initialSnapshot: PostEditorSnapshot,
  initialReceipt: DraftReceipt | undefined,
  snapshot: PostEditorSnapshot,
  saveDraft: SaveEditorDraft,
) {
  const [saved, setSaved] = useState(initialSnapshot);
  const [receipt, setReceipt] = useState(initialReceipt);
  const [isSaving, setIsSaving] = useState(false);
  const [saveError, setSaveError] = useState(false);
  const [isCommitting, setIsCommitting] = useState(false);
  const lastSaved = useRef(initialSnapshot);
  const version = useRef(initialReceipt?.version ?? null);
  const inFlight = useRef<Promise<boolean> | null>(null);
  const committing = useRef(false);
  const canLeave = useRef(false);
  const dirty = !snapshotsEqual(saved, snapshot);

  const saveNow = useCallback((force = false): Promise<boolean> => {
    if (committing.current || canLeave.current) return Promise.resolve(false);
    const save = (async () => {
      await inFlight.current;
      if (canLeave.current || (!force && snapshotsEqual(lastSaved.current, snapshot))) return true;
      setIsSaving(true);
      setSaveError(false);
      try {
        const nextReceipt = await saveDraft(snapshot, version.current);
        version.current = nextReceipt.version;
        lastSaved.current = snapshot;
        setReceipt(nextReceipt);
        setSaved(snapshot);
        return true;
      } catch {
        setSaveError(true);
        return false;
      } finally {
        setIsSaving(false);
      }
    })();
    inFlight.current = save;
    return save;
  }, [saveDraft, snapshot]);

  useEffect(() => {
    if (!dirty || isCommitting) return;
    const timer = window.setTimeout(() => void saveNow(), AUTOSAVE_DELAY);
    return () => window.clearTimeout(timer);
  }, [dirty, isCommitting, saveNow]);

  async function commit(publish: (draftVersion: string | null) => Promise<boolean>) {
    if (committing.current) return false;
    committing.current = true;
    setIsCommitting(true);
    try {
      await inFlight.current;
      const success = await publish(version.current);
      if (success) canLeave.current = true;
      return success;
    } finally {
      committing.current = false;
      setIsCommitting(false);
    }
  }

  useEditorExitGuard(dirty || isCommitting, canLeave);

  return { receipt, dirty, saveNow, isSaving, saveError, isCommitting, commit };
}

const LEAVE_WARNING = 'Kaydedilmemiş değişiklikler var. Sayfadan ayrılmak istiyor musunuz?';

type NavigationTraverseEvent = Event & {
  navigationType?: string;
  destination?: { sameDocument: boolean };
};

function useEditorExitGuard(dirty: boolean, canLeave: { current: boolean }) {
  useEffect(() => {
    if (!dirty) return;
    let approvedClick = false;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (canLeave.current || approvedClick) return;
      event.preventDefault();
      event.returnValue = '';
    };
    const onClick = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      if (!(event.target instanceof Element)) return;
      const anchor = event.target.closest<HTMLAnchorElement>('a[href]');
      if (!anchor || (anchor.target && anchor.target !== '_self') || anchor.hasAttribute('download')) return;
      const url = new URL(anchor.href, window.location.href);
      // Document navigations are covered by beforeunload. Guard same-origin client transitions.
      if (url.origin !== window.location.origin) return;
      if (url.pathname === window.location.pathname && url.search === window.location.search) return;
      if (!canLeave.current && !window.confirm(LEAVE_WARNING)) {
        event.preventDefault();
        event.stopPropagation();
      } else if (!canLeave.current) {
        approvedClick = true;
        // Do not mark the editor safe to leave after a canceled or intercepted click.
        window.setTimeout(() => { approvedClick = false; }, 0);
      }
    };
    const onTraverse = (event: NavigationTraverseEvent) => {
      if (event.cancelable && event.navigationType === 'traverse' && event.destination?.sameDocument && !canLeave.current) {
        if (!window.confirm(LEAVE_WARNING)) event.preventDefault();
      }
    };
    const navigation = (window as Window & { navigation?: EventTarget }).navigation;
    window.addEventListener('beforeunload', onBeforeUnload);
    document.addEventListener('click', onClick, { capture: true });
    navigation?.addEventListener('navigate', onTraverse);
    return () => {
      window.removeEventListener('beforeunload', onBeforeUnload);
      document.removeEventListener('click', onClick, { capture: true });
      navigation?.removeEventListener('navigate', onTraverse);
    };
  }, [dirty, canLeave]);
}
