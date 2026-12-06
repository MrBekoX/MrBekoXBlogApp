using BlogApp.Core.Application.Common.Interfaces.Persistence.UserRepository;
using BlogApp.Core.Domain.Entities;
using BlogApp.Infrastructure.Persistence;
using Microsoft.EntityFrameworkCore;
using Npgsql;

namespace BlogApp.Infrastructure.Persistence.Repositories.EfCoreUserRepository;

public class EfCoreUserWriteRepository : EfCoreWriteRepository<User>, IUserWriteRepository
{
    public EfCoreUserWriteRepository(AppDbContext context) : base(context)
    {
    }

    public async Task<UserProfileUpdateStatus> UpdateProfileAsync(
        User current, UserProfileUpdate profile, CancellationToken cancellationToken = default)
    {
        var updatedAt = DateTime.UtcNow;
        try
        {
            // Preserve concurrent account security changes and other non-profile columns.
            var updated = await _dbSet.Where(user => user.Id == current.Id && user.IsActive
                    && user.UpdatedAt == current.UpdatedAt && user.Email == current.Email && user.PasswordHash == current.PasswordHash)
                .ExecuteUpdateAsync(setters => setters
                    .SetProperty(user => user.FirstName, profile.FirstName)
                    .SetProperty(user => user.LastName, profile.LastName)
                    .SetProperty(user => user.Email, profile.Email)
                    .SetProperty(user => user.Bio, profile.Bio)
                    .SetProperty(user => user.UpdatedBy, current.UserName)
                    .SetProperty(user => user.UpdatedAt, updatedAt), cancellationToken);
            return updated == 1 ? UserProfileUpdateStatus.Updated : UserProfileUpdateStatus.AccountChanged;
        }
        catch (PostgresException exception) when (exception is
            { SqlState: PostgresErrorCodes.UniqueViolation, ConstraintName: "IX_users_Email" })
        {
            return UserProfileUpdateStatus.EmailInUse;
        }
    }

    public async Task UpdateLastLoginAsync(Guid userId, CancellationToken cancellationToken = default)
    {
        var user = await _dbSet.FindAsync([userId], cancellationToken).ConfigureAwait(false);
        if (user != null)
        {
            user.LastLoginAt = DateTime.UtcNow;
        }
    }

    public async Task IncrementFailedLoginAttemptsAsync(Guid userId, CancellationToken cancellationToken = default)
    {
        // Atomic update - prevents race conditions
        await _dbSet
            .Where(u => u.Id == userId)
            .ExecuteUpdateAsync(setters => setters
                .SetProperty(u => u.FailedLoginAttempts, u => u.FailedLoginAttempts + 1),
                cancellationToken)
            .ConfigureAwait(false);
    }

    public async Task ResetFailedLoginAttemptsAsync(Guid userId, CancellationToken cancellationToken = default)
    {
        var user = await _dbSet.FindAsync([userId], cancellationToken).ConfigureAwait(false);
        if (user != null)
        {
            user.FailedLoginAttempts = 0;
            user.LockoutEndTime = null;
        }
    }

    public async Task SetLoginLockoutAsync(Guid userId, DateTime lockedUntil, CancellationToken cancellationToken = default)
    {
        var user = await _dbSet.FindAsync([userId], cancellationToken);
        if (user is null || user.IsDeleted)
            return;

        user.FailedLoginAttempts = 0;
        user.LockoutEndTime = lockedUntil;
    }

    public async Task<bool> UpdatePasswordAsync(Guid userId, string expectedHash, string passwordHash, bool resetLockout,
        CancellationToken cancellationToken = default)
    {
        var user = await _dbSet.FindAsync([userId], cancellationToken);
        if (user is null || user.IsDeleted || user.PasswordHash != expectedHash)
            return false;

        user.PasswordHash = passwordHash;
        if (resetLockout)
        {
            user.FailedLoginAttempts = 0;
            user.LockoutEndTime = null;
        }
        return true;
    }
}
