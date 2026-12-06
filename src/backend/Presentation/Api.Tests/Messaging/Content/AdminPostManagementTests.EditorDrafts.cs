using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using BlogApp.Core.Application.Features.PostFeature.DTOs;
using BlogApp.Core.Domain.Enums;
using Microsoft.AspNetCore.TestHost;
using Xunit;

namespace BlogApp.Presentation.Api.Tests.Messaging.Content;

public sealed partial class AdminPostManagementTests
{
    [Fact]
    public async Task EditorDraftRoute_RequiresOwnerAndAntiforgeryAndDisablesCaching()
    {
        var owner = await Database.SeedUserAsync();
        var other = await Database.SeedUserAsync("other-author");
        var published = await Database.SeedPostAsync(owner.Id, "Live title", PostStatus.Published);
        await using var host = await StartHostAsync();
        using var anonymous = host.GetTestClient();
        using var author = AuthenticatedClient(host, owner.Id, "Author");
        using var otherAuthor = AuthenticatedClient(host, other.Id, "Author");
        var path = $"{PostsPath}/{published.Id}/editor-draft";
        var payload = new SavePostEditorDraftDto(new("Private title", "Private markdown", "", "", [], []), null);

        using var denied = await anonymous.GetAsync(path);
        Assert.Equal(HttpStatusCode.Unauthorized, denied.StatusCode);
        using var csrfRejected = await author.PutAsJsonAsync(path, payload);
        Assert.Equal(HttpStatusCode.BadRequest, csrfRejected.StatusCode);
        await AddAntiforgeryTokenAsync(author);
        await AddAntiforgeryTokenAsync(otherAuthor);
        using var forbidden = await otherAuthor.PutAsJsonAsync(path, payload);
        Assert.Equal(HttpStatusCode.NotFound, forbidden.StatusCode);
        using var invalid = await author.PutAsJsonAsync(path, payload with { Snapshot = payload.Snapshot with { Title = new string('x', 201) } });
        Assert.Equal(HttpStatusCode.BadRequest, invalid.StatusCode);

        using var saved = await author.PutAsJsonAsync(path, payload);
        Assert.Equal(HttpStatusCode.OK, saved.StatusCode);
        Assert.True(saved.Headers.CacheControl?.NoStore);
        using var read = await author.GetAsync(path);
        Assert.Equal(HttpStatusCode.OK, read.StatusCode);
        Assert.True(read.Headers.CacheControl?.NoStore);
        Assert.True(read.Headers.CacheControl?.Private);
        var restored = (await read.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("data");
        Assert.Equal("Private title", restored.GetProperty("snapshot").GetProperty("title").GetString());
        using var otherRead = await otherAuthor.GetAsync(path);
        Assert.Equal(HttpStatusCode.NotFound, otherRead.StatusCode);
        using var publicArticle = await anonymous.GetAsync($"{PostsPath}/{published.Id}");
        Assert.Equal(HttpStatusCode.OK, publicArticle.StatusCode);
        Assert.DoesNotContain("Private markdown", await publicArticle.Content.ReadAsStringAsync());
    }
}
