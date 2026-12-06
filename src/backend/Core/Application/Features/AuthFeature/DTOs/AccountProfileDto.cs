using BlogApp.Core.Domain.Entities;

namespace BlogApp.Core.Application.Features.AuthFeature.DTOs;

public sealed record AccountProfileDto(string? FirstName, string? LastName, string Email, string? Bio)
{
    public static AccountProfileDto FromUser(User user) => new(user.FirstName, user.LastName, user.Email, user.Bio);
}

public sealed record UpdateAccountProfileDto
{
    public string? FirstName { get; init; }
    public string? LastName { get; init; }
    public string Email { get; init; } = string.Empty;
    public string? Bio { get; init; }
    public string? CurrentPassword { get; init; }
}
