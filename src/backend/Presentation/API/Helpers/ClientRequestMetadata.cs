namespace BlogApp.Presentation.Api.Helpers;

/// <summary>Extracts non-PII session context from the inbound HTTP request.</summary>
public static class ClientRequestMetadata
{
    public static string? GetUserAgent(HttpContext context)
    {
        var header = context.Request.Headers.UserAgent.ToString();
        return string.IsNullOrWhiteSpace(header) ? null : header;
    }

    /// <summary>
    /// Country code when a trusted edge already resolved it (Cloudflare CF-IPCountry).
    /// Never invents geolocation from the raw IP inside the API process.
    /// </summary>
    public static string? GetCountryCode(HttpContext context)
    {
        if (context.Request.Headers.TryGetValue("CF-IPCountry", out var cloudflare)
            && !string.IsNullOrWhiteSpace(cloudflare))
        {
            return cloudflare.ToString();
        }

        if (context.Request.Headers.TryGetValue("X-App-Client-Country", out var appCountry)
            && !string.IsNullOrWhiteSpace(appCountry))
        {
            return appCountry.ToString();
        }

        return null;
    }
}
