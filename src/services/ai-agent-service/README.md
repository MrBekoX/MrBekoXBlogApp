# AI agent service

The Python 3.13 worker consumes blog agent jobs from RabbitMQ, retrieves verified
blog and profile content, and publishes run events to the .NET backend. The
default generation model is OpenAI GPT-6 Luna. Embeddings use OpenAI
`text-embedding-3-small` with 1536 dimensions.

The production composition lives in `app/service_main.py`. Model credentials,
database access, and the backend content service must be configured before
starting it. Missing credentials are configuration errors; no synthetic model
response or hashing embedding is substituted.

## Configuration

Copy `.env.example` to a local `.env` and fill its required values. Never commit
that file. Process environment values take precedence over `.env` values. The
loader searches only up to this service's root; `AGENT_ENV_FILE` can select an
explicit file independently of the working directory.

Required provider settings:

| Variable | Purpose |
| --- | --- |
| `AGENT_LLM_API_KEY` | Generation API key |
| `AGENT_LLM_MODEL` | Defaults to `gpt-6-luna` for the official OpenAI URL. Required for custom URLs. |
| `AGENT_EMBEDDING_API_KEY` | Embedding API key. Falls back to `AGENT_LLM_API_KEY` when both URLs point to the official OpenAI endpoint. |
| `AGENT_EMBEDDING_MODEL` | `text-embedding-3-small` |
| `AGENT_EMBEDDING_BATCH_SIZE` | Embedding request batch size, at most 32 |
| `AGENT_DB_PASSWORD` | Password for the worker's PostgreSQL connection |
| `AGENT_CONTENT_BASE_URL` | Backend internal content API |
| `AGENT_CONTENT_SERVICE_KEY` | Shared key for the internal content API |

Once PostgreSQL, RabbitMQ and the backend content service are configured, set
`AGENT_LLM_API_KEY` to an OpenAI project key. With both base URLs set to
`https://api.openai.com/v1` and `AGENT_EMBEDDING_API_KEY` empty, the worker uses that key for both generation and
embeddings. Remove overrides for the old endpoint, model or embedding key when
migrating an existing local file to this configuration.

