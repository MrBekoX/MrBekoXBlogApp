import { describe, expect, it } from 'vitest';
import type { AgentRunCitation } from '@/types/agent';
import { articleCitationSection, profileCitationHref, resolveCitationLink } from './citations';

function profileCitation(overrides: Partial<AgentRunCitation> = {}): AgentRunCitation {
  return {
    kind: 'profile',
    title: 'Eğitim',
    url: '/about#education',
    sourceId: 'profile:sample-author:1:4f3b02e1:education:0',
    profileId: 'sample-author',
    profileRevision: 1,
    profileContentHash: '4f3b02e1',
    sectionId: 'education',
    chunkIndex: 0,
    ...overrides,
  };
}

describe('profile citation', () => {
  it('geçerli url + sectionId → dahili /about#bölüm bağlantısı', () => {
    expect(resolveCitationLink(profileCitation(), { articleSlug: 'bir-yazi' })).toEqual({
      type: 'profile',
      href: '/about#education',
      title: 'Eğitim',
      sectionId: 'education',
    });
  });

  it('makale slug’ına ASLA bağlanmaz', () => {
    const link = resolveCitationLink(profileCitation(), { articleSlug: 'bir-yazi' });
    expect(link.type === 'profile' && link.href.includes('/posts/')).toBe(false);
  });

  it.each([
    ['dış profil URL', { url: 'https://evil.example/about#education' }],
    ['protokol-göreli', { url: '//evil.example/about#education' }],
    ['javascript şeması', { url: 'javascript:alert(1)//#education' }],
    ['url sectionId ile eşleşmez', { url: '/about#teaching' }],
    ['büyük harfli anchor', { url: '/about#Education', sectionId: 'Education' }],
    ['anchor içinde HTML', { url: '/about#<img>', sectionId: '<img>' }],
    ['sectionId yok', { sectionId: null }],
    ['url yok', { url: null }],
    ['ek yol', { url: '/about/x#education' }],
    ['ek sorgu', { url: '/about?x=1#education' }],
  ])('%s → bağlantısız metin', (_label, overrides) => {
    const link = resolveCitationLink(profileCitation(overrides as Partial<AgentRunCitation>));
    expect(link.type).toBe('text');
    expect(profileCitationHref(profileCitation(overrides as Partial<AgentRunCitation>))).toBeNull();
  });

  it('128 karakteri aşan bölüm kimliği reddedilir', () => {
    const long = `a${'b'.repeat(128)}`;
    expect(profileCitationHref({ url: `/about#${long}`, sectionId: long })).toBeNull();
  });
});

describe('article citation', () => {
  const articleId = '11111111-1111-4111-8111-111111111111';
  const otherArticleId = '22222222-2222-4222-8222-222222222222';

  it('sourceId bölümünden /posts/{slug}#bölüm üretir', () => {
    expect(
      resolveCitationLink(
        { kind: 'article', articleId, title: 'B10 makale', sourceId: `article:${articleId}#giris` },
        { articleId, articleSlug: 'b10-makale' },
      ),
    ).toEqual({ type: 'article', href: '/posts/b10-makale#giris', title: 'B10 makale', section: 'giris' });
  });

  it('bölüm parçası URL-kodlanır', () => {
    const link = resolveCitationLink(
      { kind: 'article', articleId, sourceId: `article:${articleId}#bölüm "x"<y>` },
      { articleId, articleSlug: 'yazi' },
    );
    expect(link).toMatchObject({ type: 'article', href: `/posts/yazi#${encodeURIComponent('bölüm "x"<y>')}` });
  });

  it('bölümsüz kaynak makale köküne gider', () => {
    expect(resolveCitationLink({ kind: 'article', articleId, sourceId: `article:${articleId}` },
      { articleId, articleSlug: 'yazi' })).toMatchObject({
      href: '/posts/yazi',
      section: null,
    });
  });

  it('slug yoksa (makalesiz panel) bağlantı uydurulmaz', () => {
    expect(resolveCitationLink({ kind: 'article', articleId, sourceId: `article:${articleId}#giris` },
      { articleId }).type).toBe('text');
  });

  it.each([otherArticleId, null])('atıf kimliği %s açık makaleye bağlanmaz', (citedArticleId) => {
    expect(resolveCitationLink(
      { kind: 'article', articleId: citedArticleId, title: 'Kaynak makale', sourceId: `article:${otherArticleId}#giris` },
      { articleId, articleSlug: 'yazi' },
    )).toEqual({ type: 'text', kind: 'article', title: 'Kaynak makale', detail: '#giris' });
  });

  it('açık makale kimliği yoksa slug tek başına bağlantı üretmez', () => {
    expect(resolveCitationLink({ kind: 'article', articleId }, { articleSlug: 'yazi' }).type).toBe('text');
  });

  it('articleCitationSection', () => {
    expect(articleCitationSection('article:1#a')).toBe('a');
    expect(articleCitationSection('article:1#')).toBeNull();
    expect(articleCitationSection(null)).toBeNull();
  });
});

describe('web citation', () => {
  it('yalnız http(s) dış bağlantı', () => {
    expect(resolveCitationLink({ kind: 'web', title: 'Docs', url: 'https://learn.microsoft.com/x' })).toEqual({
      type: 'external',
      href: 'https://learn.microsoft.com/x',
      title: 'Docs',
    });
  });

  it.each(['javascript:alert(1)', 'data:text/html,x', '//evil.example', '/about#x', 'mailto:a@b.c', null])(
    '%s → bağlantısız metin',
    (url) => {
      expect(resolveCitationLink({ kind: 'web', url }).type).toBe('text');
    },
  );
});

describe('unknown kind', () => {
  it('bilinmeyen tür bağlantısız metindir', () => {
    expect(resolveCitationLink({ kind: 'mystery', url: 'https://example.com' })).toMatchObject({
      type: 'text',
      kind: 'mystery',
    });
  });
});
