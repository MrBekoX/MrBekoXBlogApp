using System.Net;
using System.Security.Claims;
using System.Text.Encodings.Web;
using System.Text.Json;
using BlogApp.BuildingBlocks.Metrics;
using BlogApp.Core.Application.Common.Interfaces.Data;
using BlogApp.Core.Application.Common.Interfaces.Messaging;
using BlogApp.Core.Application.Common.Interfaces.Persistence;
using BlogApp.Core.Application.Common.Interfaces.Services;
using BlogApp.Core.Application.Common.Messaging;
using BlogApp.Core.Application.Common.Options;
using BlogApp.Core.Application.Features.PostFeature.Mappings;
using BlogApp.Core.Application.Features.PostFeature.DTOs;
using BlogApp.Core.Application.Features.PostFeature.Rules;
using BlogApp.Core.Application.Features.PostFeature.Services;
using BlogApp.Core.Application.Features.PostFeature.Validators;
using BlogApp.Core.Domain.Entities;
using BlogApp.Core.Domain.Enums;
using BlogApp.Infrastructure.Messaging;
using BlogApp.Infrastructure.Persistence;
using BlogApp.Infrastructure.Persistence.Repositories;
using BlogApp.Infrastructure.Services;
using BlogApp.Presentation.Api.Endpoints;
using BlogApp.Presentation.Api.Extensions;
using FluentValidation;
using Microsoft.AspNetCore.Antiforgery;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.DataProtection;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.TestHost;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;
using Xunit;

namespace BlogApp.Presentation.Api.Tests.Messaging.Content;

[Collection("agent-content-sync-b8")]
public sealed partial class AdminPostManagementTests(ContentSyncDatabaseFixture fixture) : IAsyncLifetime
{
    private const string PostsPath = "/api/v1/posts";
    private const string TestScheme = "posts-test";
    private ContentSyncDatabaseFixture Database => fixture;

    public Task InitializeAsync() => fixture.ResetAsync();
    public Task DisposeAsync() => Task.CompletedTask;

    [Fact]
    public async Task Archive_PersistsArchivedAndOneTombstone_WhileUnpublishReturnsToDraft()
    {
        var owner = await fixture.SeedUserAsync();
        var archived = await fixture.SeedPostAsync(owner.Id, "Archived post", PostStatus.Published, contentRevision: 7);
        var unpublished = await fixture.SeedPostAsync(owner.Id, "Unpublished post", PostStatus.Published, contentRevision: 2);

        await using var host = await StartHostAsync();
        using var client = AuthenticatedClient(host, owner.Id, "Editor");
        await AddAntiforgeryTokenAsync(client);

        Assert.Equal(HttpStatusCode.OK, (await client.PostAsync($"{PostsPath}/{archived.Id}/archive", null)).StatusCode);
        Assert.Equal(HttpStatusCode.OK, (await client.PostAsync($"{PostsPath}/{archived.Id}/archive", null)).StatusCode);
        Assert.Equal(HttpStatusCode.OK, (await client.PostAsync($"{PostsPath}/{unpublished.Id}/unpublish", null)).StatusCode);

        await using var db = fixture.CreateContext();
        var archivedPost = await db.Posts.SingleAsync(p => p.Id == archived.Id);
        Assert.Equal(PostStatus.Archived, archivedPost.Status);
        Assert.NotNull(archivedPost.PublishedAt);
        Assert.Equal(8, archivedPost.ContentRevision);
        Assert.Equal(PostStatus.Draft, (await db.Posts.SingleAsync(p => p.Id == unpublished.Id)).Status);

        var outbox = await db.OutboxMessages.Select(message => message.EnvelopeJson).ToListAsync();
        Assert.Equal(2, outbox.Count);
        var payloads = outbox.Select(json => JsonSerializer.Deserialize<JsonElement>(json).GetProperty("payload"));
        var archivePayload = Assert.Single(payloads, payload => payload.GetProperty("article_id").GetGuid() == archived.Id);
        Assert.Equal("unpublished", archivePayload.GetProperty("action").GetString());
        Assert.Equal(8, archivePayload.GetProperty("article_revision").GetInt64());
        Assert.False(archivePayload.TryGetProperty("content_hash", out _));

        using var anonymous = host.GetTestClient();
        Assert.Equal(HttpStatusCode.NotFound, (await anonymous.GetAsync($"{PostsPath}/{archived.Id}")).StatusCode);
    }

    [Fact]
    public async Task OwnerWithoutStaffRole_CannotArchive()
    {
        var owner = await fixture.SeedUserAsync();
        var post = await fixture.SeedPostAsync(owner.Id, "Protected visibility", PostStatus.Published, contentRevision: 1);
        await using var host = await StartHostAsync();
        using var client = AuthenticatedClient(host, owner.Id, "Author");
        await AddAntiforgeryTokenAsync(client);

        Assert.Equal(HttpStatusCode.Forbidden, (await client.PostAsync($"{PostsPath}/{post.Id}/archive", null)).StatusCode);
        await using var db = fixture.CreateContext();
        Assert.Equal(PostStatus.Published, (await db.Posts.SingleAsync(p => p.Id == post.Id)).Status);
        Assert.Empty(await db.OutboxMessages.ToListAsync());
    }

