using System.Text.Json;
using BlogApp.Core.Application.Common.Errors;
using BlogApp.Core.Application.Common.Interfaces.Data;
using BlogApp.Core.Application.Common.Interfaces.Services;
using BlogApp.Core.Application.Common.Models;
using BlogApp.Core.Application.Common.Security;
using BlogApp.Core.Application.Features.PostFeature.Constants;
using BlogApp.Core.Application.Features.PostFeature.DTOs;
using BlogApp.Core.Domain.Entities;
using FluentValidation;
using Microsoft.EntityFrameworkCore;

namespace BlogApp.Core.Application.Features.PostFeature.Services;

public sealed class PostEditorDraftService(
    IApplicationDbContext database,
    IPostAuthorizationService authorization,
    IValidator<SavePostEditorDraftDto> validator)
{
    internal static Error StaleDraft() =>
        new(ErrorCategory.Conflict, "Taslak başka bir oturumda değişti.", Code: "editor_draft_conflict");

    public async Task<Result<PostEditorDraftDto?>> GetAsync(
        Guid postId, PostAuthorizationSubject subject, CancellationToken cancellationToken)
    {
        var error = await AuthorizeAsync(postId, subject, cancellationToken);
        if (error is not null)
            return Result<PostEditorDraftDto?>.Failure(error);

        var draft = await database.PostEditorDrafts.AsNoTracking()
            .SingleOrDefaultAsync(draft => draft.PostId == postId && draft.UserId == subject.UserId, cancellationToken);
        return Result<PostEditorDraftDto?>.Success(draft is null ? null : ToDto(draft));
    }

    public async Task<Result<PostEditorDraftDto>> SaveAsync(
        Guid postId, PostAuthorizationSubject subject, SavePostEditorDraftDto request, CancellationToken cancellationToken)
    {
        var error = await AuthorizeAsync(postId, subject, cancellationToken);
        if (error is not null)
            return Result<PostEditorDraftDto>.Failure(error);

        var validation = await validator.ValidateAsync(request, cancellationToken);
        if (!validation.IsValid)
            return Result<PostEditorDraftDto>.Failure(Error.Validation(
                new Dictionary<string, string[]>(validation.ToDictionary())));

        var userId = subject.UserId!.Value;
        var draft = await database.PostEditorDrafts.AsTracking()
            .SingleOrDefaultAsync(draft => draft.PostId == postId && draft.UserId == userId, cancellationToken);
        var snapshot = JsonSerializer.Serialize(request.Snapshot);
        if (draft is not null)
        {
            var stored = ToDto(draft);
            // A network retry may have lost the previous response after it committed.
            if (JsonSerializer.Serialize(stored.Snapshot) == snapshot)
                return Result<PostEditorDraftDto>.Success(stored);
        }
        if (draft?.Version != request.ExpectedVersion)
            return Result<PostEditorDraftDto>.Failure(StaleDraft());

        var inserting = draft is null;
        draft ??= new PostEditorDraft { PostId = postId, UserId = userId };
        draft.Snapshot = snapshot;
        draft.Version = Guid.NewGuid();
        draft.UpdatedAt = DateTime.UtcNow;

        if (inserting)
            database.PostEditorDrafts.Add(draft);

        try
        {
            await database.SaveChangesAsync(cancellationToken);
        }
        catch (DbUpdateConcurrencyException)
        {
            return Result<PostEditorDraftDto>.Failure(StaleDraft());
        }
        catch (DbUpdateException) when (inserting)
        {
            // Two first saves can both observe no draft. The database key chooses the winner.
            if (await database.PostEditorDrafts.AsNoTracking()
                .AnyAsync(draft => draft.PostId == postId && draft.UserId == userId, cancellationToken))
                return Result<PostEditorDraftDto>.Failure(StaleDraft());
            throw;
        }

        return Result<PostEditorDraftDto>.Success(new(request.Snapshot, draft.Version, draft.UpdatedAt));
    }

    private async Task<Error?> AuthorizeAsync(
        Guid postId, PostAuthorizationSubject subject, CancellationToken cancellationToken)
    {
        if (!subject.IsAuthenticated || !subject.UserId.HasValue)
            return Error.Unauthorized();

        var decision = await authorization.AuthorizeAsync(postId, subject, PostAuthorizationAction.Edit, cancellationToken);
        return decision.IsAuthorized ? null : Error.NotFound(PostBusinessRuleMessages.PostNotFoundGeneric);
    }

    private static PostEditorDraftDto ToDto(PostEditorDraft draft) =>
        new(JsonSerializer.Deserialize<PostEditorSnapshotDto>(draft.Snapshot)!, draft.Version, draft.UpdatedAt);
}
