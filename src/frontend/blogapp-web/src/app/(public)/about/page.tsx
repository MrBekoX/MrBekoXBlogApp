import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowLeft, ExternalLink } from 'lucide-react';
import { fetchAuthorProfile } from '@/lib/server-api';
import { SITE_URL } from '@/lib/site-config';
import { ProfileAgentPanel } from '@/components/agent/profile-agent-panel';
import { ProfileMarkdown } from '@/components/profile/profile-markdown';
import { BreadcrumbSchema } from '@/components/seo/breadcrumb-schema';
import { githubProfile, githubProjectGroups } from './github-projects';

// Read the current approved profile on every request so a replacement takes effect immediately.
export const dynamic = 'force-dynamic';

const PAGE_TITLE = 'Hakkımda';
const PAGE_DESCRIPTION = 'Yazılım geliştirme, GitHub’da yayımlanan geliştirici araçları, web ve mobil uygulama projeleri.';
const LEGACY_ABOUT_INTRO = 'Bilgisayar mühendisliği mezunu. Web ve mobil uygulamalar geliştiriyor.';
const ABOUT_INTRO = [
  'Merhaba, ben Berkay. Ağırlıklı olarak .NET ile backend sistemleri geliştiriyorum.',
  'Yazılım güvenliğine olan ilgim, geliştirdiğim sistemlere farklı bir gözle bakmamı sağlıyor.',
  'Bir özelliği tasarlarken kimin hangi işlemi yapabileceğini ve bir sorun çıktığında geriye dönüp izini nasıl süreceğimi de hesaba katıyorum.',
  'Açık kaynak projelerimde ise yapay zekâ destekli kod araçlarının bir projeyi nasıl anlayabileceği üzerine çalışıyorum.',
].join(' ');
const socialLinks = [
  { name: 'GitHub', href: githubProfile },
  { name: 'LinkedIn', href: 'https://www.linkedin.com/in/berkay-kaplan-133b35245/' },
  { name: 'X', href: 'https://x.com/mrbeko_' },
];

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
  const profileIntro = summary?.body.trim();
  // Replace the former default while honoring a separately edited profile summary.
  const intro = !profileIntro || profileIntro === LEGACY_ABOUT_INTRO ? ABOUT_INTRO : profileIntro;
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
        <div id={summary?.anchor ?? 'kisa-profil'} className="scroll-mt-6">
          <ProfileMarkdown content={intro} />
        </div>
        <nav aria-label="Sosyal hesaplar" className="flex flex-wrap gap-x-4 gap-y-2 pt-1 text-xs">
          {socialLinks.map(({ name, href }) => (
            <a
              key={name}
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 text-ide-primary underline-offset-4 hover:underline"
            >
              {name}
              <ExternalLink className="h-3 w-3" aria-hidden="true" />
            </a>
          ))}
        </nav>
      </header>

      <section aria-labelledby="about-projects-title" className="mb-8 border-t border-ide-border/40 pt-6">
        <h2 id="about-projects-title" className="mb-5 text-lg text-white">Projeler</h2>
        <div className="space-y-6">
          {githubProjectGroups.map((group) => (
            <div key={group.title}>
              <h3 className="mb-2 text-sm text-gray-300">{group.title}</h3>
              <ul className="grid gap-3 sm:grid-cols-2">
                {group.projects.map((project) => (
                  <li key={project.repository} className="flex min-w-0 flex-col rounded border border-ide-border/60 bg-black/20 p-3">
                    <h4 className="text-sm font-semibold">
                      <a
                        href={`${githubProfile}/${project.repository}`}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1.5 text-ide-primary underline-offset-4 hover:underline"
                      >
                        {project.name}
                        <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
                      </a>
                    </h4>
                    <p className="mt-2 mb-3 text-xs leading-relaxed text-gray-300">{project.description}</p>
                    <p className="mt-auto text-[11px] leading-relaxed text-gray-400">{project.technologies}</p>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>

        {projects.length > 0 && (
          <details className="mt-4 rounded border border-ide-border/60 bg-black/20">
            <summary className="cursor-pointer px-4 py-3 text-sm text-gray-300 hover:text-ide-primary">
              Profildeki proje notları
            </summary>
            <div className="space-y-6 px-4 pb-4">
              {projects.map((project) => (
                <div key={project.sectionId} id={project.anchor} className="scroll-mt-6">
                  {project.sectionId !== 'projects' && <h3 className="mb-2 text-sm text-white">{project.title}</h3>}
                  <ProfileMarkdown content={project.body} />
                </div>
              ))}
            </div>
          </details>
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
