namespace BlogApp.Core.Application.Features.AuthFeature.DTOs;

public sealed record AuthSessionDto
{
    public required Guid Id { get; init; }
    public required string Device { get; init; }
    public required string Location { get; init; }
    public string? IpAddress { get; init; }
    public required DateTime CreatedAt { get; init; }
    public required DateTime ExpiresAt { get; init; }
    public required bool IsCurrent { get; init; }
}
