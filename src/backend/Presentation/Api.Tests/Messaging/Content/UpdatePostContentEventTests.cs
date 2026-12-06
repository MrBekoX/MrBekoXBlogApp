using BlogApp.BuildingBlocks.Abstractions;
using BlogApp.Core.Application.Common.Interfaces.Persistence;
using BlogApp.Core.Application.Common.Interfaces.Services;
using BlogApp.Core.Application.Common.Messaging;
using BlogApp.Core.Application.Common.Models;
using BlogApp.Core.Application.Common.Security;
using BlogApp.Core.Application.Features.PostFeature.Commands.SaveDraftCommand;
using BlogApp.Core.Application.Features.PostFeature.Commands.UpdatePostCommand;
using BlogApp.Core.Application.Features.PostFeature.DTOs;
using BlogApp.Core.Application.Features.PostFeature.Rules;
using BlogApp.Core.Application.Features.PostFeature.Services;
using BlogApp.Core.Application.Features.PostFeature.Validators;
using BlogApp.Core.Domain.Entities;
using BlogApp.Core.Domain.Enums;
using BlogApp.Core.Domain.ValueObjects;
using BlogApp.Infrastructure.Messaging;
using BlogApp.Infrastructure.Persistence;
using BlogApp.Infrastructure.Persistence.Repositories;
using BlogApp.Infrastructure.Services;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using Xunit;
using Result = BlogApp.Core.Application.Common.Models.Result;

namespace BlogApp.Presentation.Api.Tests.Messaging.Content;

/// <summary>
/// B8 makale handler kablolama kanıtı: UpdatePostCommandHandler'ın additive içerik olay
/// satırları gerçek Postgres üzerinde uçtan uca doğrulanır — yayımlanmış makalenin içeriği
/// değişirse tek SaveChanges ile revision+olay yazılır; taslakta hiçbir şey yazılmaz.
/// </summary>
[Collection("agent-content-sync-b8")]
public class UpdatePostContentEventTests : IAsyncLifetime
{
    private readonly ContentSyncDatabaseFixture _fixture;

    public UpdatePostContentEventTests(ContentSyncDatabaseFixture fixture)
    {
        _fixture = fixture;
    }

    public Task InitializeAsync() => _fixture.ResetAsync();

    public Task DisposeAsync() => Task.CompletedTask;

    private UpdatePostCommandHandler CreateHandler(Guid userId)
    {
        var context = _fixture.CreateContext();
        return new UpdatePostCommandHandler(
            new UnitOfWork(context),
            new TestCurrentUser(userId),
            new AlwaysPassBusinessRules(),
            new FakeTagService(),
            new NoopCacheService(),
            new IdentitySanitizer(),
            new AgentContentEventService(
                new EfOutboxWriter(context),
                Options.Create(new BlogApp.Core.Application.Common.Options.AgentMessagingSettings()),
                NullLogger<AgentContentEventService>.Instance),
            context);
    }

    [Fact]
    public async Task UpdatePublishedContent_WritesRevisionAndEventInOneCommit()
    {
        var user = await _fixture.SeedUserAsync();
        var post = await _fixture.SeedPostAsync(user.Id, "Handler Published", PostStatus.Published, contentRevision: 1);

        var handler = CreateHandler(user.Id);
        var request = new UpdatePostCommandRequest
        {
            UpdatePostCommandRequestDto = new UpdatePostCommandDto
            {
                Id = post.Id,
                Title = post.Title,
                Content = "# Handler Published\n\nGuncel markdown icerik.",
                Excerpt = null,
                Status = "Published",
                TagNames = [],
                CategoryIds = [],
                IsFeatured = false,
            },
        };

        var result = await handler.Handle(request, CancellationToken.None);
        Assert.True(result.IsSuccess, result.ErrorDetail?.ToString() ?? "bilinmeyen hata");

        await using var verify = _fixture.CreateContext();
        var saved = await verify.Posts.AsNoTracking().SingleAsync(p => p.Id == post.Id);
        Assert.Equal(2, saved.ContentRevision);
        var message = await verify.OutboxMessages.AsNoTracking().SingleAsync();
        Assert.Equal("content.article.changed", message.MessageType);
    }

