using BlogApp.Core.Application.Common.Models;
using BlogApp.Core.Application.Features.PostFeature.DTOs;
using BlogApp.Core.Domain.Enums;
using MediatR;

namespace BlogApp.Core.Application.Features.PostFeature.Queries.GetMyPostsQuery;

public class GetMyPostsQueryRequest : IRequest<Result<PaginatedList<PostListQueryDto>>>
{
    public Guid UserId { get; init; }
    public int PageNumber { get; init; } = 1;
    public int PageSize { get; init; } = 10;
    public string? SearchTerm { get; init; }
    public PostStatus? Status { get; init; }
}

