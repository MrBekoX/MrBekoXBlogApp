'use client';

import { useEffect } from 'react';
import { usePathname } from 'next/navigation';
import { getTabLabel } from '@/lib/ide-tab-label';
import { useIdeTabsStore } from '@/stores/ide-tabs-store';

/** Public IDE rotalarını kapatılabilir sekme geçmişine kaydeder. */
export function IdeTabSync() {
  const pathname = usePathname();
  const openTab = useIdeTabsStore((s) => s.openTab);

  useEffect(() => {
    if (!pathname) return;
    if (pathname.startsWith('/mrbekox-console') || pathname.startsWith('/login') || pathname.startsWith('/register')) {
      return;
    }
    openTab({ href: pathname, label: getTabLabel(pathname) });
  }, [pathname, openTab]);

  return null;
}
