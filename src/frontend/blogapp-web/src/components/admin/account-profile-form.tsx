'use client';

import { useEffect, useRef, useState, type FormEvent } from 'react';
import { User } from 'lucide-react';
import { toast } from 'sonner';
import { apiClient, getErrorMessage } from '@/lib/api';
import { useAuthStore } from '@/stores/auth-store';
import type { ApiResponse } from '@/types';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';

const PROFILE_PATH = '/auth/me/profile';

interface AccountProfile {
  firstName?: string | null;
  lastName?: string | null;
  email: string;
  bio?: string | null;
}

export function AccountProfileForm({ accountId }: { accountId: string }) {
  const [profile, setProfile] = useState<AccountProfile | null>(null);
  const [savedEmail, setSavedEmail] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [saving, setSaving] = useState(false);
  const pendingSave = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void apiClient.get<ApiResponse<AccountProfile>>(PROFILE_PATH, { signal: controller.signal })
      .then(({ data }) => {
        if (controller.signal.aborted) return;
        if (!data.success || !data.data) {
          setLoadError(data.message || 'Profil yüklenemedi.');
          return;
        }
        setProfile(data.data);
        setSavedEmail(data.data.email);
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setLoadError(getErrorMessage(error, 'Profil yüklenemedi.'));
      });
    return () => controller.abort();
  }, [retry]);

  useEffect(() => () => pendingSave.current?.abort(), []);

  const emailChanged = profile !== null && profile.email.trim().toLowerCase() !== savedEmail.toLowerCase();

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile || pendingSave.current || useAuthStore.getState().user?.id !== accountId) return;

    const controller = new AbortController();
    pendingSave.current = controller;
    setSaving(true);
    setSaveError(null);
    try {
      const { data } = await apiClient.put<ApiResponse<AccountProfile>>(PROFILE_PATH, {
        ...profile,
        ...(emailChanged ? { currentPassword } : {}),
      }, { signal: controller.signal });
      const currentUser = useAuthStore.getState().user;
      if (controller.signal.aborted || currentUser?.id !== accountId) return;
      if (!data.success || !data.data) {
        setSaveError(data.message || 'Profil kaydedilemedi.');
        return;
      }

      const updated = data.data;
      setProfile(updated);
      setSavedEmail(updated.email);
      useAuthStore.setState({ user: {
        ...currentUser,
        email: updated.email,
        fullName: [updated.firstName, updated.lastName].filter(Boolean).join(' '),
      } });
      toast.success('Profil ayarları kaydedildi');
    } catch (error) {
      if (!controller.signal.aborted) setSaveError(getErrorMessage(error, 'Profil kaydedilemedi.'));
    } finally {
      pendingSave.current = null;
      if (!controller.signal.aborted) {
        setCurrentPassword('');
        setSaving(false);
      }
    }
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <User className="h-5 w-5 text-primary" aria-hidden="true" />
          <CardTitle>Profil Bilgileri</CardTitle>
        </div>
        <CardDescription>Hesap bilgilerinizi düzenleyin</CardDescription>
      </CardHeader>
      <CardContent>
        {loadError ? (
          <div className="space-y-3">
            <p role="alert" className="text-sm text-destructive">{loadError}</p>
            <Button variant="outline" onClick={() => { setLoadError(null); setRetry(retry + 1); }}>Tekrar dene</Button>
          </div>
        ) : profile ? (
          <form className="space-y-4" onSubmit={save} aria-busy={saving}>
            <fieldset className="space-y-4" disabled={saving}>
              <div className="grid gap-4 md:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="profile-first-name">Ad</Label>
                  <Input id="profile-first-name" autoComplete="given-name" maxLength={50} value={profile.firstName ?? ''}
                    onChange={(event) => setProfile({ ...profile, firstName: event.target.value })} />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="profile-last-name">Soyad</Label>
                  <Input id="profile-last-name" autoComplete="family-name" maxLength={50} value={profile.lastName ?? ''}
                    onChange={(event) => setProfile({ ...profile, lastName: event.target.value })} />
                </div>
              </div>
              <div className="space-y-2">
                <Label htmlFor="profile-email">E-posta</Label>
                <Input id="profile-email" type="email" autoComplete="email" required maxLength={256} value={profile.email}
                  onChange={(event) => setProfile({ ...profile, email: event.target.value })} />
              </div>
              {emailChanged && (
                <div className="space-y-2">
                  <Label htmlFor="profile-current-password">E-posta değişikliği için mevcut şifre</Label>
                  <Input id="profile-current-password" type="password" autoComplete="current-password" required maxLength={100}
                    value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} />
                </div>
              )}
              <div className="space-y-2">
                <Label htmlFor="profile-bio">Biyografi</Label>
                <Textarea id="profile-bio" rows={3} maxLength={500} value={profile.bio ?? ''}
                  onChange={(event) => setProfile({ ...profile, bio: event.target.value })} />
              </div>
              <Button type="submit">{saving ? 'Kaydediliyor…' : 'Kaydet'}</Button>
            </fieldset>
            {saveError && <p role="alert" className="text-sm text-destructive">{saveError}</p>}
          </form>
        ) : (
          <p role="status" className="text-sm text-muted-foreground">Profil yükleniyor…</p>
        )}
      </CardContent>
    </Card>
  );
}
