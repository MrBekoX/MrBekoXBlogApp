using System.Globalization;
using System.Text.Json;
using BlogApp.Core.Application.Common.AuthorProfile;
using BlogApp.Core.Application.Common.Interfaces.Data;
using BlogApp.Core.Application.Common.Options;
using BlogApp.Core.Domain.Enums;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Options;

namespace BlogApp.Core.Application.Features.AgentFeature.Services;

/// <summary>Agent sonucunun sunum denetimi kararı (plan B8 + K6 profil politikası).</summary>
public sealed record AgentResultPresentation
{
    public const string ArticleUnavailableMessage =
        "İçerik kullanılamıyor: sonucun dayandığı makale güncel yayın erişimini kaybetti.";

    /// <summary>Sonuç kullanıcıya sunulabilir: makale kaynaklı tüm kaynakların güncel
    /// yayın erişimi backend'in kendi veritabanında doğrulandı ve (profil sonucuysa) profil
    /// snapshot'ı aktif/public sürümle eşleşti.</summary>
    public required bool IsPresentable { get; init; }

    /// <summary>Güncel yayın erişimi olmayan makale kimlikleri (unpublished/arşiv/silinmiş).</summary>
    public required IReadOnlyList<Guid> UnavailableArticleIds { get; init; }

    /// <summary>Doğrulanan makale kimlikleri (sunulabilir olanlar).</summary>
    public required IReadOnlyList<Guid> AvailableArticleIds { get; init; }

    /// <summary>Profil politikası maskesi (K6); makale maskesinde <see cref="AgentPresentationMask.None"/>.</summary>
    public AgentPresentationMask ProfileMask { get; init; } = AgentPresentationMask.None;

    /// <summary>Sonuç profil politikasına tabi (who_am_i / etkin niyet profile / legacy profile).</summary>
    public bool IsProfileResult { get; init; }

    /// <summary>Kullanıcıya dönen maskeleme gerekçesi: profil maskesinde makine-okur kod
    /// (<c>profile_updated</c> | <c>profile_unavailable</c> | <c>legacy_profile_unavailable</c>),
    /// makale maskesinde mevcut açıklama cümlesi (geriye uyum).</summary>
    public string? UnavailableReason =>
        IsPresentable
            ? null
            : AgentProfilePresentationPolicy.CodeOf(ProfileMask) ?? ArticleUnavailableMessage;

    /// <summary>Maskelemenin insan-okur açıklaması + yeni sorgu önerisi.</summary>
    public string? UnavailableMessage =>
        IsPresentable
            ? null
            : AgentProfilePresentationPolicy.MessageOf(ProfileMask) ?? ArticleUnavailableMessage;
}

/// <summary>
/// B8 sunum katmanı denetimi (plan B8): "backend, makale kaynaklı sonucu kullanıcıya
/// sunmadan önce kaynakların güncel yayın erişimini kendi veritabanından kontrol etsin.
/// Yayından kaldırılmış içeriğe dayanan sonucu ve eski cache'i sunmasın; uygun içerik
/// kullanılamıyor durumu üretsin." K6 ile profil sonuçları için aktif profil snapshot
/// denetimi eklenir (<see cref="AgentProfilePresentationPolicy"/>).
///
/// Denetim doğrudan backend DB'sine (IApplicationDbContext) ve canonical profil kaynağına gider —
/// sonuç cache'i KULLANMAZ. Denetim yalnız okur; sonuç kaydını değiştirmez (maskelenme sunum
/// yüzeylerinin kararıdır: GET status, SignalR terminal bildirimi, replay, konuşma geçmişi).
/// </summary>
public interface IAgentResultPresentationGuard
{
    Task<AgentResultPresentation> CheckAsync(Guid runId, CancellationToken cancellationToken = default);

    /// <summary>Run kaydı zaten elde varsa tekrar okumadan denetler.</summary>
    Task<AgentResultPresentation> CheckAsync(AgentRunResultContext result, CancellationToken cancellationToken = default);
}

/// <summary>Terminal sonucun denetim için gereken minimum bilgisi (B5 projection kolonları +
/// kabulde yazılan kalıcı bağlam: wire sürümü, konu, pinlenmiş profil snapshot'ı).</summary>
public sealed record AgentRunResultContext(
    Guid RunId,
    Guid? ArticleId,
    string? ResultJson,
    string? ContextSnapshotJson = null,
    string? ArticleContentHash = null);