    [Fact]
    public async Task LegacySaveDraft_DoesNotMutatePublishedPost()
    {
        var owner = await _fixture.SeedUserAsync();
        var published = await _fixture.SeedPostAsync(owner.Id, "Live title", PostStatus.Published, contentRevision: 4);
        await using var context = _fixture.CreateContext();
        var handler = new SaveDraftCommandHandler(
            new UnitOfWork(context),
            new TestCurrentUser(owner.Id),
            new FakeTagService(),
            new IdentitySanitizer(),
            new AgentContentEventService(
                new EfOutboxWriter(context),
                Options.Create(new BlogApp.Core.Application.Common.Options.AgentMessagingSettings()),
                NullLogger<AgentContentEventService>.Instance));

        var result = await handler.Handle(new SaveDraftCommandRequest
        {
            SaveDraftCommandRequestDto = new SaveDraftCommandDto
            {
                Id = published.Id,
                Title = "Private working title",
                Content = "# Private working copy",
            },
        }, CancellationToken.None);

        await using var verify = _fixture.CreateContext();
        var saved = await verify.Posts.AsNoTracking().SingleAsync(post => post.Id == published.Id);
        Assert.Equal(published.Content, saved.Content);
        Assert.Equal(published.Title, saved.Title);
        Assert.Equal(published.Slug, saved.Slug);
        Assert.Equal(PostStatus.Published, saved.Status);
        Assert.Equal(4, saved.ContentRevision);
        Assert.False(result.IsSuccess);
        Assert.False(await verify.OutboxMessages.AnyAsync());
    }

