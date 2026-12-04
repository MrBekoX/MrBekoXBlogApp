# EC2 production runbook

These are future operator steps. Do not apply or publish until credentials are
configured and the owner authorizes the release. Never paste real `.env` files
into logs or issue comments, and never run `docker compose config` without
`--quiet` or the secret-safe validation pipeline below on production credentials.

## 1. Prepare images away from t3.micro

Use [the image build guide](DOCKER_HUB_DEPLOYMENT.md). Build the API, web and agent
from the same checkout with one release tag and the `linux/amd64` platform.
Do not compile .NET or Next.js on the 1 GiB instance. The manual GitHub workflow
`image-build.yml` can build all three; registry publishing defaults to disabled.
Pass the exact production `https://DOMAIN` as the build-time site origin and
the approved public author name; these values cannot be changed by adding
container environment variables after the Next.js image is built.
Configure an authorized registry pull identity on EC2 if images are private.

Download `release-manifest.json` from the successful publication workflow for
the reviewed commit. Check its `revision` against that commit and keep a copy
with the release records. Install it beside `deploy.sh`. In `.env` set
`IMAGE_REPOSITORY` and `RELEASE_TAG` to the published values and copy the three
`sha256:…` values after `@` from `images.api`, `images.agent` and `images.web`
to `API_IMAGE_DIGEST`, `AGENT_IMAGE_DIGEST` and `WEB_IMAGE_DIGEST` respectively.
The host preflight requires the rendered Compose references to match this
manifest. Compose pulls by digest for the API, web image, worker, agent
migration and RabbitMQ role bootstrap.

HTML uses a fresh per-request CSP nonce and is dynamically rendered with private,
no-store caching. Keep this policy at any future CDN; do not cache HTML across
visitors or strip its CSP header. Measure the rendering cost on t3.micro during
acceptance. Immutable Next.js static assets retain their normal caching.
Mermaid renders in a disposable opaque sandbox and returns an SVG image. Public
production hosts cache its pinned JavaScript asset. Development/loopback hosts
embed the same trusted package in the renderer document to support Chrome's
local-network restrictions; only these local documents carry the larger payload.
No browser permission or CSP relaxation is required for local preview.

## 2. Prepare the host and TLS boundary

Use a maintained 64-bit Linux image, Docker Engine with cgroup v2 and Docker Compose >= 5.6.1,
Python 3, at least 5 GiB free Docker disk space (10+ GiB recommended), and room for
database backups outside the Docker filesystem. Keep EBS encrypted. On a t3.micro
configure **at least 2 GiB swap** on encrypted EBS before deploying; make it
persistent across reboots and restrict the swap file to root. Do not create swap
on an unencrypted or ephemeral volume. The script verifies configured swap and
combined RAM/swap before any mutation, but encryption is an infrastructure check.

