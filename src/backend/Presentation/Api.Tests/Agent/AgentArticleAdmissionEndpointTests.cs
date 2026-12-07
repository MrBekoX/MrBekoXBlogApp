using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Asp.Versioning;
using BlogApp.Core.Application.Common.Errors;
using BlogApp.Core.Application.Common.Models;
using BlogApp.Core.Application.Features.AgentFeature.Collaboration;
using BlogApp.Core.Application.Features.AgentFeature.Commands.AcceptAgentRunCommand;
using BlogApp.Core.Application.Features.AgentFeature.Commands.RequestCollaborationResumeCommand;
using BlogApp.Core.Application.Features.AgentFeature.Commands.ResumeAgentRunCommand;
using BlogApp.Core.Application.Features.AgentFeature.Commands.SubmitCollaborationConfirmationCommand;
using BlogApp.Presentation.Api.Endpoints;
using BlogApp.Presentation.Api.Services;
using MediatR;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Xunit;

namespace BlogApp.Presentation.Api.Tests.Agent;

public sealed class AgentArticleAdmissionEndpointTests
{
    private const string ArticleId = "fa86c057-3610-42a0-8c9e-a1161474d185";

    [Theory]
    [InlineData("messages", null, null, null, "ArticleId")]
    [InlineData("messages", "00000000-0000-0000-0000-000000000000", null, null, "ArticleId")]
    [InlineData("messages", ArticleId, " WHO_AM_I ", "auto", "ConversationTopic")]
    [InlineData("messages", ArticleId, "other_topic", "fast", "ConversationTopic")]
    [InlineData("messages", ArticleId, "auto", " DEEP_RESEARCH ", "ModePreference")]
    [InlineData("messages", ArticleId, "auto", "other_mode", "ModePreference")]
    [InlineData("research", ArticleId, "auto", null, "ModePreference")]
    public async Task PublicAgentRejectsRequestsOutsideArticleScope(
        string endpoint, string? articleId, string? topic, string? mode, string field)
    {
        var recording = new AdmissionRecording();
        await using var app = await StartAsync(recording);
        using var client = app.GetTestClient();
        using var response = await client.PostAsJsonAsync($"/api/v1/agent/{endpoint}",
            new { question = "Bu yazıda ne anlatılıyor?", articleId, conversationTopic = topic, modePreference = mode });

        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
        using var body = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        Assert.False(body.RootElement.GetProperty("success").GetBoolean());
        Assert.Single(body.RootElement.GetProperty("fieldErrors").GetProperty(field).EnumerateArray());
        Assert.Null(recording.Request);
        Assert.False(response.Headers.Contains("Set-Cookie"));
    }

    [Theory]
    [InlineData(null, null, "auto")]
    [InlineData(" FaSt ", " AUTO ", "fast")]
    [InlineData("analysis", "auto", "analysis")]
    public async Task PublicAgentAcceptsArticleWithSupportedMode(string? preference, string? topic, string expectedMode)
    {
        var recording = new AdmissionRecording();
        await using var app = await StartAsync(recording);
        using var client = app.GetTestClient();
        using var response = await client.PostAsJsonAsync("/api/v1/agent/messages", new
        {
            question = "Bu yazıda ne anlatılıyor?", articleId = ArticleId,
            modePreference = preference, conversationTopic = topic,
        });

        Assert.Equal(HttpStatusCode.Accepted, response.StatusCode);
        var accepted = Assert.IsType<AcceptAgentRunCommandRequest>(recording.Request);
        Assert.Equal(Guid.Parse(ArticleId), accepted.ArticleId);
        Assert.Equal("auto", accepted.ConversationTopic);
        Assert.Equal(expectedMode, accepted.ModePreference);
        Assert.True(Guid.TryParse(accepted.GuestSessionId, out _));
    }

