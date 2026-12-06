namespace BlogApp.Core.Domain.Entities;

public sealed class PostEditorDraft
{
    public Guid PostId { get; init; }
    public Guid UserId { get; init; }
    public string Snapshot { get; set; } = null!;
    public Guid Version { get; set; }
    public DateTime UpdatedAt { get; set; }
}