    [Fact]
    public async Task EditorDraft_IsPrivateAndOnlyMatchingPublishClearsIt()
    {
        var owner = await _fixture.SeedUserAsync();
        var other = await _fixture.SeedUserAsync("second-editor");
        var published = await _fixture.SeedPostAsync(owner.Id, "Live title", PostStatus.Published, contentRevision: 4);
        var ownerSubject = new PostAuthorizationSubject(owner.Id, true, ["Author"]);
        var snapshot = new PostEditorSnapshotDto("", "# Unpublished edit", "Private excerpt", "", [], []);
        PostEditorDraftDto savedDraft;
        await using (var context = _fixture.CreateContext())
        {
            var service = new PostEditorDraftService(
                context, new PostAuthorizationService(new UnitOfWork(context)), new SavePostEditorDraftDtoValidator());

            var saved = await service.SaveAsync(published.Id, ownerSubject, new(snapshot, null), CancellationToken.None);
            Assert.True(saved.IsSuccess, saved.Error);
            savedDraft = Assert.IsType<PostEditorDraftDto>(saved.Value);

            var restored = await service.GetAsync(published.Id, ownerSubject, CancellationToken.None);
            Assert.Equal(snapshot.Content, restored.Value?.Snapshot.Content);
            Assert.Equal(savedDraft.Version, restored.Value?.Version);
            var duplicate = await service.SaveAsync(published.Id, ownerSubject, new(snapshot, null), CancellationToken.None);
            Assert.Equal(savedDraft.Version, duplicate.Value?.Version);

            var staleSave = await service.SaveAsync(
                published.Id, ownerSubject, new(snapshot with { Content = "Another tab" }, null), CancellationToken.None);
            Assert.Equal("editor_draft_conflict", staleSave.ErrorDetail?.Code);
            var otherAuthor = new PostAuthorizationSubject(other.Id, true, ["Author"]);
            Assert.False((await service.GetAsync(published.Id, otherAuthor, CancellationToken.None)).IsSuccess);
            Assert.False((await service.SaveAsync(published.Id, otherAuthor, new(snapshot, null), CancellationToken.None)).IsSuccess);

            var otherEditor = otherAuthor with { Roles = ["Editor"] };
            var emptyRead = await service.GetAsync(published.Id, otherEditor, CancellationToken.None);
            Assert.True(emptyRead.IsSuccess);
            Assert.Null(emptyRead.Value);
            Assert.Equal(published.Content, (await context.Posts.SingleAsync(post => post.Id == published.Id)).Content);
            Assert.False(await context.OutboxMessages.AnyAsync());
        }

        var publish = new UpdatePostCommandDto
        {
            Id = published.Id,
            Status = "Published",
            Title = published.Title,
            Content = snapshot.Content,
            Excerpt = snapshot.Excerpt,
            EditorDraftVersion = Guid.NewGuid(),
        };
        var stalePublish = await CreateHandler(owner.Id).Handle(
            new UpdatePostCommandRequest { UpdatePostCommandRequestDto = publish }, CancellationToken.None);
        Assert.Equal("editor_draft_conflict", stalePublish.ErrorDetail?.Code);
        await using (var beforePublish = _fixture.CreateContext())
        {
            Assert.Equal(savedDraft.Version, (await beforePublish.PostEditorDrafts.SingleAsync()).Version);
            Assert.Equal(published.Content, (await beforePublish.Posts.SingleAsync()).Content);
            Assert.False(await beforePublish.OutboxMessages.AnyAsync());
        }

        var successfulPublish = await CreateHandler(owner.Id).Handle(new UpdatePostCommandRequest
        {
            UpdatePostCommandRequestDto = publish with { EditorDraftVersion = savedDraft.Version },
        }, CancellationToken.None);
        Assert.True(successfulPublish.IsSuccess, successfulPublish.Error);
        await using var verify = _fixture.CreateContext();
        Assert.Empty(await verify.PostEditorDrafts.ToListAsync());
        var publicPost = await verify.Posts.SingleAsync();
        Assert.Equal(snapshot.Content, publicPost.Content);
        Assert.Equal(PostStatus.Published, publicPost.Status);
        Assert.Equal(5, publicPost.ContentRevision);
        Assert.Single(await verify.OutboxMessages.ToListAsync());
    }

    [Fact]
    public async Task SaveCanonicalDraft_DoesNotUnpublishIfStatusChangedInAnotherSession()
    {
        var user = await _fixture.SeedUserAsync();
        var post = await _fixture.SeedPostAsync(user.Id, "Published from another tab", PostStatus.Published);
        var result = await CreateHandler(user.Id).Handle(new UpdatePostCommandRequest
        {
            UpdatePostCommandRequestDto = new UpdatePostCommandDto
            {
                Id = post.Id, Title = post.Title, Content = "Working copy", RequireDraft = true, Status = "Draft",
            },
        }, CancellationToken.None);
        Assert.False(result.IsSuccess);
        await using var check = _fixture.CreateContext();
        var saved = await check.Posts.SingleAsync();
        Assert.Equal(PostStatus.Published, saved.Status);
        Assert.Equal(post.Content, saved.Content);
    }

    [Fact]
    public async Task UpdateDraft_WritesNoEvent()
    {
        var user = await _fixture.SeedUserAsync();
        var post = await _fixture.SeedPostAsync(user.Id, "Handler Draft", PostStatus.Draft);

        var handler = CreateHandler(user.Id);
        var request = new UpdatePostCommandRequest
        {
            UpdatePostCommandRequestDto = new UpdatePostCommandDto
            {
                Id = post.Id,
                Title = post.Title,
                Content = "# Handler Draft\n\nTaslak icerik.",
                Status = "Draft",
                TagNames = [],
                CategoryIds = [],
            },
        };

        var result = await handler.Handle(request, CancellationToken.None);
        Assert.True(result.IsSuccess, result.ErrorDetail?.ToString() ?? "bilinmeyen hata");

        await using var verify = _fixture.CreateContext();
        Assert.Equal(0, (await verify.Posts.AsNoTracking().SingleAsync(p => p.Id == post.Id)).ContentRevision);
        Assert.False(await verify.OutboxMessages.AnyAsync());
    }

