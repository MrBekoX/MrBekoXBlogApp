#!/usr/bin/env node
/**
 * Yerel IDE doğrulama için minimal mock API (AI agent uçları yok).
 * Port: 5116 — NEXT_PUBLIC_API_URL / SERVER_API_URL varsayılanıyla uyumlu.
 */
import http from 'node:http';

const PORT = Number(process.env.IDE_MOCK_API_PORT || 5116);

const SAMPLE_CONTENT = `# Giriş

Bu yazı IDE Outline ve okuma çubuğunu doğrular.

## Mimari

Clean Architecture katmanları.

### Domain

Entity ve value object'ler.

### Application

CQRS komut ve sorguları.

## Terminal

\`grep\` ve Tab tamamlama burada test edilir.

## Sonuç

Okuma ilerlemesi status bar'da görünür.
`;

const posts = [
  {
    id: '11111111-1111-1111-1111-111111111111',
    title: 'IDE Outline Doğrulama Yazısı',
    slug: 'ide-outline-demo',
    excerpt: 'Outline, status bar ve terminal için örnek makale.',
    content: SAMPLE_CONTENT,
    featuredImageUrl: null,
    status: 'Published',
    viewCount: 42,
    likeCount: 0,
    readingTimeMinutes: 2,
    publishedAt: '2026-04-01T12:00:00Z',
    createdAt: '2026-04-01T12:00:00Z',
    updatedAt: '2026-04-01T12:00:00Z',
    metaTitle: null,
    metaDescription: null,
    author: {
      id: '22222222-2222-2222-2222-222222222222',
      userName: 'mrbekox',
      fullName: 'MrBekoX',
      avatarUrl: null,
    },
    category: { id: '33333333-3333-3333-3333-333333333333', name: 'IDE', slug: 'ide' },
    tags: [
      { id: '44444444-4444-4444-4444-444444444444', name: 'nextjs', slug: 'nextjs', postCount: 1 },
      { id: '55555555-5555-5555-5555-555555555555', name: 'terminal', slug: 'terminal', postCount: 1 },
    ],
  },
  {
    id: '66666666-6666-6666-6666-666666666666',
    title: 'Docker İpuçları',
    slug: 'docker-tips',
    excerpt: 'Konteyner notları',
    content: '## Docker\n\nCompose ile çalıştır.',
    featuredImageUrl: null,
    status: 'Published',
    viewCount: 10,
    likeCount: 0,
    readingTimeMinutes: 1,
    publishedAt: '2026-03-01T12:00:00Z',
    createdAt: '2026-03-01T12:00:00Z',
    author: {
      id: '22222222-2222-2222-2222-222222222222',
      userName: 'mrbekox',
      fullName: 'MrBekoX',
    },
    category: null,
    tags: [{ id: '44444444-4444-4444-4444-444444444444', name: 'nextjs', slug: 'nextjs', postCount: 1 }],
  },
];

const profile = {
  profileId: 'author-demo',
  revision: 94177,
  contentHash: 'a9b8c7d6e5f40123456789abcdef0123456789abcdef0123456789abcdef01234',
  language: 'tr',
  ownerName: 'ABOUT-FIXTURE-EXCLUDED-OWNER',
  status: 'public',
  sections: [
    {
      sectionId: 'kisa-profil',
      kind: 'bio',
      title: 'Kısa profil',
      body: 'Bilgisayar mühendisliği mezunu. Web ve mobil uygulamalar geliştiriyor.',
      notes: ['ABOUT-FIXTURE-EXCLUDED-SUMMARY-NOTE'],
    },
    {
      sectionId: 'fixture-status-dashboard',
      kind: 'project',
      title: 'Durum panosu örneği',
      body: 'Tarayıcı testi için örnek bir durum panosu.',
      notes: ['ABOUT-FIXTURE-EXCLUDED-PROJECT-NOTE'],
    },
    {
      sectionId: 'about-fixture-excluded-identity',
      kind: 'bio',
      title: 'ABOUT-FIXTURE-EXCLUDED-IDENTITY',
      body: 'ABOUT-FIXTURE-EXCLUDED-PERSONAL-DETAILS',
    },
    {
      sectionId: 'about-fixture-excluded-architecture',
      kind: 'approach',
      title: 'Mimari Yaklaşımlar',
      body: 'ABOUT-FIXTURE-EXCLUDED-ARCHITECTURE-DETAILS',
    },
  ],
  contactChannels: [
    { kind: 'website', label: 'ABOUT-FIXTURE-EXCLUDED-CONTACT', url: 'https://about-fixture-excluded-contact.example.invalid/' },
  ],
};

