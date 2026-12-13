# AI agent servisi (Python worker) imajı.
#
# Build bağlamı DEPO KÖKÜDÜR (canonical yazar profili src/content altında):
#   docker build -f docker/ai-agent-service/Dockerfile -t blogapp-ai-agent:local .
#
# Canonical profil (src/content/author-profile) imaja birebir kopyalanır ve
# AGENT_PROFILE_DIR ile bağlanır; çalışma zamanı cwd'ye veya geliştirici
# dosya yoluna bağlı değildir. Backend imajı aynı commit'ten derlenmelidir
# (profil revision/hash uyumu; bkz. src/content/author-profile/README.md).
FROM python:3.13.18-alpine3.24@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    AGENT_PROFILE_DIR=/srv/content/author-profile

WORKDIR /srv/ai-agent-service

RUN apk upgrade --no-cache

COPY src/services/ai-agent-service/pyproject.toml ./
COPY src/services/ai-agent-service/requirements.lock ./
COPY src/services/ai-agent-service/app ./app
COPY src/services/ai-agent-service/migrations ./migrations
# Runtime dependencies must use the locked wheels. Remove the build-only Python
# installer and its bundled and vendored dependencies from the finished image.
RUN python -m pip install --only-binary=:all: --require-hashes -r requirements.lock \
    && python -m pip install --no-deps . \
    && python -m pip check \
    && python -m pip uninstall --yes pip setuptools \
    && rm -rf /usr/local/lib/python3.13/ensurepip

COPY src/content/author-profile /srv/content/author-profile

# Unprivileged service identity. Compose runs the container read-only with
# dropped capabilities; only the checkpoint volume and /tmp are writable.
RUN addgroup -g 1001 agent && adduser -D -H -u 1001 -G agent -s /sbin/nologin agent \
    && mkdir -p /srv/ai-agent-service/.agent_checkpoints \
    && chown -R agent:agent /srv
USER agent

HEALTHCHECK --interval=15s --timeout=5s --start-period=120s --retries=4 \
    CMD python -m app.healthcheck

CMD ["python", "-m", "app.service_main"]
