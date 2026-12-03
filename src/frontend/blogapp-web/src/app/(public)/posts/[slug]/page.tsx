import { Metadata } from 'next';
import { notFound } from 'next/navigation';
import Link from 'next/link';
import { format } from 'date-fns';
import { fetchPostBySlug } from '@/lib/server-api';
import { SITE_URL } from '@/lib/site-config';
import { getImageUrl } from '@/lib/utils';
import { Badge } from '@/components/ui/badge';
import { Separator } from '@/components/ui/separator';
import { Calendar, Eye, ArrowLeft, Tag, Clock } from 'lucide-react';
import { MarkdownRenderer } from '@/components/markdown-renderer';
import { ArticleAgentPanel } from '@/components/agent/article-agent-panel';
import { CommentsSection } from '@/components/comments/comments-section';
import { PostReadingTracker } from '@/components/layout/post-reading-tracker';
import { BlogPostingSchema } from '@/components/seo/blog-posting-schema';
import { BreadcrumbSchema } from '@/components/seo/breadcrumb-schema';
import { FAQSchema, extractFAQFromContent } from '@/components/seo/faq-schema';
import { postCategories } from '@/lib/post-categories';
import { postSearchDescription, postSearchTitle } from '@/lib/seo-text';
import { estimateReadingTimeMinutes } from '@/lib/markdown-headings';

interface PostPageProps {
  params: Promise<{ slug: string }>;
}

export async function generateMetadata({ params }: PostPageProps): Promise<Metadata> {
  const { slug } = await params;
  const post = await fetchPostBySlug(slug);

  if (!post) {
    return {
      title: 'Yazı Bulunamadı',
      description: 'Aradığınız yazı mevcut değil.',
      robots: { index: false, follow: false },
    };
  }

  const title = postSearchTitle(post);
  const description = postSearchDescription(post);
  const imageUrl = post.featuredImageUrl ? getImageUrl(post.featuredImageUrl) : undefined;
  const modifiedAt = post.updatedAt || post.publishedAt || post.createdAt;

  return {
    title,
    description,
    authors: post.author ? [{ name: post.author.fullName || post.author.userName }] : undefined,
    openGraph: {
      title,
      description,
      type: 'article',
      url: `${SITE_URL}/posts/${slug}`,
      publishedTime: post.publishedAt || post.createdAt,
      modifiedTime: modifiedAt,
      authors: post.author ? [post.author.fullName || post.author.userName] : undefined,
      images: imageUrl ? [{ url: imageUrl, alt: title }] : undefined,
      tags: post.tags?.map((tag) => tag.name),
    },
    twitter: {
      card: 'summary_large_image',
      title,
      description,
      images: imageUrl ? [imageUrl] : undefined,
    },
    alternates: {
      canonical: `${SITE_URL}/posts/${slug}`,
    },
  };
}

