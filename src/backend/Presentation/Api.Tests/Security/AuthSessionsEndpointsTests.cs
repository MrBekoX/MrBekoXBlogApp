using System.Data;
using System.Linq.Expressions;
using BlogApp.Core.Application.Common.Interfaces.Persistence;
using BlogApp.Core.Application.Common.Interfaces.Persistence.BlogPostRepository;
using BlogApp.Core.Application.Common.Interfaces.Persistence.CategoryRepository;
using BlogApp.Core.Application.Common.Interfaces.Persistence.CommentRepository;
using BlogApp.Core.Application.Common.Interfaces.Persistence.RefreshTokenRepository;
using BlogApp.Core.Application.Common.Interfaces.Persistence.TagRepository;
using BlogApp.Core.Application.Common.Interfaces.Persistence.UserRepository;
using BlogApp.Core.Application.Features.AuthFeature.Queries;
using BlogApp.Core.Domain.Entities;
using Xunit;

namespace BlogApp.Presentation.Api.Tests.Security;

public sealed class AuthSessionsQueryHandlerTests
{
    [Fact]
    public async Task ListsOnlyCallerSessionsAndMarksTheCurrentRefreshToken()
    {
        var ownerId = Guid.NewGuid();
        var tokens = new List<RefreshToken>
        {
            new()
            {
                Id = Guid.NewGuid(),
                Token = "owner-current",
                UserId = ownerId,
                CreatedAt = DateTime.UtcNow.AddMinutes(-10),
                ExpiresAt = DateTime.UtcNow.AddDays(7),
                CreatedByIp = "203.0.113.10",
                CreatedByUserAgent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
                CreatedByLocation = "TR · 203.0.113.10",
            },
            new()
            {
                Id = Guid.NewGuid(),
                Token = "owner-other",
                UserId = ownerId,
                CreatedAt = DateTime.UtcNow.AddMinutes(-20),
                ExpiresAt = DateTime.UtcNow.AddDays(7),
                CreatedByIp = "198.51.100.20",
                CreatedByUserAgent = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
                CreatedByLocation = "DE · 198.51.100.20",
            },
        };

        var result = await new GetAuthSessionsQueryHandler(new StubUnitOfWork(tokens))
            .Handle(new GetAuthSessionsQuery(ownerId, "owner-current"), CancellationToken.None);

        Assert.True(result.IsSuccess);
        Assert.Equal(2, result.Value!.Count);
        var current = Assert.Single(result.Value, session => session.IsCurrent);
        Assert.Equal("Safari · macOS", current.Device);
        Assert.Equal("TR · 203.0.113.10", current.Location);
        Assert.Equal("203.0.113.10", current.IpAddress);

        var other = Assert.Single(result.Value, session => !session.IsCurrent);
        Assert.Equal("Chrome · Android", other.Device);
        Assert.Equal("DE · 198.51.100.20", other.Location);
    }

    [Fact]
    public async Task FallsBackToIpWhenStoredLocationIsMissing()
    {
        var ownerId = Guid.NewGuid();
        var tokens = new List<RefreshToken>
        {
            new()
            {
                Id = Guid.NewGuid(),
                Token = "legacy",
                UserId = ownerId,
                CreatedAt = DateTime.UtcNow,
                ExpiresAt = DateTime.UtcNow.AddDays(1),
                CreatedByIp = "192.0.2.8",
            },
        };

        var result = await new GetAuthSessionsQueryHandler(new StubUnitOfWork(tokens))
            .Handle(new GetAuthSessionsQuery(ownerId, null), CancellationToken.None);

        Assert.True(result.IsSuccess);
        var session = Assert.Single(result.Value!);
        Assert.Equal("192.0.2.8", session.Location);
        Assert.False(session.IsCurrent);
        Assert.Equal("Bilinmeyen cihaz", session.Device);
    }

    private sealed class StubUnitOfWork(IReadOnlyList<RefreshToken> tokens) : IUnitOfWork
    {
        public IRefreshTokenReadRepository RefreshTokensRead { get; } = new StubRefreshTokenReadRepository(tokens);
        public IBlogPostReadRepository PostsRead => Unsupported<IBlogPostReadRepository>();
        public IBlogPostWriteRepository PostsWrite => Unsupported<IBlogPostWriteRepository>();
        public ICategoryReadRepository CategoriesRead => Unsupported<ICategoryReadRepository>();
        public ICategoryWriteRepository CategoriesWrite => Unsupported<ICategoryWriteRepository>();
        public ITagReadRepository TagsRead => Unsupported<ITagReadRepository>();
        public ITagWriteRepository TagsWrite => Unsupported<ITagWriteRepository>();
        public IUserReadRepository UsersRead => Unsupported<IUserReadRepository>();
        public IUserWriteRepository UsersWrite => Unsupported<IUserWriteRepository>();
        public ICommentReadRepository CommentsRead => Unsupported<ICommentReadRepository>();
        public ICommentWriteRepository CommentsWrite => Unsupported<ICommentWriteRepository>();
        public IRefreshTokenWriteRepository RefreshTokensWrite => Unsupported<IRefreshTokenWriteRepository>();
        public Task BeginTransactionAsync(CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task<ITransactionScope> BeginTransactionAsync(IsolationLevel isolationLevel, CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task AcquireTransactionLockAsync(long lockKey, CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task CommitTransactionAsync(CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task RollbackTransactionAsync(CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task<TResult> ExecuteResilientAsync<TResult>(Func<CancellationToken, Task<TResult>> operation, CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task<int> SaveChangesAsync(CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public ValueTask DisposeAsync() => ValueTask.CompletedTask;
        public void Dispose() { }

        private static T Unsupported<T>() => throw new NotSupportedException();
    }

    private sealed class StubRefreshTokenReadRepository(IReadOnlyList<RefreshToken> tokens) : IRefreshTokenReadRepository
    {
        public Task<IEnumerable<RefreshToken>> GetActiveTokensByUserIdAsync(Guid userId, CancellationToken cancellationToken = default)
            => Task.FromResult<IEnumerable<RefreshToken>>(tokens.Where(token => token.UserId == userId).ToList());

        public Task<RefreshToken?> GetByTokenAsync(string token, CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public IQueryable<RefreshToken> GetAll() => throw new NotSupportedException();
        public IQueryable<RefreshToken> GetWhere(Expression<Func<RefreshToken, bool>> predicate) => throw new NotSupportedException();
        public IQueryable<RefreshToken> Query() => throw new NotSupportedException();
        public Task<IEnumerable<RefreshToken>> GetAllAsync(CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task<IEnumerable<RefreshToken>> GetWhereAsync(Expression<Func<RefreshToken, bool>> predicate, CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task<RefreshToken?> GetByIdAsync(Guid id, CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task<RefreshToken?> GetSingleAsync(Expression<Func<RefreshToken, bool>> predicate, CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task<bool> ExistsAsync(Expression<Func<RefreshToken, bool>> predicate, CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task<int> CountAsync(CancellationToken cancellationToken = default) => throw new NotSupportedException();
        public Task<int> CountWhereAsync(Expression<Func<RefreshToken, bool>> predicate, CancellationToken cancellationToken = default) => throw new NotSupportedException();
    }
}
