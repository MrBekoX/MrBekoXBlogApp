using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using Asp.Versioning;
using BlogApp.Core.Application.Common.Behaviors;
using BlogApp.Core.Application.Common.Interfaces.Persistence;
using BlogApp.Core.Application.Common.Interfaces.Services;
using BlogApp.Core.Application.Features.AuthFeature.Commands.LoginCommand;
using BlogApp.Core.Application.Features.AuthFeature.DTOs;
using BlogApp.Core.Application.Features.AuthFeature.Queries.GetCurrentUserQuery;
using BlogApp.Core.Domain.Entities;
using BlogApp.Infrastructure.Persistence;
using BlogApp.Infrastructure.Persistence.Repositories;
using BlogApp.Infrastructure.Services;
using BlogApp.Presentation.Api.Endpoints;
using BlogApp.Presentation.Api.Extensions;
using BlogApp.Presentation.Api.Tests.Messaging.Content;
using FluentValidation;
using MediatR;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.TestHost;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging.Abstractions;
using Xunit;

namespace BlogApp.Presentation.Api.Tests.Security;

public sealed class AccountProfileEndpointsTests(ContentSyncDatabaseFixture database)
    : IClassFixture<ContentSyncDatabaseFixture>
{
    private const string Resource = "/api/v1/auth/me/profile";
    private const string CurrentPassword = "IntegrationProfilePassword1!";

    [Fact]
    public async Task SaveProfilePersistsOnlyTheSignedInAccountAndReturnsPrivateFields()
    {
        var owner = await SeedAccount();
        var other = await SeedAccount();
        await using var app = await StartApi();
        using var client = app.GetTestClient();
        await Authenticate(client, owner.Id);

        using var update = await client.PutAsJsonAsync(Resource, new
        {
            userId = other.Id,
            firstName = "  Ada Nur ",
            lastName = " Test ",
            email = owner.Email,
            bio = "  Private account biography.  ",
        });
        Assert.Equal(HttpStatusCode.OK, update.StatusCode);

        using var read = await client.GetAsync(Resource);
        Assert.Equal(HttpStatusCode.OK, read.StatusCode);
        Assert.True(read.Headers.CacheControl?.NoStore);
        var profile = (await read.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("data");
        Assert.Equal("Ada Nur", profile.GetProperty("firstName").GetString());
        Assert.Equal("Test", profile.GetProperty("lastName").GetString());
        Assert.Equal("Private account biography.", profile.GetProperty("bio").GetString());
        Assert.False(profile.TryGetProperty("passwordHash", out _));

        await using var context = database.CreateContext();
        var persisted = await context.Users.AsNoTracking().SingleAsync(user => user.Id == owner.Id);
        Assert.Equal("Private account biography.", persisted.Bio);
        Assert.Equal(owner.PasswordHash, persisted.PasswordHash);
        Assert.Equal(owner.Role, persisted.Role);
        Assert.Null((await context.Users.AsNoTracking().SingleAsync(user => user.Id == other.Id)).Bio);
    }

    [Fact]
    public async Task EmailChangeRequiresCurrentPasswordAndRejectsDuplicateAddress()
    {
        var owner = await SeedAccount();
        var other = await SeedAccount();
        await using var app = await StartApi();
        using var client = app.GetTestClient();
        await Authenticate(client, owner.Id);

        using var missing = await client.PutAsJsonAsync(Resource, new { email = "new@example.com" });
        using var wrong = await client.PutAsJsonAsync(Resource, new { email = "new@example.com", currentPassword = "incorrect" });
        using var duplicate = await client.PutAsJsonAsync(Resource, new { email = other.Email, currentPassword = CurrentPassword });
        Assert.Equal(HttpStatusCode.BadRequest, missing.StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, wrong.StatusCode);
        Assert.Equal(HttpStatusCode.Conflict, duplicate.StatusCode);

        using var success = await client.PutAsJsonAsync(Resource, new
        {
            email = " NEW@EXAMPLE.COM ",
            currentPassword = CurrentPassword,
        });
        Assert.Equal(HttpStatusCode.OK, success.StatusCode);
        await using var context = database.CreateContext();
        Assert.Equal("new@example.com", (await context.Users.AsNoTracking().SingleAsync(user => user.Id == owner.Id)).Email);

        await context.Users.Where(user => user.Id == owner.Id).ExecuteUpdateAsync(setters => setters
            .SetProperty(user => user.LockoutEndTime, DateTime.UtcNow.AddMinutes(1)));
        using var locked = await client.PutAsJsonAsync(Resource, new { email = "locked@example.com", currentPassword = CurrentPassword });
        Assert.Equal(HttpStatusCode.BadRequest, locked.StatusCode);
    }

    [Fact]
    public async Task UpdateRequiresAuthenticationAndAntiforgeryAndValidLengths()
    {
        var owner = await SeedAccount();
        await using var app = await StartApi();
        using var client = app.GetTestClient();
        using var anonymous = await client.PutAsJsonAsync(Resource, new { email = owner.Email });
        Assert.Equal(HttpStatusCode.Unauthorized, anonymous.StatusCode);

        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", AgentCredentialLifetimeTests.Generate(owner.Id));
        using var noCsrf = await client.PutAsJsonAsync(Resource, new { email = owner.Email });
        Assert.Equal(HttpStatusCode.BadRequest, noCsrf.StatusCode);

        await Authenticate(client, owner.Id);
        using var invalid = await client.PutAsJsonAsync(Resource, new { email = owner.Email, bio = new string('a', 501) });
        Assert.Equal(HttpStatusCode.BadRequest, invalid.StatusCode);

        using var invalidText = await client.PutAsJsonAsync(Resource, new { email = owner.Email, bio = "first\0second" });
        Assert.Equal(HttpStatusCode.BadRequest, invalidText.StatusCode);
    }

    [Fact]
    public async Task ALoginThatAlreadyReadTheAccountCannotOverwriteANewerProfile()
    {
        var owner = await SeedAccount();
        using var profileContext = database.CreateContext();
        using var loginContext = database.CreateContext();
        await using var unitOfWork = new UnitOfWork(loginContext);
        var tokenService = new ConcurrentProfileTokenService(() =>
        {
            profileContext.Users.Where(user => user.Id == owner.Id).ExecuteUpdate(setters => setters
                .SetProperty(user => user.Email, "newer@example.com")
                .SetProperty(user => user.Bio, "Newer biography"));
        });

        var login = await new LoginCommandHandler(unitOfWork, tokenService, NullLogger<LoginCommandHandler>.Instance)
            .Handle(new LoginCommandRequest
            {
                LoginCommandRequestDto = new LoginCommandDto { Email = owner.Email, Password = CurrentPassword }
            }, CancellationToken.None);

        Assert.True(login.IsSuccess);
        var persisted = await profileContext.Users.AsNoTracking().SingleAsync(user => user.Id == owner.Id);
        Assert.Equal("newer@example.com", persisted.Email);
        Assert.Equal("Newer biography", persisted.Bio);
        Assert.NotNull(persisted.LastLoginAt);
    }

    private async Task<User> SeedAccount()
    {
        await using var context = database.CreateContext();
        var identifier = Guid.NewGuid().ToString("N");
        var account = new User
        {
            UserName = identifier,
            Email = $"{identifier}@example.com",
            PasswordHash = BCrypt.Net.BCrypt.HashPassword(CurrentPassword, workFactor: 4),
        };
        context.Users.Add(account);
        await context.SaveChangesAsync();
        return account;
    }

    private async Task<WebApplication> StartApi()
    {
        var builder = WebApplication.CreateBuilder();
        builder.WebHost.UseTestServer();
        builder.Services.AddSingleton<ITokenBlacklistService>(new MutableTokenBlacklist());
        builder.Services.AddJwtAuthentication(AgentCredentialLifetimeTests.Configuration());
        builder.Services.AddAntiforgery(options => options.HeaderName = "X-CSRF-TOKEN");
        builder.Services.AddHttpContextAccessor();
        builder.Services.AddScoped<ICurrentUserService, CurrentUserService>();
        builder.Services.AddScoped<AppDbContext>(_ => database.CreateContext());
        builder.Services.AddScoped<IUnitOfWork, UnitOfWork>();
        builder.Services.AddMediatR(config => config.RegisterServicesFromAssemblyContaining<GetCurrentUserQueryHandler>());
        builder.Services.AddValidatorsFromAssemblyContaining<GetCurrentUserQueryHandler>();
        builder.Services.AddTransient(typeof(IPipelineBehavior<,>), typeof(ValidationBehavior<,>));
        builder.Services.AddApiVersioning(options => options.ApiVersionReader = new UrlSegmentApiVersionReader());

        var app = builder.Build();
        app.UseAuthentication();
        app.UseAuthorization();
        app.RegisterAuthEndpoints();
        app.RegisterCsrfEndpoints();
        await app.StartAsync();
        return app;
    }

    private static async Task Authenticate(HttpClient client, Guid userId)
    {
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", AgentCredentialLifetimeTests.Generate(userId));
        using var csrf = await client.GetAsync("/api/v1/csrf-token");
        csrf.EnsureSuccessStatusCode();
        client.DefaultRequestHeaders.Add("X-CSRF-TOKEN", csrf.Headers.GetValues("X-CSRF-TOKEN").Single());
        client.DefaultRequestHeaders.Add("Cookie", csrf.Headers.GetValues("Set-Cookie").Single().Split(';')[0]);
    }

    private sealed class ConcurrentProfileTokenService(Action updateProfile) : IJwtTokenService
    {
        public string GenerateAccessToken(User user)
        {
            updateProfile();
            return "fixture-access-token";
        }

        public string GenerateRefreshToken() => Guid.NewGuid().ToString("N");
        public DateTime GetTokenExpiration(string token) => DateTime.UtcNow.AddMinutes(5);
        public bool ValidateToken(string token) => throw new NotSupportedException();
        public Guid? GetUserIdFromToken(string token) => throw new NotSupportedException();
        public string? GetTokenJti(string token) => throw new NotSupportedException();
    }
}
