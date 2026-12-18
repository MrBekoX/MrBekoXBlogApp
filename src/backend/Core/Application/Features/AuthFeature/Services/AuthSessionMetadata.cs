using System.Text.RegularExpressions;

namespace BlogApp.Core.Application.Features.AuthFeature.Services;

/// <summary>
/// Derives human-readable device and location labels from login request metadata.
/// Location prefers an explicit country code (e.g. Cloudflare CF-IPCountry); otherwise IP.
/// </summary>
public static partial class AuthSessionMetadata
{
    private const int MaxUserAgentLength = 512;
    private const int MaxLocationLength = 120;

    public static string? NormalizeUserAgent(string? userAgent)
    {
        if (string.IsNullOrWhiteSpace(userAgent))
        {
            return null;
        }

        var trimmed = userAgent.Trim();
        if (trimmed.Length > MaxUserAgentLength)
        {
            trimmed = trimmed[..MaxUserAgentLength];
        }

        return trimmed.Any(char.IsControl) ? null : trimmed;
    }

    public static string? NormalizeCountryCode(string? countryCode)
    {
        if (string.IsNullOrWhiteSpace(countryCode))
        {
            return null;
        }

        var value = countryCode.Trim().ToUpperInvariant();
        if (value is "XX" or "T1" or "XD")
        {
            return null;
        }

        return CountryCodePattern().IsMatch(value) ? value : null;
    }

    public static string BuildLocationLabel(string? ipAddress, string? countryCode)
    {
        var country = NormalizeCountryCode(countryCode);
        var ip = string.IsNullOrWhiteSpace(ipAddress) ? null : ipAddress.Trim();

        // Keep labels culture-invariant (ISO country + IP) so admin UI stays stable.
        string label;
        if (country is not null && ip is not null)
        {
            label = $"{country} · {ip}";
        }
        else if (country is not null)
        {
            label = country;
        }
        else if (ip is not null)
        {
            label = ip;
        }
        else
        {
            label = "Bilinmeyen konum";
        }

        return label.Length <= MaxLocationLength ? label : label[..MaxLocationLength];
    }

    public static string BuildDeviceLabel(string? userAgent)
    {
        var ua = NormalizeUserAgent(userAgent);
        if (ua is null)
        {
            return "Bilinmeyen cihaz";
        }

        var browser = DetectBrowser(ua);
        var os = DetectOperatingSystem(ua);
        return $"{browser} · {os}";
    }

    private static string DetectBrowser(string userAgent)
    {
        if (userAgent.Contains("Edg/", StringComparison.Ordinal)) return "Edge";
        if (userAgent.Contains("OPR/", StringComparison.Ordinal) || userAgent.Contains("Opera", StringComparison.OrdinalIgnoreCase)) return "Opera";
        if (userAgent.Contains("Firefox/", StringComparison.Ordinal)) return "Firefox";
        if (userAgent.Contains("Chrome/", StringComparison.Ordinal) && !userAgent.Contains("Chromium", StringComparison.OrdinalIgnoreCase)) return "Chrome";
        if (userAgent.Contains("Safari/", StringComparison.Ordinal) && !userAgent.Contains("Chrome/", StringComparison.Ordinal)) return "Safari";
        if (userAgent.Contains("curl/", StringComparison.OrdinalIgnoreCase)) return "curl";
        return "Tarayıcı";
    }

    private static string DetectOperatingSystem(string userAgent)
    {
        if (userAgent.Contains("Android", StringComparison.OrdinalIgnoreCase)) return "Android";
        if (userAgent.Contains("iPhone", StringComparison.OrdinalIgnoreCase) || userAgent.Contains("iPad", StringComparison.OrdinalIgnoreCase)) return "iOS";
        if (userAgent.Contains("Windows", StringComparison.OrdinalIgnoreCase)) return "Windows";
        if (userAgent.Contains("Mac OS X", StringComparison.OrdinalIgnoreCase) || userAgent.Contains("Macintosh", StringComparison.OrdinalIgnoreCase)) return "macOS";
        if (userAgent.Contains("Linux", StringComparison.OrdinalIgnoreCase)) return "Linux";
        return "Bilinmeyen OS";
    }

    [GeneratedRegex("^[A-Z]{2}$", RegexOptions.CultureInvariant)]
    private static partial Regex CountryCodePattern();
}
