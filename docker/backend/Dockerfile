# Build stage
FROM mcr.microsoft.com/dotnet/sdk:10.0.404-noble@sha256:cf3f65c82e25016f002204a1940137934f5a368b4fa7084b6b744b08a4832eff AS build
WORKDIR /src

# Copy solution and project files (layer cached until .csproj changes)
COPY ["BlogApp.sln", "./"]
COPY ["src/backend/Core/Domain/Domain.csproj", "src/backend/Core/Domain/"]
COPY ["src/backend/Core/Application/Application.csproj", "src/backend/Core/Application/"]
COPY ["src/backend/Infrastructure/Infrastructure/Infrastructure.csproj", "src/backend/Infrastructure/Infrastructure/"]
COPY ["src/backend/Presentation/API/API.csproj", "src/backend/Presentation/API/"]
COPY ["src/backend/BuildingBlocks/BuildingBlocks/BuildingBlocks.csproj", "src/backend/BuildingBlocks/BuildingBlocks/"]

# Restore dependencies (cached until .csproj/.sln changes)
RUN dotnet restore "src/backend/Presentation/API/API.csproj"

# Copy only backend source (not frontend)
COPY ["src/backend/", "src/backend/"]

# Canonical author profile (Who am I, K2/A33): API.csproj links ../../../content/author-profile/**
# into the publish output as content/author-profile/ (manifest.json, profile.json, source/**).
# Copied byte-for-byte; the runtime verifies sha256(profile.json) against manifest.content_hash.
COPY ["src/content/author-profile/manifest.json", "src/content/author-profile/profile.json", "src/content/author-profile/"]
COPY ["src/content/author-profile/source/", "src/content/author-profile/source/"]

# Publish directly (includes build - no need for separate dotnet build)
WORKDIR "/src/src/backend/Presentation/API"
RUN dotnet publish "API.csproj" -c Release -o /app/publish /p:UseAppHost=false

# Build the constrained LGPL APNG decoder from verified upstream source.
FROM mcr.microsoft.com/dotnet/sdk:10.0.404-noble@sha256:cf3f65c82e25016f002204a1940137934f5a368b4fa7084b6b744b08a4832eff AS apng-codec
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential ca-certificates curl pkg-config xz-utils zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
COPY ["docker/backend/build-apng-ffmpeg.sh", "/tmp/build-apng-ffmpeg.sh"]
RUN bash /tmp/build-apng-ffmpeg.sh /opt/blogapp-ffmpeg

# Runtime stage
FROM mcr.microsoft.com/dotnet/aspnet:10.0.15-noble@sha256:446dbac5f41166b69462c29c109999b5bfc893993c4fe112cfe4a25e953272c5 AS runtime
WORKDIR /app

# Install health check dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl zlib1g \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user for security
RUN groupadd -g 1001 appgroup && \
    useradd -u 1001 -g appgroup -s /bin/bash -m appuser

# Copy published app
COPY --from=build /app/publish .
COPY --from=apng-codec /opt/blogapp-ffmpeg/bin/ffmpeg /usr/local/bin/ffmpeg
COPY --from=apng-codec /opt/blogapp-ffmpeg/share/doc/blogapp-ffmpeg/ /usr/share/doc/blogapp-ffmpeg/
COPY --from=apng-codec /tmp/build-apng-ffmpeg.sh /usr/share/doc/blogapp-ffmpeg/build-apng-ffmpeg.sh

# Create uploads and DataProtection keys directories with proper ownership
RUN mkdir -p /app/uploads/images /app/keys && \
    chown -R appuser:appgroup /app /app/uploads /app/keys

# Switch to non-root user
USER appuser

# Expose port
EXPOSE 8080

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -f http://localhost:8080/health/live || exit 1

# Set ASP.NET Core environment
ENV ASPNETCORE_URLS=http://+:8080
ENV ASPNETCORE_ENVIRONMENT=Production
ENV BLOGAPP_FFMPEG_PATH=/usr/local/bin/ffmpeg

ENTRYPOINT ["dotnet", "BlogApp.Presentation.Api.dll"]
