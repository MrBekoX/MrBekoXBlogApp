using BlogApp.Core.Domain.Entities;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;

namespace BlogApp.Infrastructure.Persistence.Configurations;

public sealed class PostEditorDraftConfiguration : IEntityTypeConfiguration<PostEditorDraft>
{
    public void Configure(EntityTypeBuilder<PostEditorDraft> builder)
    {
        builder.ToTable("post_editor_drafts");
        builder.HasKey(draft => new { draft.PostId, draft.UserId });
        builder.Property(draft => draft.Snapshot).HasColumnType("jsonb").IsRequired();
        builder.Property(draft => draft.Version).IsConcurrencyToken();
        builder.HasOne<BlogPost>().WithMany().HasForeignKey(draft => draft.PostId);
        builder.HasOne<User>().WithMany().HasForeignKey(draft => draft.UserId);
    }
}