/// <summary>Profil kaynağı ve wire anahtarı opsiyoneldir: verilmezse profil "kullanılamaz" ve
/// v2 anahtarı kapalı sayılır (fail-closed; v1 makale davranışı birebir korunur).</summary>
public sealed class AgentResultPresentationGuard(
    IApplicationDbContext dbContext,
    IAuthorProfileSource? profileSource = null,
    IOptions<AgentWireV2Settings>? wireOptions = null) : IAgentResultPresentationGuard
{
    public async Task<AgentResultPresentation> CheckAsync(Guid runId, CancellationToken cancellationToken = default)
    {
        var run = await dbContext.AgentRuns
            .AsNoTracking()
            .Where(r => r.Id == runId)
            .Select(r => new AgentRunResultContext(r.Id, r.ArticleId, r.ResultJson, r.ContextSnapshotJson, r.ArticleContentHash))
            .FirstOrDefaultAsync(cancellationToken);

        if (run is null)
        {
            return new AgentResultPresentation
            {
                IsPresentable = false,
                UnavailableArticleIds = [],
                AvailableArticleIds = [],
            };
        }

        return await CheckAsync(run, cancellationToken);
    }

    public async Task<AgentResultPresentation> CheckAsync(AgentRunResultContext result, CancellationToken cancellationToken = default)
    {
        var facts = AgentResultFacts.Parse(result.ResultJson);
        var decision = AgentProfilePresentationPolicy.Evaluate(
            AgentRunWireContext.Parse(result.ContextSnapshotJson),
            facts,
            profileSource?.GetCurrent().ActiveSnapshot,
            wireOptions?.Value.Enabled ?? false);

        if (decision.Mask != AgentPresentationMask.None)
        {
            return new AgentResultPresentation
            {
                IsPresentable = false,
                UnavailableArticleIds = [],
                AvailableArticleIds = [],
                ProfileMask = decision.Mask,
                IsProfileResult = true,
            };
        }

        var referenced = CollectArticleReferences(result, facts, includeContextArticle: !decision.ExcludeContextArticle);

        if (referenced.Count == 0)
        {
            return new AgentResultPresentation
            {
                IsPresentable = true,
                UnavailableArticleIds = [],
                AvailableArticleIds = [],
                IsProfileResult = decision.ProfileGoverned,
            };
        }

        var referencedIds = referenced.Select(reference => reference.Id).Distinct().ToList();
        // Current runs use the publication revision. Read article bodies only for
        // historical runs that retained a content hash but no revision.
        var hashCheckIds = referenced
            .Where(reference => reference.Revision is null && reference.ContentHash is not null)
            .Select(reference => reference.Id).Distinct().ToList();
        var states = await dbContext.Posts
            .IgnoreQueryFilters()
            .AsNoTracking()
            .Where(p => referencedIds.Contains(p.Id))
            .Select(p => new
            {
                p.Id,
                p.IsDeleted,
                p.Status,
                p.ContentRevision,
                Content = !p.IsDeleted && p.Status == PostStatus.Published && hashCheckIds.Contains(p.Id)
                    ? p.Content
                    : null,
            })
            .ToDictionaryAsync(p => p.Id, cancellationToken);

        var available = new List<Guid>();
        var unavailable = new List<Guid>();
        foreach (var article in referenced.GroupBy(reference => reference.Id))
        {
            if (states.TryGetValue(article.Key, out var state)
                && !state.IsDeleted
                && state.Status == PostStatus.Published
                && article.All(reference => reference.Matches(state.ContentRevision, state.Content)))
            {
                available.Add(article.Key);
            }
            else
            {
                unavailable.Add(article.Key);
            }
        }

        return new AgentResultPresentation
        {
            IsPresentable = unavailable.Count == 0,
            UnavailableArticleIds = unavailable,
            AvailableArticleIds = available,
            IsProfileResult = decision.ProfileGoverned,
        };
    }

    private sealed record ArticleReference(Guid Id, long? Revision, string? ContentHash = null)
    {
        public bool Matches(long currentRevision, string? currentContent) =>
            Revision is { } revision
                ? revision == currentRevision
                : ContentHash is not null && currentContent is not null
                    && string.Equals(ContentHash, AgentArticleContentHash.Compute(currentContent), StringComparison.Ordinal);
    }

    private static List<ArticleReference> CollectArticleReferences(
        AgentRunResultContext result, AgentResultFacts facts, bool includeContextArticle)
    {
        var references = new List<ArticleReference>();
        if (includeContextArticle && result.ArticleId is { } contextArticle)
        {
            references.Add(ReadContextArticleReference(result, contextArticle));
        }
        foreach (var citation in facts.Citations)
        {
            if (citation.Kind == "article" && Guid.TryParse(citation.ArticleId, out var articleId))
            {
                references.Add(new ArticleReference(articleId, citation.ArticleRevision));
            }
        }
        return references;
    }

    private static ArticleReference ReadContextArticleReference(AgentRunResultContext result, Guid articleId)
    {
        var contentHash = result.ArticleContentHash;
        try
        {
            if (!string.IsNullOrWhiteSpace(result.ContextSnapshotJson))
            {
                using var document = JsonDocument.Parse(result.ContextSnapshotJson);
                var root = document.RootElement;
                if (root.ValueKind == JsonValueKind.Object)
                {
                    if (root.TryGetProperty("article_revision", out var pinnedRevision)
                        && pinnedRevision.ValueKind == JsonValueKind.String
                        && long.TryParse(pinnedRevision.GetString(), NumberStyles.None, CultureInfo.InvariantCulture,
                            out var revision))
                    {
                        return new ArticleReference(articleId, revision);
                    }
                    if (contentHash is null && root.TryGetProperty("content_hash", out var pinnedHash)
                        && pinnedHash.ValueKind == JsonValueKind.String)
                    {
                        contentHash = pinnedHash.GetString();
                    }
                }
            }
        }
        catch (JsonException)
        {
            // A historical row can still prove its published body through the
            // separately persisted hash. Missing pins fail the match.
        }
        return new ArticleReference(articleId, Revision: null, ContentHash: contentHash);
    }
}