    // ------------------------------------------------------------- test double'lar

    private sealed class TestCurrentUser(Guid userId) : ICurrentUserService
    {
        public Guid? UserId { get; } = userId;
        public string? UserName => "b8-test-user";
        public string? Email => "b8-test-user@example.com";
        public string? CorrelationId => "b8-test-correlation";
        public bool IsAuthenticated => true;
        public bool IsInRole(string roleName) => roleName is "Admin" or "Editor";
    }

    private sealed class AlwaysPassBusinessRules : IPostBusinessRules
    {
        public Task<Result> CheckPostExistsAsync(Guid postId) => Task.FromResult(Result.Success());
        public Task<Result> CheckUserCanEditPostAsync(Guid postId, Guid userId) => Task.FromResult(Result.Success());
        public Task<Result> CheckUserCanDeletePostAsync(Guid postId, Guid userId) => Task.FromResult(Result.Success());
        public Task<Result> CheckPostIsNotPublishedAsync(Guid postId) => Task.FromResult(Result.Success());
    }

    private sealed class FakeTagService : ITagService
    {
        public Task<List<Tag>> GetOrCreateTagsAsync(IEnumerable<string> tagNames, CancellationToken cancellationToken = default) =>
            Task.FromResult(new List<Tag>());
    }

    private sealed class IdentitySanitizer : IHtmlSanitizerService
    {
        public string? Sanitize(string? html) => html;
    }

    private sealed class NoopCacheService : ICacheService
    {
        public Task<T?> GetAsync<T>(string key, CancellationToken cancellationToken = default) => Task.FromResult(default(T));
        public Task SetAsync<T>(string key, T value, TimeSpan? expiration = null, CancellationToken cancellationToken = default) => Task.CompletedTask;
        public Task RemoveAsync(string key, CancellationToken cancellationToken = default) => Task.CompletedTask;
        public Task<bool> ExistsAsync(string key, CancellationToken cancellationToken = default) => Task.FromResult(false);
        public Task<T> GetOrSetAsync<T>(string key, Func<Task<T>> factory, TimeSpan? expiration = null, CancellationToken cancellationToken = default) => factory();
        public Task RemoveByPrefixAsync(string prefix, CancellationToken cancellationToken = default) => Task.CompletedTask;
        public Task<long> GetGroupVersionAsync(string groupName, CancellationToken cancellationToken = default) => Task.FromResult(1L);
        public Task RotateGroupVersionAsync(string groupName, CancellationToken cancellationToken = default) => Task.CompletedTask;
        public Task SetWithSoftExpirationAsync<T>(string key, T value, TimeSpan softExpiration, TimeSpan hardExpiration, CancellationToken cancellationToken = default) => Task.CompletedTask;
        public Task<CacheResult<T>> GetWithMetadataAsync<T>(string key, CancellationToken cancellationToken = default) =>
            Task.FromResult(new CacheResult<T>(Value: default, IsStale: false, IsHit: false));
        public Task<T> GetOrSetWithSwrAsync<T>(string key, Func<Task<T>> factory, TimeSpan softExpiration, TimeSpan? hardExpiration = null, CancellationToken cancellationToken = default) => factory();
        public Task<TResponse> GetOrSetWithSwrAsync<TRequest, TResponse>(
            string key, TRequest request, Func<Task<TResponse>> factory,
            TimeSpan softExpiration, TimeSpan? hardExpiration = null,
            CancellationToken cancellationToken = default) where TRequest : class =>
            factory();
    }
}