    [Fact]
    public async Task MyPosts_SearchesTitleAndStatusBeforePaging_WithinCurrentOwner()
    {
        var owner = await fixture.SeedUserAsync();
        var other = await fixture.SeedUserAsync("other-owner");
        var first = NewPost(owner.Id, "Advanced 100% queues", PostStatus.Archived);
        var second = NewPost(owner.Id, "Basic 100% QUEUES", PostStatus.Archived);
        await using (var db = fixture.CreateContext())
        {
            db.Posts.AddRange(first, second,
                NewPost(owner.Id, "Published 100% queues", PostStatus.Published),
                NewPost(owner.Id, "Basic 1000 queues", PostStatus.Archived),
                NewPost(owner.Id, "Deleted 100% queues", PostStatus.Archived, deleted: true),
                NewPost(other.Id, "Other owner 100% queues", PostStatus.Archived));
            await db.SaveChangesAsync();
            await db.Posts.Where(post => post.Id == second.Id).ExecuteUpdateAsync(setters =>
                setters.SetProperty(post => post.CreatedAt, new DateTime(2025, 1, 1, 0, 0, 0, DateTimeKind.Utc)));
        }

        await using var host = await StartHostAsync();
        using var client = AuthenticatedClient(host, owner.Id, "Admin");
        const string query = "?status=Archived&searchTerm=%20100%25%20queues%20&pageSize=1";
        var pageOne = await GetDataAsync(client, $"{PostsPath}/my{query}&page=1");
        var pageTwo = await GetDataAsync(client, $"{PostsPath}/my{query}&page=2");

        Assert.Equal(2, pageOne.GetProperty("totalCount").GetInt32());
        Assert.Equal(2, pageOne.GetProperty("totalPages").GetInt32());
        Assert.Equal(first.Id, pageOne.GetProperty("items")[0].GetProperty("id").GetGuid());
        Assert.Equal(second.Id, pageTwo.GetProperty("items")[0].GetProperty("id").GetGuid());
        var farPage = await GetDataAsync(client, $"{PostsPath}/my{query}&page=2147483647");
        Assert.Empty(farPage.GetProperty("items").EnumerateArray());
    }

    [Theory]
    [InlineData("İstanbul")]
    [InlineData("istanbul")]
    public async Task MyPosts_UsesTheSameCaseMappingForTitleAndSearch(string search)
    {
        var owner = await fixture.SeedUserAsync();
        var post = await fixture.SeedPostAsync(owner.Id, "İstanbul gezi notları", PostStatus.Draft);
        await using var host = await StartHostAsync();
        using var client = AuthenticatedClient(host, owner.Id, "Author");

        var data = await GetDataAsync(client, $"{PostsPath}/my?searchTerm={Uri.EscapeDataString(search)}");

        var match = Assert.Single(data.GetProperty("items").EnumerateArray());
        Assert.Equal(post.Id, match.GetProperty("id").GetGuid());
    }

    [Fact]
    public async Task MyStats_AggregatesEveryOwnedPostWithLongViews()
    {
        var owner = await fixture.SeedUserAsync();
        var other = await fixture.SeedUserAsync("other-owner");
        await using (var db = fixture.CreateContext())
        {
            db.Posts.AddRange(Enumerable.Range(1, 100)
                .Select(index => NewPost(owner.Id, $"Published post {index}", PostStatus.Published, views: 1)));
            db.Posts.AddRange(
                NewPost(owner.Id, "Draft post", PostStatus.Draft, views: int.MaxValue),
                NewPost(owner.Id, "Archived post", PostStatus.Archived, views: int.MaxValue),
                NewPost(owner.Id, "Deleted post", PostStatus.Published, views: 50, deleted: true),
                NewPost(other.Id, "Other owner's post", PostStatus.Published, views: 10));
            await db.SaveChangesAsync();
        }

        await using var host = await StartHostAsync();
        using var client = AuthenticatedClient(host, owner.Id, "Admin");
        using var anonymous = host.GetTestClient();
        Assert.Equal(HttpStatusCode.Unauthorized, (await anonymous.GetAsync($"{PostsPath}/my/stats")).StatusCode);
        var stats = await GetDataAsync(client, $"{PostsPath}/my/stats");

        Assert.Equal(102, stats.GetProperty("totalPosts").GetInt32());
        Assert.Equal(100, stats.GetProperty("publishedPosts").GetInt32());
        Assert.Equal(1, stats.GetProperty("draftPosts").GetInt32());
        Assert.Equal(1, stats.GetProperty("archivedPosts").GetInt32());
        Assert.Equal(4_294_967_394L, stats.GetProperty("totalViews").GetInt64());
    }

