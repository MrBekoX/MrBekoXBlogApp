namespace BlogApp.Core.Application.Features.PostFeature.DTOs;

public sealed record PostEditorSnapshotDto(
    string Title,
    string Content,
    string Excerpt,
    string FeaturedImageUrl,
    IReadOnlyList<Guid> CategoryIds,
    IReadOnlyList<string> TagNames);

public sealed record SavePostEditorDraftDto(PostEditorSnapshotDto Snapshot, Guid? ExpectedVersion);

public sealed record PostEditorDraftDto(PostEditorSnapshotDto Snapshot, Guid Version, DateTime UpdatedAt);
