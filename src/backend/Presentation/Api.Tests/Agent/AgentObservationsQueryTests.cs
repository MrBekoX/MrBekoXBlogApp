using System.Text.Json;
using BlogApp.Core.Application.Common.Interfaces.Data;
using BlogApp.Core.Application.Features.AgentFeature.Commands.RecordAgentFeedbackCommand;
using BlogApp.Core.Application.Features.AgentFeature.Queries.GetAgentObservationsQuery;
using BlogApp.Core.Domain.Entities;
using BlogApp.Core.Domain.Enums;
using BlogApp.Infrastructure.Persistence;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Logging.Abstractions;
using Xunit;

namespace BlogApp.Presentation.Api.Tests.Agent;

/// <summary>
/// B10 yönetim gözlem sorgusu (plan admin listesi): backlog + en eski iş yaşı,
/// outbox derinlikleri + yayın gecikmesi + hata kayıtları, projection duplicate/
/// stale/quarantined sayıları, iş süreleri + iptal gecikmesi, geri bildirim özeti.
/// Hepsi mevcut tabloların okunmasıyla; agent şeması bölümü fixture DB'sinde
/// migrate edilmediği için null döner (graceful düşme davranışı da test edilir).
/// </summary>
[Collection("agent-b10")]
public class AgentObservationsQueryTests : IAsyncLifetime
{
    private readonly AgentB10DatabaseFixture _fixture;

    public AgentObservationsQueryTests(AgentB10DatabaseFixture fixture) => _fixture = fixture;

    public Task InitializeAsync() => _fixture.ResetAsync();

    public Task DisposeAsync() => Task.CompletedTask;

    private GetAgentObservationsQueryHandler CreateHandler(AppDbContext context) =>
        new(
            context,
            systemDbConnectionFactory: null, // agent şeması bu scratch DB'de yok → bölüm null
            NullLogger<GetAgentObservationsQueryHandler>.Instance);

    [Fact]
    public async Task Observations_EmptyDatabase_ReturnsZerosAndNullSections()
    {
        var result = await CreateHandler(_fixture.CreateContext()).Handle(
            new GetAgentObservationsQueryRequest { WindowHours = 24 }, CancellationToken.None);

        Assert.True(result.IsSuccess);
        Assert.Equal(0, result.Value!.Acceptance.ActiveRuns);
        Assert.Null(result.Value.Acceptance.OldestActiveRunAgeMinutes);
        Assert.Equal(0, result.Value.Outbox.Pending);
        Assert.Equal(0, result.Value.Projection.Duplicates);
        Assert.Null(result.Value.Jobs); // agent şeması yok: hata değil, bölüm null
        Assert.Equal(0, result.Value.Feedback.Total);
    }