export default async function PostPage({ params }: PostPageProps) {
  const { slug } = await params;
  const post = await fetchPostBySlug(slug);

  if (!post) {
    notFound();
  }

  const categories = postCategories(post);
  const description = postSearchDescription(post, 200);
  const modifiedAt = post.updatedAt || post.publishedAt || post.createdAt;
  const hasExcerpt = Boolean(post.excerpt?.trim());
  const readingTimeMinutes =
    post.readingTimeMinutes && post.readingTimeMinutes > 0
      ? post.readingTimeMinutes
      : estimateReadingTimeMinutes(post.content);

  return (
    <PostReadingTracker
      pathname={`/posts/${slug}`}
      content={post.content}
      title={post.title}
      readingTimeMinutes={readingTimeMinutes}
    >
      <article className="max-w-3xl font-mono">
        {/* Back link */}
        <Link
          href="/posts"
          className="inline-flex items-center gap-2 text-xs text-gray-500 hover:text-ide-primary transition-colors mb-8"
        >
          <ArrowLeft className="w-3 h-3" />
          <span>cd ../posts/</span>
        </Link>

        {/* Post header */}
        <header className="mb-8 space-y-4">
          {/* Categories */}
          {categories.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {categories.map((category) => (
                <Link key={category.id} href={`/posts?categoryId=${category.id}`}>
                  <Badge
                    variant="outline"
                    className="text-[10px] border-ide-border text-gray-500 hover:border-ide-primary hover:text-ide-primary transition-colors"
                  >
                    {category.name}
                  </Badge>
                </Link>
              ))}
            </div>
          )}

          {/* Title */}
          <h1
            className="post-title text-3xl md:text-4xl text-white glow-text uppercase tracking-tight leading-tight"
            style={{ fontFamily: "'VT323', monospace" }}
          >
            {post.title}
          </h1>

          {hasExcerpt && (
            <p className="post-excerpt text-sm text-gray-400 leading-relaxed">
              {post.excerpt}
            </p>
          )}

          {/* Meta info */}
          <div className="flex flex-wrap items-center gap-4 text-xs text-gray-500">
            {post.author && (
              <span className="text-gray-400">
                <span className="text-gray-600">@</span>
                {post.author.userName}-MrBekoX
              </span>
            )}
            <span className="flex items-center gap-1">
              <Calendar className="w-3 h-3" />
              {format(new Date(post.publishedAt || post.createdAt), 'MMM d, yyyy')}
            </span>
            <span className="flex items-center gap-1">
              <Eye className="w-3 h-3" />
              {post.viewCount} görüntüleme
            </span>
            <span className="flex items-center gap-1">
              <Clock className="w-3 h-3" />
              {readingTimeMinutes} dk okuma
            </span>
          </div>
        </header>

        {/* Featured image */}
        {post.featuredImageUrl && (
          <div className="mb-8 overflow-hidden rounded border border-ide-border">
            <img
              src={getImageUrl(post.featuredImageUrl)}
              alt={post.title}
              className="w-full object-cover"
            />
          </div>
        )}

        <Separator className="my-6 bg-ide-border" />

        {/* Markdown content — MarkdownRenderer handles its own dark prose styling */}
        <MarkdownRenderer content={post.content} author="" />

        {/* Tags */}
        {post.tags && post.tags.length > 0 && (
          <>
            <Separator className="my-8 bg-ide-border" />
            <div className="flex flex-wrap items-center gap-2">
              <Tag className="w-3.5 h-3.5 text-gray-500" />
              {post.tags.map((tag) => (
                <Link key={tag.id} href={`/posts?tagId=${tag.id}`}>
                  <Badge
                    variant="outline"
                    className="text-[10px] border-ide-border text-gray-500 hover:border-ide-primary hover:text-ide-primary transition-colors cursor-pointer"
                  >
                    #{tag.name}
                  </Badge>
                </Link>
              ))}
            </div>
          </>
        )}

        {/* B10: makaleye soru sorma paneli (ayrı istemci bileşeni; mevcut düzeni etkilemez) */}
        {post.id && (
          <div className="my-8">
            <ArticleAgentPanel articleId={post.id} articleSlug={slug} />
          </div>
        )}

        {/* Comments */}
        <Separator className="my-10 bg-ide-border" />
        {post.id && <CommentsSection postId={post.id} />}

        {/* Schema.org — GEO optimized */}
        <BlogPostingSchema
          title={postSearchTitle(post)}
          description={description}
          slug={slug}
          content={post.content}
          publishedAt={post.publishedAt || post.createdAt}
          updatedAt={modifiedAt}
          featuredImageUrl={post.featuredImageUrl}
          author={post.author}
          tags={post.tags}
          categories={categories}
          hasExcerpt={hasExcerpt}
        />
        <BreadcrumbSchema
          items={[
            { name: 'Ana Sayfa', url: '/' },
            { name: 'Yazılar', url: '/posts' },
            { name: post.title, url: `/posts/${slug}` },
          ]}
        />
        <FAQSchema items={extractFAQFromContent(post.content)} />

      </article>
    </PostReadingTracker>
  );
}
