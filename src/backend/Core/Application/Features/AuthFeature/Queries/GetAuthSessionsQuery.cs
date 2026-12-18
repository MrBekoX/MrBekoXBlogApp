using BlogApp.Core.Application.Common.Interfaces.Persistence;
using BlogApp.Core.Application.Common.Models;
using BlogApp.Core.Application.Features.AuthFeature.DTOs;
using BlogApp.Core.Application.Features.AuthFeature.Services;
using MediatR;

namespace BlogApp.Core.Application.Features.AuthFeature.Queries;

public sealed record GetAuthSessionsQuery(Guid UserId, string? CurrentRefreshToken)
    : IRequest<Result<IReadOnlyList<AuthSessionDto>>>;

public sealed class GetAuthSessionsQueryHandler(IUnitOfWork unitOfWork)
    : IRequestHandler<GetAuthSessionsQuery, Result<IReadOnlyList<AuthSessionDto>>>
{
    public async Task<Result<IReadOnlyList<AuthSessionDto>>> Handle(
        GetAuthSessionsQuery request,
        CancellationToken cancellationToken)
    {
        var tokens = await unitOfWork.RefreshTokensRead.GetActiveTokensByUserIdAsync(request.UserId, cancellationToken);
        var sessions = tokens
            .Select(token => new AuthSessionDto
            {
                Id = token.Id,
                Device = AuthSessionMetadata.BuildDeviceLabel(token.CreatedByUserAgent),
                Location = string.IsNullOrWhiteSpace(token.CreatedByLocation)
                    ? AuthSessionMetadata.BuildLocationLabel(token.CreatedByIp, countryCode: null)
                    : token.CreatedByLocation!,
                IpAddress = token.CreatedByIp,
                CreatedAt = token.CreatedAt,
                ExpiresAt = token.ExpiresAt,
                IsCurrent = !string.IsNullOrEmpty(request.CurrentRefreshToken)
                    && string.Equals(token.Token, request.CurrentRefreshToken, StringComparison.Ordinal),
            })
            .ToList();

        return Result<IReadOnlyList<AuthSessionDto>>.Success(sessions);
    }
}