    private static BlogPost NewPost(Guid author, string title, PostStatus status, int views = 0, bool deleted = false) => new()
    {
        AuthorId = author,
        Title = title,
        Slug = Guid.NewGuid().ToString("N"),
        Content = "A normal fixture article.",
        Status = status,
        ViewCount = views,
        IsDeleted = deleted,
    };

    private async Task<WebApplication> StartHostAsync()
    {
        var builder = WebApplication.CreateEmptyBuilder(new WebApplicationOptions
        {
            ApplicationName = typeof(AdminPostManagementTests).Assembly.FullName,
            EnvironmentName = "Testing"
        });
        builder.WebHost.UseTestServer();
        builder.Services.AddLogging();
        builder.Services.AddRouting();
        builder.Services.AddSwaggerServices();
        builder.Services.AddAuthentication(TestScheme)
            .AddScheme<AuthenticationSchemeOptions, TestAuthenticationHandler>(TestScheme, _ => { });
        builder.Services.AddAuthorization();
        builder.Services.AddDataProtection().UseEphemeralDataProtectionProvider();
        builder.Services.AddAntiforgery(options => options.HeaderName = "X-CSRF-Token");
        builder.Services.AddHttpContextAccessor();
        builder.Services.AddScoped<AppDbContext>(_ => fixture.CreateContext());
        builder.Services.AddScoped<IApplicationDbContext>(provider => provider.GetRequiredService<AppDbContext>());
        builder.Services.AddScoped<IUnitOfWork, UnitOfWork>();
        builder.Services.AddScoped<IPostBusinessRules, PostBusinessRules>();
        builder.Services.AddScoped<IPostAuthorizationService, PostAuthorizationService>();
        builder.Services.AddScoped<PostEditorDraftService>();
        builder.Services.AddScoped<IValidator<SavePostEditorDraftDto>, SavePostEditorDraftDtoValidator>();
        builder.Services.AddScoped<ICurrentUserService, CurrentUserService>();
        builder.Services.AddScoped<IOutboxWriter, EfOutboxWriter>();
        builder.Services.AddScoped<IAgentContentEventService, AgentContentEventService>();
        builder.Services.AddOptions<AgentMessagingSettings>();
        builder.Services.AddMemoryCache();
        builder.Services.AddDistributedMemoryCache();
        builder.Services.AddSingleton<CacheMetrics>();
        builder.Services.AddScoped<ICacheService, CacheService>();
        builder.Services.AddAutoMapper(_ => { }, typeof(Mapping).Assembly);
        builder.Services.AddMediatR(options => options.RegisterServicesFromAssembly(typeof(Mapping).Assembly));

        var app = builder.Build();
        app.UseRouting();
        app.UseAuthentication();
        app.UseAuthorization();
        app.RegisterPostsEndpoints();
        app.MapGet("/test/csrf", (HttpContext context, IAntiforgery antiforgery) =>
            antiforgery.GetAndStoreTokens(context).RequestToken!).RequireAuthorization();
        await app.StartAsync();
        return app;
    }

    private static HttpClient AuthenticatedClient(WebApplication host, Guid userId, string role)
    {
        var client = host.GetTestClient();
        client.DefaultRequestHeaders.Add("X-Test-User", userId.ToString());
        client.DefaultRequestHeaders.Add("X-Test-Role", role);
        return client;
    }

    private static async Task AddAntiforgeryTokenAsync(HttpClient client)
    {
        using var response = await client.GetAsync("/test/csrf");
        response.EnsureSuccessStatusCode();
        var cookie = Assert.Single(response.Headers.GetValues("Set-Cookie")).Split(';')[0];
        client.DefaultRequestHeaders.Add("Cookie", cookie);
        client.DefaultRequestHeaders.Add("X-CSRF-Token", await response.Content.ReadAsStringAsync());
    }

    private static async Task<JsonElement> GetDataAsync(HttpClient client, string path)
    {
        var json = JsonSerializer.Deserialize<JsonElement>(await client.GetStringAsync(path));
        Assert.True(json.GetProperty("success").GetBoolean());
        return json.GetProperty("data");
    }

    private sealed class TestAuthenticationHandler(IOptionsMonitor<AuthenticationSchemeOptions> options,
        ILoggerFactory logger, UrlEncoder encoder) : AuthenticationHandler<AuthenticationSchemeOptions>(options, logger, encoder)
    {
        protected override Task<AuthenticateResult> HandleAuthenticateAsync()
        {
            if (!Request.Headers.TryGetValue("X-Test-User", out var userId))
                return Task.FromResult(AuthenticateResult.NoResult());

            var identity = new ClaimsIdentity([
                new Claim(ClaimTypes.NameIdentifier, userId.ToString()),
                new Claim(ClaimTypes.Name, "posts-fixture"),
                new Claim(ClaimTypes.Role, Request.Headers["X-Test-Role"].ToString())
            ], TestScheme);
            return Task.FromResult(AuthenticateResult.Success(new AuthenticationTicket(new ClaimsPrincipal(identity), TestScheme)));
        }
    }
}