    [Fact]
    public async Task Observations_AggregateRepeatedArticleGapsWithoutVisitorData()
    {
        await using var context = _fixture.CreateContext();
        var author = new User
        {
            UserName = $"gap-author-{Guid.NewGuid():N}",
            Email = $"gap-{Guid.NewGuid():N}@example.com",
            PasswordHash = "test-only-not-a-secret",
        };
        context.Users.Add(author);
        await context.SaveChangesAsync();

        BlogPost AddPost(string title, PostStatus status, bool isDeleted = false)
        {
            var post = new BlogPost
            {
                Title = title,
                Slug = $"gap-{Guid.NewGuid():N}",
                Content = "Article body",
                AuthorId = author.Id,
                Status = status,
                IsDeleted = isDeleted,
            };
            context.Posts.Add(post);
            return post;
        }

        var published = AddPost("Published guide", PostStatus.Published);
        var sparse = AddPost("One signal", PostStatus.Published);
        var draft = AddPost("Hidden draft", PostStatus.Draft);
        var deleted = AddPost("Deleted article", PostStatus.Published, isDeleted: true);
        await context.SaveChangesAsync();

        const string guestKey = "guest-test-key";
        const string question = "visitor-question-test-marker";
        const string unresolved = """{"unresolved_questions":["visitor-question-test-marker"]}""";
        var recent = DateTime.UtcNow.AddMinutes(-1);

        async Task SeedAsync(BlogPost? post, AgentRunStatus status, string? result, string sourceScope = "article",
            DateTime? terminalAt = null)
        {
            var run = await AgentB10TestHost.SeedRunAsync(context, ownerKey: guestKey,
                status: status, articleId: post?.Id, resultJson: result, terminalAt: terminalAt ?? recent);
            run.SourceScope = sourceScope;
            run.Question = question;
        }

        await SeedAsync(published, AgentRunStatus.PartiallyCompleted, unresolved);
        await SeedAsync(published, AgentRunStatus.Completed, unresolved, "article_and_web");
        await SeedAsync(published, AgentRunStatus.Completed, """{"unresolved_questions":[]}""");
        await SeedAsync(published, AgentRunStatus.Completed, unresolved, terminalAt: recent.AddDays(-2));
        await SeedAsync(published, AgentRunStatus.Failed, unresolved);
        await SeedAsync(published, AgentRunStatus.Cancelled, unresolved);
        await SeedAsync(published, AgentRunStatus.PartiallyCompleted, unresolved, "profile");
        await SeedAsync(sparse, AgentRunStatus.PartiallyCompleted, unresolved);
        await SeedAsync(draft, AgentRunStatus.PartiallyCompleted, unresolved);
        await SeedAsync(draft, AgentRunStatus.Completed, unresolved);
        await SeedAsync(deleted, AgentRunStatus.PartiallyCompleted, unresolved);
        await SeedAsync(deleted, AgentRunStatus.Completed, unresolved);
        await SeedAsync(null, AgentRunStatus.PartiallyCompleted, unresolved);
        await SeedAsync(null, AgentRunStatus.Completed, unresolved);
        await context.SaveChangesAsync();

        async Task<JsonElement> ReadGapsAsync(int windowHours)
        {
            await using var readContext = _fixture.CreateContext();
            var result = await CreateHandler(readContext).Handle(
                new GetAgentObservationsQueryRequest { WindowHours = windowHours }, CancellationToken.None);
            Assert.True(result.IsSuccess);
            var response = JsonSerializer.SerializeToElement(result.Value, new JsonSerializerOptions(JsonSerializerDefaults.Web));
            Assert.True(response.TryGetProperty("contentGaps", out var gaps), "Expected article gap counts in the admin response.");
            Assert.DoesNotContain(question, response.GetRawText(), StringComparison.Ordinal);
            Assert.DoesNotContain(guestKey, response.GetRawText(), StringComparison.Ordinal);
            return gaps;
        }

        var day = await ReadGapsAsync(24);
        var row = Assert.Single(day.GetProperty("articles").EnumerateArray());
        Assert.Equal(published.Id, row.GetProperty("articleId").GetGuid());
        Assert.Equal(published.Title, row.GetProperty("title").GetString());
        Assert.Equal(1, row.GetProperty("partialRuns").GetInt32());
        Assert.Equal(1, row.GetProperty("unresolvedCompletedRuns").GetInt32());
        Assert.False(day.GetProperty("sampleLimited").GetBoolean());

        var week = await ReadGapsAsync(168);
        var weekRow = Assert.Single(week.GetProperty("articles").EnumerateArray());
        Assert.Equal(2, weekRow.GetProperty("unresolvedCompletedRuns").GetInt32());
    }

    [Fact]
    public async Task Observations_CountsBacklogAndOutboxDepths()
    {
        var context = _fixture.CreateContext();
        await AgentB10TestHost.SeedRunAsync(context, status: AgentRunStatus.Accepted);
        await AgentB10TestHost.SeedRunAsync(context, status: AgentRunStatus.Completed,
            resultJson: """{"answer":"ok"}""", terminalAt: DateTime.UtcNow.AddSeconds(-30));

        context.OutboxMessages.Add(new OutboxMessage
        {
            MessageId = Guid.NewGuid().ToString("D"),
            MessageType = "agent.execute.requested",
            Exchange = "blog.agent.commands",
            RoutingKey = "agent.execute.requested.v1",
            EnvelopeJson = "{}",
            Status = AgentOutboxStatus.Pending,
            CreatedAt = DateTime.UtcNow.AddMinutes(-3),
        });
        context.OutboxMessages.Add(new OutboxMessage
        {
            MessageId = Guid.NewGuid().ToString("D"),
            MessageType = "agent.cancel.requested",
            Exchange = "blog.agent.commands",
            RoutingKey = "agent.cancel.requested.v1",
            EnvelopeJson = "{}",
            Status = AgentOutboxStatus.Published,
            CreatedAt = DateTime.UtcNow.AddMinutes(-2),
            PublishedAt = DateTime.UtcNow.AddMinutes(-2).AddSeconds(1),
            AttemptCount = 2,
        });
        await context.SaveChangesAsync();
        // SaveChanges interceptor'ı CreatedAt'i üzerine yazar (AppDbContext:56);
        // gözlem pencereleri için kayıt zamanlarını raw SQL ile geri tarihle
        // ("Status" dize saklanır — enum string conversion).
        await context.Database.ExecuteSqlRawAsync(
            "UPDATE outbox_messages SET \"CreatedAt\" = now() - interval '3 minutes' WHERE \"Status\" = 'Pending'");
        await context.Database.ExecuteSqlRawAsync(
            "UPDATE outbox_messages SET \"CreatedAt\" = now() - interval '2 minutes', \"PublishedAt\" = now() - interval '2 minutes' + interval '1 seconds' WHERE \"Status\" = 'Published'");

        var result = await CreateHandler(_fixture.CreateContext()).Handle(
            new GetAgentObservationsQueryRequest { WindowHours = 24 }, CancellationToken.None);

        Assert.True(result.IsSuccess);
        Assert.Equal(1, result.Value!.Acceptance.ActiveRuns);
        Assert.NotNull(result.Value.Acceptance.OldestActiveRunAgeMinutes);
        Assert.Equal(1, result.Value.Outbox.Pending);
        Assert.Equal(1, result.Value.Outbox.Published);
        // Yayın gecikmesi: ~1 sn; attempt toplamı hata sinyali verir.
        Assert.True(result.Value.Outbox.AveragePublishLatencySeconds is > 0 and < 60);
        Assert.Equal(2, result.Value.Outbox.AttemptSum);
        Assert.Equal(1, result.Value.Outbox.RecordsWithPublishErrors);
        // İş süresi: terminal run kabul→terminal ~2 dk içinde.
        Assert.NotNull(result.Value.Runs.AverageRunSeconds);
    }