function ok(data) {
  return JSON.stringify({ success: true, data, message: null, errors: null });
}

function send(res, status, body, type = 'application/json') {
  res.writeHead(status, {
    'Content-Type': `${type}; charset=utf-8`,
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Credentials': 'true',
    'Access-Control-Allow-Headers': 'Content-Type, X-CSRF-TOKEN, Idempotency-Key',
    'Access-Control-Allow-Methods': 'GET,POST,PUT,DELETE,OPTIONS',
  });
  res.end(body);
}

function paginate(items, url) {
  const pageSize = Number(url.searchParams.get('pageSize') || 10);
  const pageNumber = Number(url.searchParams.get('pageNumber') || url.searchParams.get('page') || 1);
  const search = (url.searchParams.get('searchTerm') || url.searchParams.get('search') || '')
    .trim()
    .toLowerCase();
  let filtered = items;
  if (search) {
    filtered = items.filter(
      (p) =>
        p.title.toLowerCase().includes(search) ||
        p.slug.toLowerCase().includes(search) ||
        p.content.toLowerCase().includes(search),
    );
  }
  const start = (pageNumber - 1) * pageSize;
  const slice = filtered.slice(start, start + pageSize);
  return {
    items: slice,
    pageNumber,
    pageSize,
    totalCount: filtered.length,
    totalPages: Math.max(1, Math.ceil(filtered.length / pageSize)),
    hasPreviousPage: pageNumber > 1,
    hasNextPage: start + pageSize < filtered.length,
  };
}

const server = http.createServer((req, res) => {
  if (req.method === 'OPTIONS') {
    send(res, 204, '');
    return;
  }

  const url = new URL(req.url || '/', `http://127.0.0.1:${PORT}`);
  const path = url.pathname.replace(/\/+$/, '') || '/';

  if (path === '/api/v1/posts' || path === '/posts') {
    send(res, 200, ok(paginate(posts, url)));
    return;
  }

  const slugMatch = path.match(/\/(?:api\/v1\/)?posts\/slug\/([^/]+)$/);
  if (slugMatch) {
    const slug = decodeURIComponent(slugMatch[1]);
    const post = posts.find((p) => p.slug === slug);
    if (!post) {
      send(res, 404, JSON.stringify({ success: false, errors: ['not found'] }));
      return;
    }
    send(res, 200, ok(post));
    return;
  }

  if (path === '/api/v1/tags' || path === '/tags') {
    send(res, 200, ok(posts.flatMap((p) => p.tags).filter((t, i, arr) => arr.findIndex((x) => x.id === t.id) === i)));
    return;
  }

  if (path === '/api/v1/categories' || path === '/categories') {
    send(res, 200, ok([{ id: '33333333-3333-3333-3333-333333333333', name: 'IDE', slug: 'ide', postCount: 1 }]));
    return;
  }

  if (path === '/api/v1/profile' || path === '/profile') {
    send(res, 200, ok(profile));
    return;
  }

  if (path === '/api/v1/csrf-token' || path === '/csrf-token') {
    send(res, 200, ok({ token: 'mock-csrf' }));
    return;
  }

  send(res, 404, JSON.stringify({ success: false, errors: [`no route ${path}`] }));
});

server.listen(PORT, '127.0.0.1', () => {
  console.log(`[ide-mock-api] listening on http://127.0.0.1:${PORT}`);
});
