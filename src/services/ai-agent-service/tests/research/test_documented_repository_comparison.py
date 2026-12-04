"""Deterministic comparison is available only from independently anchored facts."""

import pytest

from agent_core.research.repository_comparison import build_documented_repository_comparison


QUESTION = (
    "Bu yazıdaki .NET Onion Architecture yaklaşımında Domain, Application ve Infrastructure arasındaki bağımlılık "
    "yönünü açıkla. EF Core kullanan bir repository’nin arayüzü ve uygulaması hangi katmanlarda yer alır ve çalışma "
    "zamanında nasıl bağlanır? Microsoft’un mimari rehberiyle karşılaştır."
)
DOCS_URL = "https://learn.microsoft.com/en-us/dotnet/architecture/modern-web-apps-azure/common-web-application-architectures"
# Short authored stand-ins for the published example, with deliberately different C# identifiers.
ARTICLE = """# Onion Architecture

Dış katmanlar içe bağımlıdır; Domain ve Application altyapı ayrıntılarına bağımlı değildir.

```bash
dotnet add Core/Demo.Application reference Core/Demo.Domain
dotnet add Infrastructure/Demo.Infrastructure reference Core/Demo.Application
dotnet add Infrastructure/Demo.Persistence reference Core/Demo.Application
```

Repository interface'leri Application katmanında tanımlanır. Implementasyonlar (`CatalogRepository`) Persistence katmanında yaşar.

```csharp
// Application/Common/Repositories/ICatalogRepository.cs
public interface ICatalogRepository
{
}
```

```csharp
// Persistence/Repositories/CatalogRepository.cs
public sealed class CatalogRepository(CatalogDbContext context) : ICatalogRepository
{
}
```

```csharp
// Persistence/DependencyInjection.cs
public static IServiceCollection AddCatalogStorage(this IServiceCollection services)
{
    services.AddDbContext<CatalogDbContext>();
    services.AddScoped<ICatalogRepository, CatalogRepository>();
    return services;
}
```

```csharp
// Presentation/Demo.Api/Program.cs
var builder = WebApplication.CreateBuilder(args);
builder.Services
    .AddCatalogStorage();
```
"""
DOCS = """Clean architecture
Dependencies flow toward the innermost circle.
Interfaces are defined in the Application Core. Infrastructure provides the implementations of those interfaces.
Infrastructure types include EF Core DbContext classes and repository implementations.
At runtime, dependency injection wires the implementation types to the Application Core interfaces in Program.cs.
"""


def test_comparison_uses_dynamic_article_roles_and_exact_quotes_from_each_source():
    result = build_documented_repository_comparison(QUESTION, "tr", ARTICLE, {DOCS_URL: DOCS})

    assert result is not None
    assert all(word in result.answer for word in ("Application", "Persistence", "Application Core", "Infrastructure",
        "ICatalogRepository", "CatalogRepository", "AddScoped", "AddCatalogStorage", "Program.cs"))
    assert "Application, Domain’e" in result.answer and "Infrastructure, Application’a" in result.answer
    assert "dotnet add Core/Demo.Application reference Core/Demo.Domain" in result.article_quotes
    assert "dotnet add Infrastructure/Demo.Infrastructure reference Core/Demo.Application" in result.article_quotes
    assert all(quote and quote in ARTICLE for quote in result.article_quotes)
    assert all(url == DOCS_URL and quote in DOCS for url, quote in result.web_quotes)
    assert 1 <= len(result.article_quotes) <= 12 and 1 <= len(result.web_quotes) <= 6


@pytest.mark.parametrize("article", [
    ARTICLE.replace(".AddCatalogStorage();", ".AddApplication();"),
    ARTICLE.replace("services.AddScoped<ICatalogRepository, CatalogRepository>();", "services.AddScoped<ICatalogRepository, OtherRepository>();"),
    ARTICLE.replace("Infrastructure/Demo.Persistence reference Core/Demo.Application",
                    "Core/Demo.Application reference Infrastructure/Demo.Persistence"),
    ARTICLE + "\nRepository interface'leri Domain katmanında tanımlanır.\n",
    ARTICLE.replace("CatalogDbContext context", "string label").replace("services.AddDbContext<CatalogDbContext>();", ""),
    ARTICLE + "\n```csharp\n// Domain/ICatalogRepository.cs\npublic interface ICatalogRepository { }\n```\n",
    ARTICLE + "\n```csharp\n// Infrastructure/CatalogRepository.cs\npublic class CatalogRepository(CatalogDbContext context) : ICatalogRepository { }\n```\n",
    ARTICLE.replace("dotnet add Core/Demo.Application reference Core/Demo.Domain", ""),
    ARTICLE.replace("dotnet add Infrastructure/Demo.Infrastructure reference Core/Demo.Application", ""),
], ids=["not-wired-at-startup", "different-registered-implementation", "reverse-project-reference",
        "conflicting-prose-interface-placement", "no-ef-core-proof", "ambiguous-code-interface", "ambiguous-code-class",
        "missing-domain-edge", "missing-infrastructure-edge"])
def test_missing_or_conflicting_article_proof_does_not_produce_a_comparison(article):
    assert build_documented_repository_comparison(QUESTION, "tr", article, {DOCS_URL: DOCS}) is None


def test_table_with_opposite_arrows_is_explicitly_identified_when_the_code_and_prose_agree():
    table = "| **Bağımlılık yönü** | Application → Persistence | Application → Infrastructure |"
    actual = ARTICLE + "\n" + table + "\n"

    result = build_documented_repository_comparison(QUESTION, "tr", actual, {DOCS_URL: DOCS})

    assert result is not None
    assert "tabloda" in result.answer.casefold()
    assert "Application → Persistence" in result.answer
    assert table in result.article_quotes


def test_missing_external_runtime_proof_or_unknown_question_returns_none():
    no_di = DOCS.replace("At runtime, dependency injection wires the implementation types to the Application Core interfaces in Program.cs.", "")
    assert build_documented_repository_comparison(QUESTION, "tr", ARTICLE, {DOCS_URL: no_di}) is None
    assert build_documented_repository_comparison(QUESTION, "tr", ARTICLE, {"https://example.org/guide": DOCS}) is None
    assert build_documented_repository_comparison(QUESTION + " Benchmark sonuçlarını da ver.", "tr", ARTICLE,
        {DOCS_URL: DOCS}) is None
    assert build_documented_repository_comparison(QUESTION + " Also explain Domain validation rules.", "tr", ARTICLE,
        {DOCS_URL: DOCS}) is None
    assert build_documented_repository_comparison(QUESTION + " Ayrıca Microsoft'un lisans koşullarını açıkla.", "tr", ARTICLE,
        {DOCS_URL: DOCS}) is None
