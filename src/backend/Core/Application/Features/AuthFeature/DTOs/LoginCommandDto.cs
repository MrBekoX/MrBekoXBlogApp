namespace BlogApp.Core.Application.Features.AuthFeature.DTOs;

public record LoginCommandDto
{
    public string Email { get; init; } = default!;
    public string Password { get; init; } = default!;
    public string? IpAddress { get; init; }
    public string? UserAgent { get; init; }
    public string? CountryCode { get; init; }
}

