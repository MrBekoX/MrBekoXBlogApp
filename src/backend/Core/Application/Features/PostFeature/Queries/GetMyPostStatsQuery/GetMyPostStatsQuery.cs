using BlogApp.Core.Application.Common.Interfaces.Persistence;
using BlogApp.Core.Application.Common.Models;
using BlogApp.Core.Domain.Enums;
using MediatR;
using Microsoft.EntityFrameworkCore;

namespace BlogApp.Core.Application.Features.PostFeature.Queries.GetMyPostStatsQuery;

public sealed record PostStats(int TotalPosts, int PublishedPosts, int DraftPosts, int ArchivedPosts, long TotalViews);

public sealed record GetMyPostStatsQueryRequest(Guid UserId) : IRequest<Result<PostStats>>;

public sealed class GetMyPostStatsQueryHandler(IUnitOfWork unitOfWork)
    : IRequestHandler<GetMyPostStatsQueryRequest, Result<PostStats>>
{
    public async Task<Result<PostStats>> Handle(GetMyPostStatsQueryRequest request, CancellationToken cancellationToken)
    {
        var stats = await unitOfWork.PostsRead.GetAll()
            .Where(post => !post.IsDeleted && post.AuthorId == request.UserId)
            .GroupBy(_ => 1)
            .Select(posts => new PostStats(
                posts.Count(),
                posts.Count(post => post.Status == PostStatus.Published),
                posts.Count(post => post.Status == PostStatus.Draft),
                posts.Count(post => post.Status == PostStatus.Archived),
                posts.Sum(post => (long)post.ViewCount)))
            .SingleOrDefaultAsync(cancellationToken);

        return Result<PostStats>.Success(stats ?? new PostStats(0, 0, 0, 0, 0));
    }
}
