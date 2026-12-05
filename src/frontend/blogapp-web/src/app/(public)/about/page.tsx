import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowLeft } from 'lucide-react';
import { fetchAuthorProfile } from '@/lib/server-api';
import { SITE_URL } from '@/lib/site-config';
import { ProfileAgentPanel } from '@/components/agent/profile-agent-panel';
import { ProfileMarkdown } from '@/components/profile/profile-markdown';
import { BreadcrumbSchema } from '@/components/seo/breadcrumb-schema';

// Read the current approved profile on every request so a replacement takes effect immediately.
export const dynamic = 'force-dynamic';

const PAGE_TITLE = 'Hakkımda';
const PAGE_DESCRIPTION = 'Yazılım geliştirme ve yürütülen web, mobil ve makine öğrenmesi projeleri.';

export const metadata: Metadata = {
  title: PAGE_TITLE,
  description: PAGE_DESCRIPTION,
  authors: null,
  creator: null,
  publisher: null,
  keywords: null,
  robots: { index: false, follow: true },
  openGraph: {
    title: PAGE_TITLE,
    description: PAGE_DESCRIPTION,
    url: `${SITE_URL}/about`,
    type: 'website',
    images: [],
  },
  twitter: {
    card: 'summary',
    title: PAGE_TITLE,
    description: PAGE_DESCRIPTION,
    images: [],
  },
  alternates: {
    canonical: `${SITE_URL}/about`,
  },
};

export default async function AboutPage() {
  const profile = await fetchAuthorProfile();
  const summary = profile?.sections.find((section) => section.sectionId === 'kisa-profil');
  const projects = profile?.sections.filter((section) => section.kind === 'project') ?? [];

  return (
    <article className="max-w-3xl font-mono">
      <Link
        href="/"
        aria-label="Ana sayfaya dön"
        className="mb-8 inline-flex items-center gap-2 text-xs text-gray-500 transition-colors hover:text-ide-primary"
      >
        <ArrowLeft className="h-3 w-3" aria-hidden="true" />
        <span>cd ~/</span>
      </Link>

      <header className="mb-8 space-y-3">
        <h1 className="glow-text font-[VT323] text-3xl uppercase leading-tight tracking-tight text-white md:text-4xl">
          {PAGE_TITLE}
        </h1>
        {summary ? (
          <div id={summary.anchor} className="scroll-mt-6">
            <ProfileMarkdown content={summary.body} />
          </div>
        ) : (
          <p className="text-sm leading-relaxed text-gray-300">
            Bilgisayar mühendisliği mezunu. Web ve mobil uygulamalar geliştiriyor.
          </p>
        )}
      </header>

      <section aria-labelledby="about-projects-title" className="mb-8 border-t border-ide-border/40 pt-6">
        <h2 id="about-projects-title" className="mb-4 text-lg text-white">Projeler</h2>
        {projects.length > 0 ? (
          <div className="space-y-6">
            {projects.map((project) => (
              <div key={project.sectionId} id={project.anchor} className="scroll-mt-6">
                {project.sectionId !== 'projects' && <h3 className="mb-2 text-sm text-white">{project.title}</h3>}
                <ProfileMarkdown content={project.body} />
              </div>
            ))}
          </div>
        ) : (
          <p role="status" className="text-sm text-gray-400" data-testid="profile-unavailable">
            Projeler şu anda görüntülenemiyor.
          </p>
        )}
      </section>

      {profile && summary && (
        <details className="mb-8 rounded border border-ide-border/60 bg-black/20">
          <summary className="cursor-pointer px-4 py-3 text-sm text-gray-300 hover:text-ide-primary">
            Profil asistanı
          </summary>
          <ProfileAgentPanel profileId={profile.profileId} />
        </details>
      )}

      <BreadcrumbSchema
        items={[
          { name: 'Ana Sayfa', url: '/' },
          { name: PAGE_TITLE, url: '/about' },
        ]}
      />
    </article>
  );
}