GPT-6 Luna on the official API uses Responses with `reasoning.effort=none` so
that short routing and verification calls have enough visible output tokens.
The worker keeps conversation state locally and sends `store: false`.
A completed stream must include matching final text and provider token usage.
See the [GPT-6 Luna model page](https://developers.openai.com/api/docs/models/gpt-6-luna)
and [Responses migration guide](https://developers.openai.com/api/docs/guides/migrate-to-responses).

`AGENT_LLM_API_MODE` can select `responses` or `chat_completions`. Other
configured model IDs and custom URLs default to Chat Completions.
`AGENT_LLM_REASONING_EFFORT` can override the model-specific effort.
Chat Completions use `AGENT_LLM_OUTPUT_TOKEN_PARAMETER` to select
`max_tokens` or `max_completion_tokens`. `AGENT_LLM_STREAM_USAGE` and
`AGENT_LLM_SUPPORTS_TEMPERATURE` default to `true`. Responses only sends a
requested temperature when effort is `none` and temperature support is enabled.

Run token admission covers chat and uncached query embeddings. Content indexing
has a separate durable owner for each article revision/hash and embedding model.
`AGENT_CONTENT_SYNC_MAX_EMBEDDING_TOKENS` defaults to 1,048,576 and
`AGENT_CONTENT_SYNC_MAX_EMBEDDING_REQUESTS` to 2,177, derived from the existing
input byte/split bounds. These are engineering limits, not monetary targets.
Limits are pinned on first reservation; raising configuration does not replenish
an existing owner's allowance. Apply migration `0008` before the new worker.
Reported, estimated and uncertain usage stay distinguishable in the ledger;
pending/uncertain calls retain admission cost after retries or crashes.

Embedding usage is separate from the existing wire chat `UsageRecord`; it is
available through the ledger and content-free telemetry. A cache hit does not
issue or charge a new embedding request. Indexing limits are per source version,
not a global account spending limit across arbitrarily many authorized edits.

The embedding endpoint has its own `AGENT_EMBEDDING_BASE_URL`; it does not inherit
the chat provider's base URL. Configure a dedicated embedding credential whenever
either base URL points to a custom endpoint.

Canonical author profile JSON contains versioned source content and provenance.
It remains an input to retrieval and citation validation. It does not provide
embedding vectors or replace the embedding model.

Real profile preparation stays private. Use `profile_bundle.py` from `deploy/` in the
private [MrBekoXBlogApp-deploy](https://github.com/MrBekoX/MrBekoXBlogApp-deploy)
checkout. The [local Docker setup](../../../docker/README.md) shows how to run
the helper by absolute path. It preserves approved Markdown bytes and builds a
Git-ignored bundle. Both services mount that same bundle read-only at runtime.
Never put personal source or generated profile files in Git, build contexts,
image layers or registries.
Run `python tools/verify_profile.py /absolute/private/profile-directory` for an
offline check of the worker's exact profile reader and request-local owner route.

For the complete production stack and resource limits, see
`PRODUCTION_DEPLOYMENT.md` under `deploy/` in the private deployment repository.
Preparing the files does not start the stack or call the provider.

## Local setup and checks

From this directory, using a Python 3.13 environment:

The dev/storage hash lock is validated on Linux/WSL, matching CI. A native
Windows Python installation was not verified; keep Windows and Linux virtual
environments separate and use the actual working interpreter path.

```bash
python -m pip install --require-hashes -r requirements.lock -r requirements-dev.lock
python -m pip install --no-deps --no-build-isolation -e .
python -m pip check
python -m pytest tests -q \
  --ignore=tests/messaging_broker \
  --ignore=tests/intake \
  --ignore=tests/events \
  --ignore=tests/worker \
  --ignore=tests/control \
  --ignore=tests/content_sync \
  --ignore=tests/integration
python ../../content/author-profile/tools/update_manifest.py --check
```

For real PostgreSQL migration and storage checks without Docker or model calls:

```bash
python tools/verify_storage.py
```

The runner creates a disposable local PostgreSQL cluster, applies the complete
Alembic chain, checks persistent removal/restart behavior and vector constraints,
then verifies the new migration's downgrade/upgrade. It does not simulate an AI
provider or certify semantic answer quality.

For a one-request live GPT-6 Luna smoke test, use
`AGENT_RUN_PAID_TESTS=1 python -m pytest tests/live/test_openai_luna_generation.py -q`
from the service directory. It uses the service `.env` or the file selected by
`AGENT_ENV_FILE`, sends a fixed test prompt and checks the returned model and
token usage.

Paid retrieval acceptance is separate and opt-in. After the owner authorizes real
calls, provide a **dedicated migrated test database**, provider keys and set
`AGENT_RUN_PAID_TESTS=1`, then run
`python -m pytest tests/live/test_openai_semantic_retrieval.py -q`.
Normal test runs skip it. It creates real vectors and checks index persistence,
article scoping and removal. Use test database credentials, never production.

Production SQL storage uses typed `real[]` vectors and bounded article-scoped
cosine/BM25 retrieval. A search loads at most 512 chunks; larger scopes are
rejected explicitly to protect the small worker's memory. Large source chunks
are split into bounded real OpenAI requests and their vectors are pooled; no
synthetic vector fallback exists.

The fast checks exercise real configuration validation, model and wire schemas,
filesystem checkpoints, input policies, content chunking, and citation rules.
Local HTTP tests exercise HTTP parsing and SSRF checks without calling an AI
provider. Synthetic agent providers, scripted agent acceptance harnesses, and
their generated evaluation reports have been removed.

The infrastructure suites require actual PostgreSQL and RabbitMQ instances and
their documented test credentials. Run those serially against disposable test
databases and vhosts. They are not provider acceptance tests. External web checks
require `AGENT_RUN_NETWORK_TESTS=1`.

After configuring credentials and infrastructure, apply migrations and start the
worker:

```bash
python -m alembic -c migrations/alembic.ini upgrade head
python -m app.service_main
```

Running these commands starts real services and can make billable provider
requests once jobs arrive. Provider quality and EC2 memory capacity require live
validation after deployment credentials are supplied.

## Production readiness

The worker admits each job through `agent_core.readiness` before model or tool
work. That gate applies the hard budget already on `BudgetPolicy` (iterations,
tokens, wall clock), a sliding request and token window for the user, the
client IP when it is present, and the process, plus a daily token ceiling.
`AGENT_READINESS_STORE=postgres` shares the window across workers
(migration `0010`). Provider 429/5xx responses trip a per-client circuit
breaker; `AGENT_LLM_FAILOVER_MODEL` sends the same request to a secondary
model after a jittered pause. Exact repeated questions can reuse a stored
outcome when `AGENT_QUERY_CACHE=exact`, scoped to the tenant, article hash,
and prompt version.

User text, tool parameters, and tool output are scanned as untrusted data.
Approved tools are the pinned `search_web`, `read_source`, `extract_text`,
and `assess_source` schemas. Write actions such as sending content wait for
the raw parameter digest, and the API event detail for `agent.action.proposed`
carries those parameters rather than the agent summary. Answers are filtered
for secrets, stack traces, and echoed system prompts. Audit rows are masked
and expire from export after `AGENT_AUDIT_TTL_SECONDS` (30 days unless set).
`AGENT_KILL_SWITCH=revoke` or a JSON file at `AGENT_KILL_SWITCH_PATH` stops
new runs, switches to suggestion-only, or disables one tool. `AGENT_EGRESS_HOSTS`
limits outbound model and content hosts when set. The broker user must be a
dedicated account (`agent_svc`), not `guest` or `admin`. The container runs
as uid 1001 with a read-only root filesystem.

`python -c "from agent_core.readiness.observe import render_dashboard, Metrics; print(render_dashboard(Metrics()))"`
prints the in-process SLA snapshot. OpenTelemetry spans `invoke_agent`,
`chat`, `execute_tool`, and `embeddings` keep the `gen_ai.*` attributes.
`tests/readiness/golden_cases.json` pins the prompt and tool-schema hashes
and the offline injection and DLP cases.

## Internal interfaces

`prepare_and_route`, `execute_plan`, and `resume` are the worker's core entry
points. A routing decision is retained through checkpoint continuation. The
backend validates article revisions, profile snapshots, permissions, and action
approval; clients communicate with the backend and its SignalR stream.

See `docs/entry-points.md`, `docs/port-contracts.md`,
`docs/configuration.md`, and `docs/state-schema-versions.md` for interface details.

## Capabilities and recovery boundaries

The production worker accepts requests for a pinned published article. It checks
the question against the article before choosing Fast or Analysis. An unrelated
question receives a scope notice. Related questions use PostgreSQL retrieval and
answer verification against the same article revision. The public worker has no
web tools and rejects saved plans that would leave the article scope.

After migration `0009`, production checkpoint payloads and their job fence checks
commit in the same PostgreSQL transaction, including lease/deadline/cancellation
checks. A DB connection loss cannot commit an old filesystem mutation after a
newer owner. Existing file checkpoints are a legacy import source; after DB
authority starts, later legacy files cannot override it. Drain/quiesce old
file-writing workers before the first import. Custom/local worker injection
must provide the same guarded factory to claim this guarantee. Job recovery is
bounded at-least-once execution: research/QA graph nodes may run again. Durable
cost admission and backend action idempotency do not make provider calls exactly once.

## Optional telemetry and evaluation

Set `AGENT_OTEL_ENDPOINT` to a full OTLP/HTTP `/v1/traces` endpoint to enable
standard OpenTelemetry trace and metric exporters. Metrics use the sibling
`/v1/metrics` path. Empty disables export. `AGENT_OTEL_TIMEOUT_SECONDS` defaults
to 1 and accepts 0.1–10 seconds. Queues, timeout and shutdown are bounded; export
failures do not change agent outcomes. W3C trace parentage passes through versioned
envelopes. Prompt/profile/answer/auth content is excluded; metric dimensions do
not contain run, conversation or trace IDs. GenAI fields follow the development
conventions documented in the readiness specification, not a stability guarantee.

```bash
python tools/evaluate_grounding.py --check-corpus --scope all
# Assess bounded observations captured separately; this makes no provider call.
python tools/evaluate_grounding.py --readiness-results /path/to/observations.json
```

The approved nine-case paid corpus remains separately bounded. The additional
24-case TR/EN readiness dataset validates schema/coverage offline and can assess
explicitly supplied observations; it does not execute those cases or infer live
quality from labels. Reports distinguish missing measurements and record dataset,
prompt and commit identities. No model judge has been human-calibrated here.

See the repository [specification](../../../agent-readiness/spec.md),
[findings](../../../agent-readiness/findings.md) and
[verification ledger](../../../agent-readiness/verification.md) for current proof
and open real-provider/full-service/deployment acceptance.