    [Theory]
    [InlineData("resume")]
    [InlineData("collaboration/confirmation")]
    [InlineData("collaboration/resume")]
    public async Task PublicAgentRejectsLegacyRunActionsBeforeSendingCommands(string endpoint)
    {
        var recording = new AdmissionRecording();
        await using var app = await StartAsync(recording);
        using var client = app.GetTestClient();
        var contentHash = new string('a', 64);
        using var response = await client.PostAsJsonAsync($"/api/v1/agent/runs/{Guid.NewGuid():D}/{endpoint}", new
        {
            expectedInputVersion = 1,
            proposalId = Guid.NewGuid(),
            submittedContentHash = contentHash,
            expectedContentHash = contentHash,
        });

        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
        using var body = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        Assert.False(body.RootElement.GetProperty("success").GetBoolean());
        Assert.Single(body.RootElement.GetProperty("errors").EnumerateArray());
        Assert.Equal(0, recording.LegacyMutations);
        Assert.False(response.Headers.Contains("Set-Cookie"));
    }

    [Fact]
    public async Task DisabledLegacyEndpointStillReportsAnInvalidRunId()
    {
        var recording = new AdmissionRecording();
        await using var app = await StartAsync(recording);
        using var client = app.GetTestClient();
        using var response = await client.PostAsJsonAsync("/api/v1/agent/runs/invalid/resume", new { expectedInputVersion = 1 });

        Assert.Equal(HttpStatusCode.BadRequest, response.StatusCode);
        using var body = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        Assert.Contains("run_id", Assert.Single(body.RootElement.GetProperty("errors").EnumerateArray()).GetString());
        Assert.Equal(0, recording.LegacyMutations);
    }

    private static async Task<WebApplication> StartAsync(AdmissionRecording recording)
    {
        var builder = WebApplication.CreateBuilder();
        builder.WebHost.UseTestServer();
        builder.Services.AddSingleton(recording);
        builder.Services.AddMediatR(config => config.RegisterServicesFromAssembly(typeof(AgentEndpoints).Assembly));
        builder.Services.AddTransient<IRequestHandler<AcceptAgentRunCommandRequest, Result<AgentRunAcceptedDto>>, RecordingHandler>();
        builder.Services.AddTransient<IRequestHandler<ResumeAgentRunCommandRequest, Result<AgentRunResumeDto>>,
            RecordingLegacyMutation<ResumeAgentRunCommandRequest, AgentRunResumeDto>>();
        builder.Services.AddTransient<IRequestHandler<SubmitCollaborationConfirmationRequest, Result<CollaborateSubmitResult>>,
            RecordingLegacyMutation<SubmitCollaborationConfirmationRequest, CollaborateSubmitResult>>();
        builder.Services.AddTransient<IRequestHandler<RequestCollaborationResumeRequest, Result<CollaborateResumeResult>>,
            RecordingLegacyMutation<RequestCollaborationResumeRequest, CollaborateResumeResult>>();
        builder.Services.AddHttpContextAccessor();
        builder.Services.AddScoped<IAgentGuestSessionService, AgentGuestSessionService>();
        builder.Services.AddApiVersioning(options => options.ApiVersionReader = new UrlSegmentApiVersionReader());
        var app = builder.Build();
        app.RegisterAgentEndpoints();
        await app.StartAsync();
        return app;
    }

    private sealed class AdmissionRecording
    {
        public AcceptAgentRunCommandRequest? Request { get; set; }

        public int LegacyMutations { get; set; }
    }

    private sealed class RecordingHandler(AdmissionRecording recording)
        : IRequestHandler<AcceptAgentRunCommandRequest, Result<AgentRunAcceptedDto>>
    {
        public Task<Result<AgentRunAcceptedDto>> Handle(AcceptAgentRunCommandRequest request, CancellationToken cancellationToken)
        {
            recording.Request = request;
            var now = DateTime.UtcNow;
            return Task.FromResult(Result<AgentRunAcceptedDto>.Success(
                new AgentRunAcceptedDto(Guid.NewGuid(), Guid.NewGuid(), 1, now, now.AddMinutes(5), Replay: false)));
        }
    }

    private sealed class RecordingLegacyMutation<TRequest, TResponse>(AdmissionRecording recording)
        : IRequestHandler<TRequest, Result<TResponse>> where TRequest : IRequest<Result<TResponse>>
    {
        public Task<Result<TResponse>> Handle(TRequest request, CancellationToken cancellationToken)
        {
            recording.LegacyMutations++;
            return Task.FromResult(Result<TResponse>.Failure(Error.Conflict("Legacy action reached the command handler.")));
        }
    }
}
