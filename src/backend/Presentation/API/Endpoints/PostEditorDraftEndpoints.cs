using BlogApp.Core.Application.Features.PostFeature.DTOs;
using BlogApp.Core.Application.Features.PostFeature.Services;
using BlogApp.Presentation.Api.Extensions;
using BlogApp.Presentation.Api.Filters;
using BlogApp.Presentation.Api.Helpers;

namespace BlogApp.Presentation.Api.Endpoints;

internal static class PostEditorDraftEndpoints
{
    internal static void MapPostEditorDraftEndpoints(this RouteGroupBuilder posts)
    {
        var drafts = posts.MapGroup("/{id:guid}/editor-draft")
            .RequireAuthorization(policy => policy.RequireRole("Admin", "Editor", "Author"));

        drafts.MapGet("", async (Guid id, HttpContext context, PostEditorDraftService service, CancellationToken token) =>
        {
            context.Response.Headers.CacheControl = "private, no-store";
            return (await service.GetAsync(id, context.User.ToPostAuthorizationSubject(), token)).ToHttpResult();
        }).WithName("GetPostEditorDraft");

        drafts.MapPut("", async (Guid id, SavePostEditorDraftDto draft, HttpContext context, PostEditorDraftService service, CancellationToken token) =>
        {
            context.Response.Headers.CacheControl = "private, no-store";
            return (await service.SaveAsync(id, context.User.ToPostAuthorizationSubject(), draft, token)).ToHttpResult();
        }).WithName("SavePostEditorDraft").ValidateAntiforgery();
    }
}
