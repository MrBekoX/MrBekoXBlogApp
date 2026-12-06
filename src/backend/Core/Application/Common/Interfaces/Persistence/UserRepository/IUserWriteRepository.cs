using BlogApp.Core.Domain.Entities;

namespace BlogApp.Core.Application.Common.Interfaces.Persistence.UserRepository;

public interface IUserWriteRepository : IWriteRepository<User>
{
    Task<UserProfileUpdateStatus> UpdateProfileAsync(User current, UserProfileUpdate profile, CancellationToken cancellationToken = default);
    Task UpdateLastLoginAsync(Guid userId, CancellationToken cancellationToken = default);
    Task IncrementFailedLoginAttemptsAsync(Guid userId, CancellationToken cancellationToken = default);
    Task ResetFailedLoginAttemptsAsync(Guid userId, CancellationToken cancellationToken = default);
    Task SetLoginLockoutAsync(Guid userId, DateTime lockedUntil, CancellationToken cancellationToken = default);
    Task<bool> UpdatePasswordAsync(Guid userId, string expectedHash, string passwordHash, bool resetLockout,
        CancellationToken cancellationToken = default);
}

public sealed record UserProfileUpdate(string? FirstName, string? LastName, string Email, string? Bio);

public enum UserProfileUpdateStatus
{
    Updated,
    AccountChanged,
    EmailInUse
}