Compose 5.6.1 is the minimum supported exporter and is pinned in CI. Older
versions can omit an explicit `create_host_path: false` when rendering JSON;
the private-profile gate requires this value and rejects ambiguous mount options.
The deployment script checks the CLI version before rendering configuration or
contacting the daemon. See the [official release](https://github.com/docker/compose/releases/tag/v5.6.1).

Terminate HTTPS at an ALB with a managed certificate for `DOMAIN` and
`www.DOMAIN`. Redirect ALB HTTP to HTTPS and forward HTTPS traffic to Nginx port 80.
The EC2 security group must allow port 80 **only from the ALB security group**.
Keep the ALB `routing.http.xff_header_processing.mode` attribute at `append`.
Set target health to `/health`.
Allow SSH only from the administration network. Do not open 3000, 5432, 5672,
6379, 8080 or the RabbitMQ management port. Outbound HTTPS and DNS must reach the
selected LLM provider and `api.openai.com` for embeddings.

Set `ALB_TRUSTED_CIDRS` to the comma-separated canonical subnet CIDRs of this
ALB's nodes, for example `10.0.1.0/24,10.0.2.0/24`; use the actual subnets rather
than the whole VPC. Missing or broad trust fails preflight and edge setup.
Nginx checks the original transport peer against these ranges before accepting
traffic. Only its loopback `/nginx-health` probe bypasses that ingress check.
With ALB append mode, `real_ip_recursive off` selects the rightmost client entry
once, so a caller cannot substitute an earlier forged entry. Rate limits then
count this client address. Nginx overwrites the upstream forwarding headers.
Every authorized apply recreates Nginx after generating these files, including
when the application release tag is unchanged, so trust changes take effect.

The API trusts only Nginx's fixed peer on the dedicated internal `proxy-api`
network, with one forwarded hop. Other services cannot join that network.
If `172.30.250.0/29` overlaps host/VPC routes, choose an unused private /24 to /29
using `PROXY_NETWORK_SUBNET` and update `NGINX_API_PROXY_IP` and `API_PROXY_IP`
together; neither address can be the network, gateway or broadcast address.
Preflight checks this wiring. Direct/local API operation leaves forwarded
headers disabled unless an exact proxy is explicitly configured.

Prepare bind directories for the non-root API image:

```bash
cd /path/to/blogapp/deploy
sudo install -d -o 1001 -g 1001 -m 750 uploads uploads/images keys
cp .env.example .env
chmod 600 .env
# Edit .env locally; keep existing DB credentials/database when upgrading.
```

Generate independent secrets, for example with `openssl rand -hex 32`. The
preflight rejects empty/placeholder secrets and reused broker role passwords.
`JWT_SECRET` needs at least 64 characters, the content service key at least 32,
DB/cache/broker secrets at least 24 and admin password at least 12. DB passwords
must not contain `;` or double quotes; cache passwords must not contain commas.
Random hex values avoid Compose and connection-string quoting problems.

Install the approved author-profile bundle separately from the release images.
Set `AUTHOR_PROFILE_HOST_DIR` to its absolute Linux host path, for example
`/opt/blogapp-private/author-profile`. Copy the private bundle using an approved
private transfer channel to encrypted EBS; never commit it, add it to an artifact,
or upload it to GitHub, a Docker build context, an image or a registry. The API
and worker mount exactly this same directory read-only, and Compose refuses to
create a missing directory. The tracked sample profile remains a development/test
fixture and is rejected by the production gate.

On the server, restrict this directory and its three required files to the release
operator and container GID 1001. For example, install directories with ownership
`release-operator:1001` and
mode 750, and `manifest.json`, `profile.json`, `source/author-profile.source.md`
with ownership `release-operator:1001` and mode 640. Container UID/GID 1001 needs read permission
and directory traversal; other host users must have no access. Do not change the
bundle bytes when transferring: the shared preflight validator verifies the
manifest/content/source hashes before both runtimes read the same bundle.
Run the shared validation before deployment:

```bash
python3 profile_bundle.py validate /opt/blogapp-private/author-profile
bash deploy.sh --check
```

The built API has an independent exact-reader offline check, which does not
construct a host or connect to a database:

```bash
dotnet /path/to/published/BlogApp.Presentation.Api.dll --validate-author-profile /opt/blogapp-private/author-profile
```

Host preflight validates the approved production identity, every declared hash,
the readonly identical mounts, and UID/GID 1001 file access. Configuration-only
validation checks mount wiring without reading private files. Never paste the
bundle, raw source text, or full environment into CI logs. Back up the private
bundle separately to encrypted private storage; restoring images alone does not
restore this source.

Enter the OpenAI project key in `AGENT_LLM_API_KEY`. At the default OpenAI
endpoint, the worker defaults to `gpt-6-luna` through the Responses API. With
both base URLs set to the official OpenAI endpoint, one project key can also
authenticate `text-embedding-3-small` with 1536 dimensions. A custom generation
or embedding endpoint requires an explicit `AGENT_EMBEDDING_API_KEY`. A custom
generation endpoint also requires `AGENT_LLM_MODEL`.
[OpenAI model catalog](https://developers.openai.com/api/docs/models)

## 3. Verify storage before the first apply

Existing installations retain the external `deploy_postgres_data` volume at
`/var/lib/postgresql` and `deploy_redis_data`. The Postgres major version stays 18;
there is no pgvector image replacement or data-directory move. Verify the
running container's actual mount, database version, database name and restore
procedure before upgrading. If the historical data is in a different or
anonymous volume, stop and migrate it explicitly from a verified backup; never
create an empty volume over existing data. Do not run `down -v` or `volume prune`.

For an existing release the apply script identifies the PostgreSQL container by
this volume and refuses migration if a compressed `pg_dump` fails. Copy that dump
to encrypted off-host storage and test restore independently. The script does not
claim its local backup file is a complete disaster-recovery system.

## 4. Validate, then apply only when authorized

```bash
# Default action: validate secrets/config/resources/storage without changing containers.
bash deploy.sh --check
# A brand-new installation has no existing external volumes:
bash deploy.sh --check --first-install
```

The later authorized apply commands are:

```bash
# Existing installation; successful DB backup is mandatory.
bash deploy.sh --apply
# New installation only; refused if the existing PostgreSQL volume/container exists.
bash deploy.sh --apply --first-install
```

Apply pulls prebuilt images, generates the explicit edge trust configuration,
provisions salted broker role definitions, starts
database/cache/broker, runs the Python migration once per release, then starts
API/worker/frontend/Nginx with bounded health waits. The API is the sole broker
topology declarer. Its EF startup migrations finish before the worker fetches
content. The worker cannot start if Alembic fails or required provider settings
are absent. No paid model call is made by the script's health checks; content sync
and user runs can incur provider charges after worker startup.

RabbitMQ 4.3.6 uses a non-management image, a fixed hostname and persisted storage.
Definitions contain salted SHA-256 hashes only. The generated volume is restricted
to this stack. To rotate persisted broker credentials, first use the documented RabbitMQ
CLI credential-rotation procedure, update the matching environment values,
close old user connections and restart broker/API/worker together. Boot imports
seed a blank broker; editing .env or regenerating definitions alone must not be
treated as a verified password rotation. Password changes in PostgreSQL/Redis/JWT/admin accounts have
separate stateful rotation procedures; editing `.env` alone does not update an
existing database role or seeded admin account.

## 5. Acceptance before routing users

Health is necessary but insufficient. With live-call approval and real keys:

1. Confirm all seven runtime services are healthy, all three setup jobs exited 0, and
   `/health/ready` plus `/health/agent` pass from inside the API container.
2. Publish/edit a real article, wait for the real embedding/index update, and ask
   a Turkish question whose answer is in that article. Verify cited text matches
   the stored revision and no static sample content appears.
3. Restart only the Python worker and repeat retrieval; persisted vectors must
   still resolve without replacing them with hash/JSON fixtures. Verify changed
   or deleted content does not remain retrievable under its old revision.
   Restart while a run awaits user input and verify its authoritative checkpoint
   resumes from PostgreSQL `agent.job_checkpoints`. During the reviewed upgrade,
   verify the latest legacy file can seed an empty DB run once; after DB authority
   exists, later files must not replace it. Keep `deploy_agent_state` for that
   controlled legacy import and approved recovery, not as the new write authority.
4. In a real browser through HTTPS, verify guest/authenticated agent acceptance,
   incremental events, cancellation/resume where offered, `/hubs/agent-runs`
   WebSocket negotiation and `/hubs/public-cache` updates. Confirm the internal
   `/api/v1/agent/internal/` path returns 404 at the public proxy.
5. Observe idle startup, first index, repeated Q&A and a research run with
   `docker stats`, `free -m`, `vmstat 1`, RabbitMQ alarms/outbox backlog and EC2
   CPU credits. Require no OOMKilled container, no sustained swap thrashing,
   no broker memory/disk alarm, bounded backlog and acceptable user latency.
   Test a reboot and verify persistent data plus automatic service restart.
6. Test provider timeout/rate-limit and broker interruption: surface an explicit
   error/backlog, preserve accepted work, and confirm recovery. A green offline
   build or heartbeat does not certify provider credentials or response quality.

If this fails on t3.micro, increase memory or move PostgreSQL/broker off-host;
do not remove feature paths, lower safety thresholds or label an unmeasured
configuration production-validated. Compose ceilings total 1424 MiB plus the host
and migration spikes; swap is required here and is not a performance guarantee.

## 6. Operations and rollback

```bash
docker compose --env-file .env -f docker-compose.prod.yml ps
docker compose --env-file .env -f docker-compose.prod.yml logs --tail=100 api ai-agent
docker stats --no-stream
```

Use external monitoring for failed/healthy transitions: Docker Compose does not
automatically restart a merely unhealthy container; the worker exits on fatal
supervised-task failure, while dependency alarms require operator action. Log
rotation is bounded. Rotate/restrict logs and backups as they can contain content.

For application rollback, restore the previously verified manifest, release
tag and all three digest pins together. Retain those records before applying a
new release. For a deployment that predates manifests, record the actual running
image references and repository digests and verify a rollback procedure before
applying the first manifest-pinned release. A current registry tag is insufficient
evidence of what the host was running. Review compatibility of both EF and Alembic
migrations, and run validation before applying. Do not downgrade databases or run the legacy
`rollback-migration.sh` automatically. A schema rollback/data restore requires a
reviewed maintenance procedure and a tested restore, with worker/API writers
stopped. Preserve `uploads`, data-protection `keys`, PostgreSQL and RabbitMQ data.
Back up and restore current `agent.job_checkpoints` with the PostgreSQL job state.
Retain a consistent backup of `deploy_agent_state` for legacy checkpoints/import;
both stores can contain private user input. The new worker does not update those
legacy files, so a volume-only restore cannot recover new continuation state.

## Agent readiness rollout and proof

The readiness change adds Alembic `0008` for immutable-source indexing budgets and
run embedding usage classification, and `0009` for DB-authoritative continuations.
Drain/quiesce old file-writing workers before the checkpoint transition; do not
mix old file writers with first-time legacy import for the same run. Apply the
reviewed migrations before starting the new worker, through the existing release
migration step. Back up the DB and
checkpoint volume together. Application rollback can retain the additive tables;
prefer that or roll-forward. Downgrading deletes indexing accounting history and
requires a separate approved maintenance/data-loss decision, never an automatic rollback.
An older application cannot resume new DB-only checkpoints from the retained file
volume. Keep the new checkpoint adapter when rolling back unrelated changes, or
review an explicit quiesced export/recovery procedure before a version downgrade.

Set `AGENT_LLM_API_MODE` when selecting `responses` or `chat_completions`
explicitly. Responses reasoning effort is configurable through
`AGENT_LLM_REASONING_EFFORT` when the selected model supports that effort.
Chat Completions capabilities use `AGENT_LLM_OUTPUT_TOKEN_PARAMETER`,
`AGENT_LLM_SUPPORTS_TEMPERATURE` and `AGENT_LLM_STREAM_USAGE`. Per-source indexing
bounds use `AGENT_CONTENT_SYNC_MAX_EMBEDDING_TOKENS` and
`AGENT_CONTENT_SYNC_MAX_EMBEDDING_REQUESTS`.

Optional trace export is disabled with empty endpoints. `API_OTEL_ENDPOINT` and
`AGENT_OTEL_ENDPOINT` accept full OTLP/HTTP `/v1/traces` URLs; the worker also uses
the sibling `/v1/metrics`. Restrict collector reachability and retention as operator
policy. Timeout defaults are 1000 ms for API and 1 second for worker, bounded by
their validated configuration. The application exporters exclude raw prompt,
profile, result, auth and SQL/query content. External auto-instrumentation/exporters
need their own privacy review; do not assume these application guards configure them.

Local SDK/collector, storage, browser fixture and component integration evidence is
documented in [the verification ledger](../agent-readiness/verification.md).
It does not establish live cross-service provider quality, backup restoration or
EC2 capacity. Run approved staging and operational acceptance with explicit policy
thresholds against the deployed commit before declaring those layers accepted.

## Configuration references

- [RabbitMQ boot-time definitions](https://www.rabbitmq.com/docs/definitions)
- [RabbitMQ absolute memory watermark](https://www.rabbitmq.com/docs/memory)
- [RabbitMQ production resource guidelines](https://www.rabbitmq.com/docs/production-checklist)
- [Compose dependency conditions](https://docs.docker.com/reference/compose-file/services/)

- [RabbitMQ credential rotation](https://www.rabbitmq.com/docs/access-control#credential-rotation)
- [RabbitMQ release support](https://www.rabbitmq.com/release-information)
- [Node.js supported releases](https://nodejs.org/en/about/previous-releases)
- [Docker build context ignore files](https://docs.docker.com/build/concepts/context/)
- [.NET garbage collector memory limits](https://learn.microsoft.com/en-us/dotnet/core/runtime-config/garbage-collector)
