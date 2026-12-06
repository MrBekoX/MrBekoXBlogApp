using BlogApp.Core.Application.Common.BusinessRuleEngine;
using BlogApp.Core.Application.Common.Errors;
using BlogApp.Core.Application.Common.Interfaces.Messaging;
using BlogApp.Core.Application.Common.Interfaces.Persistence;
using BlogApp.Core.Application.Common.Interfaces.Services;
using BlogApp.Core.Application.Common.Models;
using BlogApp.Core.Application.Features.PostFeature.Constants;
using BlogApp.Core.Application.Features.PostFeature.Rules;
using BlogApp.Core.Domain.Enums;
using MediatR;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Logging;

namespace BlogApp.Core.Application.Features.PostFeature.Commands.PublishPostCommand;

public class PublishPostCommandHandler(
    IUnitOfWork unitOfWork,
    ICacheService cacheService,
    IPostBusinessRules postBusinessRules,
    ICurrentUserService currentUserService,
    IAgentContentEventService contentEvents,
    ILogger<PublishPostCommandHandler> logger) : IRequestHandler<PublishPostCommandRequest, Result<Unit>>
{
    public async Task<Result<Unit>> Handle(PublishPostCommandRequest request, CancellationToken cancellationToken)
    {
        var ruleResult = await BusinessRuleEngine.RunAsync(
            async () => await postBusinessRules.CheckPostExistsAsync(request.Id)
        );

        if (!ruleResult.IsSuccess)
        {
            return Result<Unit>.Failure(Error.NotFound(ruleResult.Error!));
        }

        // Use AsTracking() to get a tracked entity — prevents TOCTOU race condition
        var post = await unitOfWork.PostsRead.Query()
            .AsTracking()
            .FirstOrDefaultAsync(p => p.Id == request.Id, cancellationToken);
        if (post is null)
        {
            return Result<Unit>.Failure(Error.NotFound(PostBusinessRuleMessages.PostNotFoundGeneric));
        }

        // B8: yayın görünürlüğü kazanımı content_revision artışı + updated olayı demektir.
        var contentBefore = contentEvents.Observe(post);

        post.Publish();
        post.UpdatedAt = DateTime.UtcNow;
        post.UpdatedBy = currentUserService.UserName;

        try
        {
            // Zaten yayındaysa görünürlük değişimi yoktur; RecordChangeAsync olay yazmaz.
            await contentEvents.RecordChangeAsync(post, contentBefore, cancellationToken);
            await unitOfWork.SaveChangesAsync(cancellationToken);
        }
        catch (DbUpdateConcurrencyException ex)
        {
            logger.LogWarning(ex, "Concurrent publish detected for post {PostId}", request.Id);
            return Result<Unit>.Failure(Error.Conflict(PostBusinessRuleMessages.PostModifiedConcurrently));
        }

        await cacheService.RemoveAsync(PostCacheKeys.ById(post.Id), cancellationToken);
        await cacheService.RemoveAsync(PostCacheKeys.BySlug(post.Slug), cancellationToken);
        await cacheService.RotateGroupVersionAsync(PostCacheKeys.ListGroup, cancellationToken);

        logger.LogInformation(
            "[Publish] Post {PostId} ({Slug}) published. operationId={OperationId}",
            post.Id, post.Slug, request.OperationId);

        return Result<Unit>.Success(Unit.Value);
    }
}

public class RemovePostFromPublicationCommandHandler(
    IUnitOfWork unitOfWork,
    ICacheService cacheService,
    IPostBusinessRules postBusinessRules,
    ICurrentUserService currentUserService,
    IAgentContentEventService contentEvents,
    ILogger<RemovePostFromPublicationCommandHandler> logger) :
    IRequestHandler<UnpublishPostCommandRequest, Result<Unit>>,
    IRequestHandler<ArchivePostCommandRequest, Result<Unit>>
{
    public Task<Result<Unit>> Handle(UnpublishPostCommandRequest request, CancellationToken cancellationToken) =>
        ChangeStatusAsync(request.Id, request.OperationId, PostStatus.Draft, cancellationToken);

    public Task<Result<Unit>> Handle(ArchivePostCommandRequest request, CancellationToken cancellationToken) =>
        ChangeStatusAsync(request.Id, request.OperationId, PostStatus.Archived, cancellationToken);

    private async Task<Result<Unit>> ChangeStatusAsync(Guid id, string operationId, PostStatus status,
        CancellationToken cancellationToken)
    {
        var ruleResult = await BusinessRuleEngine.RunAsync(
            async () => await postBusinessRules.CheckPostExistsAsync(id)
        );

        if (!ruleResult.IsSuccess)
        {
            return Result<Unit>.Failure(Error.NotFound(ruleResult.Error!));
        }

        // Use AsTracking() to get a tracked entity — prevents TOCTOU race condition
        var post = await unitOfWork.PostsRead.Query()
            .AsTracking()
            .FirstOrDefaultAsync(p => p.Id == id, cancellationToken);
        if (post is null)
        {
            return Result<Unit>.Failure(Error.NotFound(PostBusinessRuleMessages.PostNotFoundGeneric));
        }

        // B8: görünürlük kaybı = kaldırma TOMBSTONE'u (content_hash taşınmaz), revision +1.
        var contentBefore = contentEvents.Observe(post);

        if (status == PostStatus.Archived)
            post.Archive();
        else
            post.Unpublish();
        post.UpdatedAt = DateTime.UtcNow;
        post.UpdatedBy = currentUserService.UserName;

        try
        {
            // Zaten yayında değilse görünürlük değişimi yoktur; RecordChangeAsync olay yazmaz.
            await contentEvents.RecordChangeAsync(post, contentBefore, cancellationToken);
            await unitOfWork.SaveChangesAsync(cancellationToken);
        }
        catch (DbUpdateConcurrencyException ex)
        {
            logger.LogWarning(ex, "Concurrent visibility change detected for post {PostId}", id);
            return Result<Unit>.Failure(Error.Conflict(PostBusinessRuleMessages.PostModifiedConcurrently));
        }

        await cacheService.RemoveAsync(PostCacheKeys.ById(post.Id), cancellationToken);
        await cacheService.RemoveAsync(PostCacheKeys.BySlug(post.Slug), cancellationToken);
        await cacheService.RotateGroupVersionAsync(PostCacheKeys.ListGroup, cancellationToken);

        logger.LogInformation("Post {PostId} ({Slug}) changed to {Status}. operationId={OperationId}",
            post.Id, post.Slug, status, operationId);

        return Result<Unit>.Success(Unit.Value);
    }
}
