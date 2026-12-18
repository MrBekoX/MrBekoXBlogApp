'use client';

import { useAuthStore } from '@/stores/auth-store';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Separator } from '@/components/ui/separator';
import { AccountProfileForm } from '@/components/admin/account-profile-form';
import { AuthSessionsCard } from '@/components/admin/auth-sessions-card';
import { Shield, Bell, Palette } from 'lucide-react';

export default function SettingsPage() {
  const accountId = useAuthStore((state) => state.user?.id);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Ayarlar</h1>
        <p className="text-muted-foreground">Hesap ve uygulama ayarlarınızı yönetin</p>
      </div>

      <div className="grid gap-6">
        {accountId && <AccountProfileForm key={accountId} accountId={accountId} />}
        {accountId && <AuthSessionsCard key={`sessions-${accountId}`} />}

        {/* Güvenlik Ayarları */}
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <Shield className="h-5 w-5 text-primary" />
              <CardTitle>Güvenlik</CardTitle>
            </div>
            <CardDescription>
              Şifre ve güvenlik ayarlarını yönetin
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="currentPassword">Mevcut Şifre</Label>
              <Input id="currentPassword" type="password" />
            </div>
            <div className="grid gap-4 md:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="newPassword">Yeni Şifre</Label>
                <Input id="newPassword" type="password" />
              </div>
              <div className="space-y-2">
                <Label htmlFor="confirmPassword">Şifre Tekrar</Label>
                <Input id="confirmPassword" type="password" />
              </div>
            </div>
            <Button variant="outline">Şifreyi Değiştir</Button>
          </CardContent>
        </Card>

        {/* Bildirim Ayarları */}
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <Bell className="h-5 w-5 text-primary" />
              <CardTitle>Bildirimler</CardTitle>
            </div>
            <CardDescription>
              E-posta bildirim tercihlerinizi ayarlayın
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <p className="font-medium">Yorum Bildirimleri</p>
                  <p className="text-sm text-muted-foreground">
                    Yazılarınıza yeni yorum geldiğinde bildirim alın
                  </p>
                </div>
                <Button variant="outline" size="sm">Açık</Button>
              </div>
              <Separator />
              <div className="flex items-center justify-between">
                <div>
                  <p className="font-medium">Haftalık Özet</p>
                  <p className="text-sm text-muted-foreground">
                    Haftalık istatistik özeti alın
                  </p>
                </div>
                <Button variant="outline" size="sm">Kapalı</Button>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Görünüm Ayarları */}
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <Palette className="h-5 w-5 text-primary" />
              <CardTitle>Görünüm</CardTitle>
            </div>
            <CardDescription>
              Arayüz görünüm tercihlerinizi ayarlayın
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="flex items-center justify-between">
              <div>
                <p className="font-medium">Tema</p>
                <p className="text-sm text-muted-foreground">
                  Açık veya koyu tema seçin
                </p>
              </div>
              <p className="text-sm text-muted-foreground">
                Tema değiştirmek için sağ üstteki tema butonunu kullanın
              </p>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

