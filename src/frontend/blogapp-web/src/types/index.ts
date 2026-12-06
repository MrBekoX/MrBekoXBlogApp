// User types
export interface User {
  id: string;
  userName: string;
  email: string;
  fullName: string;
  avatarUrl?: string;
  role: string;
}

export interface AuthResponse {
  expiresAt: string;
  user: User;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface RegisterRequest {
  userName: string;
  email: string;
  password: string;
  confirmPassword: string;
  firstName?: string;
  lastName?: string;
}

// Post types
export interface BlogPost {
  id: string;
  title: string;
  slug: string;
  excerpt: string;
  content: string;
  featuredImageUrl?: string;
  status: PostStatus;
  viewCount: number;
  likeCount?: number;
  readingTimeMinutes?: number;
  publishedAt?: string;
  createdAt: string;
  updatedAt?: string;
  isFeatured?: boolean;
  metaTitle?: string;
  metaDescription?: string;
  metaKeywords?: string;
  author: Author;
  category?: Category;
  categories?: Category[];
  tags: Tag[];
}

export interface Author {
  id: string;
  userName: string;
  fullName: string;
  avatarUrl?: string;
}

export type PostStatus = 'Draft' | 'Published' | 'Archived';

export interface MyPostStats {
  totalPosts: number;
  publishedPosts: number;
  draftPosts: number;
  archivedPosts: number;
  totalViews: number;
}

export interface CreatePostRequest {
  title: string;
  content: string;
  excerpt: string;
  featuredImageUrl?: string;
  categoryIds: string[];
  tagNames: string[];
  status: PostStatus;
}

export interface UpdatePostRequest extends CreatePostRequest {
  id: string;
  editorDraftVersion?: string;
  requireDraft?: boolean;
  isFeatured?: boolean;
  metaTitle?: string;
  metaDescription?: string;
  metaKeywords?: string;
}

export type PostEditorSnapshot = Omit<CreatePostRequest, 'status' | 'featuredImageUrl'> & {
  featuredImageUrl: string;
};

export interface PostEditorDraft {
  snapshot: PostEditorSnapshot;
  version: string;
  updatedAt: string;
}

// Category types
export interface Category {
  id: string;
  name: string;
  slug: string;
  description?: string;
  postCount?: number;
}

export interface CreateCategoryRequest {
  name: string;
  description?: string;
}

// Tag types
export interface Tag {
  id: string;
  name: string;
  slug: string;
  postCount?: number;
}

export interface CreateTagRequest {
  name: string;
}

// Comment types
export interface Comment {
  id: string;
  content: string;
  authorName: string;
  authorEmail?: string;
  avatarUrl?: string;
  isApproved: boolean;
  createdAt: string;
  updatedAt?: string;
  userId?: string;
  parentCommentId?: string;
  replies?: Comment[];
}

export interface CreateCommentRequest {
  postId: string;
  content: string;
  authorName?: string;
  authorEmail?: string;
  parentCommentId?: string;
}

// Pagination types
export interface PaginatedResult<T> {
  items: T[];
  pageNumber: number;
  pageSize: number;
  totalCount: number;
  totalPages: number;
  hasPreviousPage: boolean;
  hasNextPage: boolean;
}

export interface PaginationParams {
  pageNumber?: number;
  pageSize?: number;
}

// API Response types
export interface ApiResponse<T> {
  data?: T;
  success: boolean;
  message?: string;
  errors?: string[];
}

// Media types
export interface ImageUploadResult {
  url: string;
  thumbnailUrl?: string;
  width: number;
  height: number;
  fileSize: number;
  contentType: string;
}

