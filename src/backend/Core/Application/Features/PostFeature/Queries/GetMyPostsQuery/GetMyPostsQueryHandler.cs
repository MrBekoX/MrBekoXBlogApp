using AutoMapper;
using AutoMapper.QueryableExtensions;
using BlogApp.Core.Application.Common.Interfaces.Persistence;
using BlogApp.Core.Application.Common.Errors;
using BlogApp.Core.Application.Common.Models;
using BlogApp.Core.Application.Features.PostFeature.DTOs;
using MediatR;
using Microsoft.EntityFrameworkCore;

namespace BlogApp.Core.Application.Features.PostFeature.Queries.GetMyPostsQuery;

public class GetMyPostsQueryHandler(
    IUnitOfWork unitOfWork,
    IMapper mapper) : IRequestHandler<GetMyPostsQueryRequest, Result<PaginatedList<PostListQueryDto>>>
{
    public async Task<Result<PaginatedList<PostListQueryDto>>> Handle(GetMyPostsQueryRequest request, CancellationToken cancellationToken)
    {
        var search = request.SearchTerm?.Trim();
        if (search?.Length > 200)
            return Result<PaginatedList<PostListQueryDto>>.Failure(Error.Validation("Title search exceeds 200 characters."));
        if (request.Status is { } status && !Enum.IsDefined(status))
            return Result<PaginatedList<PostListQueryDto>>.Failure(Error.Validation("Invalid post status."));

        var page = Math.Max(1, request.PageNumber);
        var pageSize = request.PageSize == 0 ? 10 : Math.Clamp(request.PageSize, 1, 100);
        var query = unitOfWork.PostsRead.GetAll()
            .Where(p => !p.IsDeleted && p.AuthorId == request.UserId);

        if (!string.IsNullOrEmpty(search))
        {
            // Keep both case conversions in the database's locale.
            query = query.Where(p => p.Title.ToLower().Contains(EF.Parameter(search).ToLower()));
        }
        if (request.Status is { } filterStatus)
            query = query.Where(p => p.Status == filterStatus);

        var totalCount = await query.CountAsync(cancellationToken);
        var offset = (long)(page - 1) * pageSize;
        if (offset >= totalCount)
            return Result<PaginatedList<PostListQueryDto>>.Success(new([], totalCount, page, pageSize));

        var posts = await query
            .OrderByDescending(p => p.CreatedAt)
            .ThenByDescending(p => p.Id)
            .Skip((int)offset)
            .Take(pageSize)
            .ProjectTo<PostListQueryDto>(mapper.ConfigurationProvider)
            .ToListAsync(cancellationToken);

        return Result<PaginatedList<PostListQueryDto>>.Success(
            new PaginatedList<PostListQueryDto>(posts, totalCount, page, pageSize));
    }
}



