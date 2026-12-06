using BlogApp.Core.Application.Common.Validators;
using BlogApp.Core.Application.Features.PostFeature.DTOs;
using FluentValidation;

namespace BlogApp.Core.Application.Features.PostFeature.Validators;

public sealed class SavePostEditorDraftDtoValidator : AbstractValidator<SavePostEditorDraftDto>
{
    public SavePostEditorDraftDtoValidator()
    {
        RuleFor(value => value.Snapshot).NotNull();
        When(value => value.Snapshot is not null, () =>
        {
            RuleFor(value => value.Snapshot.Title).NotNull().MaximumLength(200);
            RuleFor(value => value.Snapshot.Content).NotNull().MaximumLength(500000);
            RuleFor(value => value.Snapshot.Excerpt).NotNull().MaximumLength(500);
            RuleFor(value => value.Snapshot.FeaturedImageUrl).Cascade(CascadeMode.Stop)
                .NotNull().MaximumLength(2048)
                .Must(value => !value.StartsWith("//") && !value.Contains('\\')
                    && UrlValidationHelper.BeAValidAndSafeUrl(value));
            RuleFor(value => value.Snapshot.CategoryIds).Cascade(CascadeMode.Stop)
                .NotNull().Must(values => values.Count <= 1);
            RuleForEach(value => value.Snapshot.CategoryIds).NotEqual(Guid.Empty);
            RuleFor(value => value.Snapshot.TagNames).Cascade(CascadeMode.Stop)
                .NotNull().Must(values => values.Count <= 100);
            RuleForEach(value => value.Snapshot.TagNames)
                .NotEmpty().MaximumLength(50).Matches("^[^<>\\\"'&]+$");
        });
    }
}
