using System.Text.Json;

namespace BlogApp.Core.Application.Features.AgentFeature.Services;

/// <summary>
/// Onay ekranı agent özetini göstermez. Olay gövdesindeki proposed_content
/// satırları ham parametre olarak ayrılır; summary alanı taşınmaz.
/// </summary>
public static class AgentApprovalParameters
{
    public static IReadOnlyDictionary<string, string>? FromPayload(string? payloadJson)
    {
        if (string.IsNullOrWhiteSpace(payloadJson))
        {
            return null;
        }

        try
        {
            using var document = JsonDocument.Parse(payloadJson);
            if (!document.RootElement.TryGetProperty("proposed_content", out var content)
                || content.ValueKind != JsonValueKind.String)
            {
                return null;
            }

            var text = content.GetString();
            if (string.IsNullOrWhiteSpace(text))
            {
                return null;
            }

            var rows = new Dictionary<string, string>(StringComparer.Ordinal);
            foreach (var line in text.Split('\n'))
            {
                var separator = line.IndexOf(':');
                if (separator <= 0)
                {
                    continue;
                }

                var key = line[..separator].Trim();
                var value = line[(separator + 1)..].Trim();
                if (key.Length == 0 || value.Length == 0)
                {
                    continue;
                }

                if (key.Equals("summary", StringComparison.OrdinalIgnoreCase)
                    || key.Equals("özet", StringComparison.OrdinalIgnoreCase))
                {
                    continue;
                }

                rows[key] = value.Length > 500 ? value[..500] : value;
            }

            return rows.Count == 0 ? null : rows;
        }
        catch (JsonException)
        {
            return null;
        }
    }
}
