using BlogApp.Core.Application.Features.AuthFeature.Services;
using Xunit;

namespace BlogApp.Presentation.Api.Tests.Security;

public sealed class AuthSessionMetadataTests
{
    [Fact]
    public void BuildDeviceLabel_ParsesBrowserAndOperatingSystem()
    {
        var label = AuthSessionMetadata.BuildDeviceLabel(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36");

        Assert.Equal("Chrome · Windows", label);
    }

    [Fact]
    public void BuildLocationLabel_PrefersCountryWithIp()
    {
        Assert.Equal("TR · 203.0.113.10", AuthSessionMetadata.BuildLocationLabel("203.0.113.10", "tr"));
        Assert.Equal("203.0.113.10", AuthSessionMetadata.BuildLocationLabel("203.0.113.10", "XX"));
        Assert.Equal("Bilinmeyen konum", AuthSessionMetadata.BuildLocationLabel(null, null));
    }

    [Fact]
    public void NormalizeUserAgent_DropsControlCharactersAndCapsLength()
    {
        Assert.Null(AuthSessionMetadata.NormalizeUserAgent("bad\0agent"));
        Assert.Equal(512, AuthSessionMetadata.NormalizeUserAgent(new string('a', 600))!.Length);
    }
}
