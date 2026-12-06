using BlogApp.Core.Application.Common.Errors;
using BlogApp.Core.Application.Common.Interfaces.Persistence;
using BlogApp.Core.Application.Common.Models;
using BlogApp.Core.Application.Features.AuthFeature.DTOs;
using MediatR;

namespace BlogApp.Core.Application.Features.AuthFeature.Queries;

public sealed record GetAccountProfileQuery(Guid UserId) : IRequest<Result<AccountProfileDto>>;

public sealed class GetAccountProfileQueryHandler(IUnitOfWork unitOfWork)
    : IRequestHandler<GetAccountProfileQuery, Result<AccountProfileDto>>
{
    public async Task<Result<AccountProfileDto>> Handle(GetAccountProfileQuery request, CancellationToken cancellationToken)
    {
        var user = await unitOfWork.UsersRead.GetByIdAsync(request.UserId, cancellationToken);
        return user is { IsActive: true, IsDeleted: false }
            ? Result<AccountProfileDto>.Success(AccountProfileDto.FromUser(user))
            : Result<AccountProfileDto>.Failure(Error.NotFound("Hesap bulunamadı."));
    }
}
