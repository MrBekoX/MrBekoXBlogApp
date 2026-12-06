using BlogApp.Core.Application.Common.Errors;
using BlogApp.Core.Application.Common.Interfaces.Persistence;
using BlogApp.Core.Application.Common.Interfaces.Persistence.UserRepository;
using BlogApp.Core.Application.Common.Models;
using BlogApp.Core.Application.Features.AuthFeature.DTOs;
using FluentValidation;
using MediatR;

namespace BlogApp.Core.Application.Features.AuthFeature.Commands;

public sealed record UpdateAccountProfileCommand(Guid UserId, UpdateAccountProfileDto Profile)
    : IRequest<Result<AccountProfileDto>>;

public sealed class UpdateAccountProfileCommandValidator : AbstractValidator<UpdateAccountProfileCommand>
{
    public UpdateAccountProfileCommandValidator()
    {
        RuleFor(request => request.Profile.Email).NotEmpty().MaximumLength(256)
            .Must(email => email is not null && System.Net.Mail.MailAddress.TryCreate(email.Trim(), out var address)
                && string.Equals(address.Address, email.Trim(), StringComparison.Ordinal))
            .WithMessage("Geçerli bir e-posta adresi girin.");
        RuleFor(request => request.Profile.FirstName).MaximumLength(50).Must(ValidProfileText);
        RuleFor(request => request.Profile.LastName).MaximumLength(50).Must(ValidProfileText);
        RuleFor(request => request.Profile.Bio).MaximumLength(500).Must(ValidProfileText);
        RuleFor(request => request.Profile.CurrentPassword).MaximumLength(100);
    }

    private static bool ValidProfileText(string? value) => value is null || !value.Contains('\0');
}

public sealed class UpdateAccountProfileCommandHandler(IUnitOfWork unitOfWork)
    : IRequestHandler<UpdateAccountProfileCommand, Result<AccountProfileDto>>
{
    public async Task<Result<AccountProfileDto>> Handle(UpdateAccountProfileCommand request, CancellationToken cancellationToken)
    {
        var user = await unitOfWork.UsersRead.GetByIdAsync(request.UserId, cancellationToken);
        if (user is not { IsActive: true, IsDeleted: false })
            return Result<AccountProfileDto>.Failure(Error.NotFound("Hesap bulunamadı."));

        var input = request.Profile;
        var email = input.Email.Trim().ToLowerInvariant();
        if (!string.Equals(email, user.Email, StringComparison.OrdinalIgnoreCase))
        {
            if (user.LockoutEndTime > DateTime.UtcNow)
                return Result<AccountProfileDto>.Failure(Error.Validation("Hesap geçici olarak kilitli."));

            if (string.IsNullOrEmpty(input.CurrentPassword) || !VerifyPassword(input.CurrentPassword, user.PasswordHash))
                return Result<AccountProfileDto>.Failure(Error.Validation("E-posta adresini değiştirmek için mevcut şifrenizi doğrulayın."));

            if (!await unitOfWork.UsersRead.IsEmailUniqueAsync(email, user.Id, cancellationToken))
                return Result<AccountProfileDto>.Failure(Error.Conflict("Bu e-posta adresi kullanılıyor."));
        }
        else
        {
            email = user.Email;
        }

        var profile = new UserProfileUpdate(NullIfBlank(input.FirstName), NullIfBlank(input.LastName), email, NullIfBlank(input.Bio));
        var updated = await unitOfWork.UsersWrite.UpdateProfileAsync(user, profile, cancellationToken);
        return updated switch
        {
            UserProfileUpdateStatus.Updated => Result<AccountProfileDto>.Success(
                new AccountProfileDto(profile.FirstName, profile.LastName, profile.Email, profile.Bio)),
            UserProfileUpdateStatus.EmailInUse => Result<AccountProfileDto>.Failure(Error.Conflict("Bu e-posta adresi kullanılıyor.")),
            _ => Result<AccountProfileDto>.Failure(Error.Conflict("Hesap bilgileri değişti. Sayfayı yenileyip tekrar deneyin."))
        };
    }

    private static string? NullIfBlank(string? value) => string.IsNullOrWhiteSpace(value) ? null : value.Trim();

    private static bool VerifyPassword(string password, string passwordHash)
    {
        try
        {
            return BCrypt.Net.BCrypt.Verify(password, passwordHash);
        }
        catch (BCrypt.Net.SaltParseException)
        {
            return false;
        }
    }
}
