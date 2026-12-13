using BlogApp.Core.Application.Features.AgentFeature.Services;
using Xunit;

namespace BlogApp.Presentation.Api.Tests.Agent;

public class AgentApprovalParametersTests
{
    [Fact]
    public void FromPayload_ShowsRawParameters_NotTheAgentSummary()
    {
        const string payload = """
            {"summary":"Agent özeti","proposed_content":"Amaç: yazı\nKapsam: bir bölüm\nÖzet: gösterme"}
            """;

        var detail = AgentApprovalParameters.FromPayload(payload);

        Assert.NotNull(detail);
        Assert.Equal("yazı", detail["Amaç"]);
        Assert.Equal("bir bölüm", detail["Kapsam"]);
        Assert.DoesNotContain(detail.Values, value => value.Contains("Agent özeti", StringComparison.Ordinal));
        Assert.False(detail.ContainsKey("Özet"));
        Assert.False(detail.ContainsKey("summary"));
    }

    [Fact]
    public void FromPayload_WithoutContent_StaysEmpty()
    {
        Assert.Null(AgentApprovalParameters.FromPayload(null));
        Assert.Null(AgentApprovalParameters.FromPayload("""{"summary":"yalnız özet"}"""));
    }
}