    [Fact]
    public async Task Observations_CancelLatencyFromCancelOutbox()
    {
        var context = _fixture.CreateContext();
        var run = await AgentB10TestHost.SeedRunAsync(
            context,
            status: AgentRunStatus.Cancelled,
            terminalAt: DateTime.UtcNow.AddSeconds(-10));
        var cancelledAt = DateTime.UtcNow.AddMinutes(-1);
        context.OutboxMessages.Add(new OutboxMessage
        {
            MessageId = Guid.NewGuid().ToString("D"),
            MessageType = "agent.cancel.requested",
            Exchange = "blog.agent.commands",
            RoutingKey = "agent.cancel.requested.v1",
            CorrelationId = "obs",
            RunId = run.Id,
            EnvelopeJson = "{}",
            Status = AgentOutboxStatus.Published,
            CreatedAt = cancelledAt,
            PublishedAt = cancelledAt.AddSeconds(1),
        });
        await context.SaveChangesAsync();
        // CreatedAt interceptor'ı nedeniyle raw SQL ile geri tarihleme (yukarıdaki not).
        await context.Database.ExecuteSqlRawAsync(
            $"UPDATE outbox_messages SET \"CreatedAt\" = now() - interval '1 minutes' WHERE \"RunId\" = '{run.Id:D}'");

        var result = await CreateHandler(_fixture.CreateContext()).Handle(
            new GetAgentObservationsQueryRequest { WindowHours = 24 }, CancellationToken.None);

        Assert.True(result.IsSuccess);
        // İptal gecikmesi ~50 sn (kabul -2 dk, cancel -1 dk, terminal -10 sn).
        Assert.NotNull(result.Value!.Runs.AverageCancelLatencySeconds);
        Assert.True(result.Value.Runs.AverageCancelLatencySeconds is > 0 and < 120);
        Assert.Equal(1, result.Value.Runs.TerminalCounts.GetValueOrDefault("Cancelled"));
    }

    [Fact]
    public async Task Observations_ProjectionAndFeedbackSummaries()
    {
        var context = _fixture.CreateContext();
        var run = await AgentB10TestHost.SeedRunAsync(context);
        await AgentB10TestHost.SeedAppliedEventAsync(context, run.Id, 1, "agent.run.accepted");
        context.AgentEventInboxes.Add(new AgentEventInbox
        {
            ConsumerName = "backend-agent-events",
            MessageId = Guid.NewGuid(),
            MessageType = "agent.run.progressed",
            RunId = run.Id,
            EventSequence = 0,
            Status = "duplicate",
            CreatedAt = DateTime.UtcNow,
        });

        var feedback = new ProjectionAgentFeedbackStore(context);
        await feedback.WriteAsync(new AgentFeedbackRecord
        {
            RunId = run.Id,
            FeedbackKey = "obs-fb-1",
            Rating = 5,
        }, CancellationToken.None);
        await feedback.WriteAsync(new AgentFeedbackRecord
        {
            RunId = run.Id,
            FeedbackKey = "obs-fb-2",
            Rating = 3,
        }, CancellationToken.None);
        await context.SaveChangesAsync();

        var result = await CreateHandler(_fixture.CreateContext()).Handle(
            new GetAgentObservationsQueryRequest { WindowHours = 24 }, CancellationToken.None);

        Assert.True(result.IsSuccess);
        Assert.Equal(1, result.Value!.Projection.Applied);
        Assert.Equal(1, result.Value.Projection.Duplicates);
        Assert.Equal(2, result.Value.Feedback.Total);
        Assert.Equal(4.0, result.Value.Feedback.AverageRating);
        Assert.Equal(1, result.Value.Feedback.RatingCounts[5]);
        Assert.Equal(1, result.Value.Feedback.RatingCounts[3]);
    }
}
