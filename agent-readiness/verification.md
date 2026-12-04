# Verification ledger

Date: 2026-10-25 (Europe/Istanbul). Baseline: `fca834626560829420de9320978c96ad5c71d23d`.
Validated implementation: `5ee54d12c06b66fbde8a3c2949aa8106719386bb`.
Runtime commit: `b8718029f80b5ee8f256d045cd4829237768ecdc`; API/security commit:
`4295bd1ecc6cff69d16c28e398e125d275b1b2ad`. The following delivery-receipt commit
changes documentation only. Exact delivery HEAD and remote CI runs are recorded in the PR description;
no local result substitutes for those checks. Local main remains at the baseline pending explicit merge approval.
Commands below never authorize paid requests or production operations.

## Final gate summary

Counts from focused suites overlap. Do not sum them into a fabricated total.

| Layer | Final actual evidence | Boundary |
| --- | --- | --- |
| .NET build/full suite | PASS: final Release build, 0 errors; **666/666 tests**, 6.63 minutes, exit 0 | Real PostgreSQL/RabbitMQ and actual HTTP/socket/projection; no Python/provider/browser chain |
| Python full suite | PASS: **1261 tests, 9 skips**, 387.09 s, exit 0 | Real DB/broker, including storage; paid/network opt-ins 0. Precedes only the model-ID metadata leaf below |
| Final metadata leaves | PASS: **54 offline/CLI tests**, 38.29 s, exit 0 | Colon/slash model IDs preserved; all other labels strict. Read-only Git probes also leave index bytes/mtime unchanged; no app/DB/broker change |
| Fresh migration/storage | PASS: **42 tests**, 25.24 s; `0009 → 0005 → 0009`, exit 0 | Brand-new embedded PostgreSQL; no production restore/downgrade claim |
| Collaboration completion recovery | PASS: **75 tests**, 23.96 s | 21 actual worker/JobStore/DB recovery cases; injected fault before terminal SQL, not an OS-crash claim |
| Retry/error/admission telemetry | PASS: **19 collector tests** / 8.30 s and **30 budget regressions** / 1.05 s | Actual SDK/OTLP protobuf collector; callback retry count differs from paid HTTP count |
| .NET focused security/telemetry | PASS: **46 tests**, 4.95 s; included in full suite | Actual JWT/HTTP/socket/collector, revocation-during-query and guest controls |
| Deployment/Compose/workflow | PASS: **22 tests**, 6.707 s | Final templates and static Docker context policy; no deployment |
| Canonical/corpus | PASS: manifest and approved 9-case corpus; 24 additional behavior cases | 0 provider calls; no semantic quality score |
| Frontend patched tooling | PASS: **272 tests /30 files**, 4.00 s; TypeScript; lint **0 errors/21 warnings** | All 9 stricter Next React lint errors repaired without rule/ignore changes; stale cache/deadline/manual-refresh regressions included |
| Production frontend build | PASS, Next 16.4.1/Turbopack, types enabled | Removed unsupported webpack-only CSS option; no source/type error ignored. Expected no-store routes remain dynamic; no production backend/provider acceptance inferred |
| Final Chrome agent fixture | PASS: **8/8** | Final source, real Chrome155, loopback API/SignalR fixtures; no live backend/provider |
| Final Chrome Mermaid | PASS | Actual component/route/document/CSP/bundle; empty/A/B/clear/same-A; source/token/opaque DOM guards; 0 external/canary/console errors. Not sanitizer-byte remediation or public deployment proof |
| Secret scan | PASS: Gitleaks 8.30.1, final staged diff 766.32 KB, no leaks | No network/private-file mount, full redaction; not a full-history or ignored-file scan |
| Dependency audit | Python runtime **60/0**, dev **74/0** known vulnerabilities | Current advisory query, not proof against unknown vulnerabilities |
| .NET advisory inventory | Completed; five ImageSharp 3.1.12 warnings | Named sinks triaged against existing guards; library not called clean |

Remote CI/review is checked against the pushed delivery HEAD and reported with the PR. A task-owned npm process
was temporarily suspended during measured shared-host I/O pressure, then resumed and completed;
no process remains suspended. Global settings and existing virtual environment were preserved.

## Environment and ownership

| Check | Result | Evidence / boundary |
| --- | --- | --- |
| Initial Git tree | PASS | Clean tracked/untracked status; ignored private work preserved; no merge/rebase state. No AGENTS.md found in root/parent or repository search. |
| Remote/main | PASS | Authorized elevated `git fetch origin --prune`; HEAD, local main and fetched origin/main equal baseline. Feature branch created from origin/main. |
| Python Windows | BLOCKED | `py -3.13 --version` cannot find its registered executable. Existing `.venv` has Linux layout; it was not overwritten. |
| Python WSL | PASS | Existing `/mnt/d/MrBekoXBlogApp/src/services/ai-agent-service/.venv/bin/python --version`: 3.13.12. System python3 is 3.12.3 and is not used for service tests. |
| .NET / Node / npm | PASS | Actual commands: .NET SDK 10.0.400; Node v24.16.0; npm 11.13.0. |
| Docker / Compose | PASS environment | Client and daemon 29.9.2; Compose v5.6.1. Elevated access required; no running containers initially. |
| Chrome | PASS environment | Installed Chrome 155.0.8059.85; browser acceptance not inferred from version. |
| Context7 / Plan Mode | UNAVAILABLE | No matching tools. Official pages opened; written executable plan used. |
| Technical record path | PASS | `git check-ignore agent-readiness/spec.md agent-readiness/verification.md` returned no match (exit 1). No ignore rules changed. |

## Executed baseline gates

| Layer | Working directory / command | Result |
| --- | --- | --- |
| Frontend unit/fixture | `src/frontend/blogapp-web`: `npm test` | PASS, 29 files / 264 tests. |
| Frontend lint | same: `npm run lint` | FAIL baseline: 8 errors, 26 warnings; rules unchanged. |
| Frontend typecheck | same: `npx --no-install tsc --noEmit --incremental false` | PASS. |
| Python brokerless | service: existing WSL interpreter `-m pytest tests -q` with current CI infrastructure-directory exclusions, `AGENT_ENV_FILE=/dev/null`, paid/network opt-ins 0 | 988 PASS, 21 SKIP plus the newly added F01 regression failed correctly; that new test was collected during the baseline run, so this was not an immutable pristine-baseline measurement. |
| .NET build | root: `dotnet build src/backend/Presentation/Api.Tests/BlogApp.Presentation.Api.Tests.csproj -c Release --no-restore --nologo -v minimal` after fresh restore | PASS, 0 errors / 25 warnings, 55.86 s. Fresh restore confirmed existing ImageSharp warnings. |
| .NET brokerless | root: `dotnet test ... -c Release --no-build --nologo -v q --filter <exact current CI filter>` | PASS, 413 tests, 0 skipped, 46 s. |
| .NET full real infrastructure | root: `dotnet test ... -c Release --no-build --logger console;verbosity=minimal`, dedicated DB/broker | ABORTED, not PASS. 32 tests completed; then no progress. Managed stack contained async/test-runner waits. Only the verified task testhost was terminated after 11 m 13 s. Final rerun requires bounded no-dump hang diagnostics. |

## Implemented regression evidence

Counts below overlap; do not add them into a fabricated total. These are actual local runs,
not remote CI and not real-provider semantic acceptance.

| Requirement | RED | GREEN / layer |
| --- | --- | --- |
| R01 collaboration | Actual worker returned `failed/config_error` instead of `needs_input` (1 failed) | Worker/FileCheckpointStore continuation and durable-budget binding: 12 PASS. Restart, backend-result-only completion and repeated/foreign/stale approval rejection included. |
| R02 checkpoint fencing | Stale owner overwrite, then fresh critic reproduced connection-loss rollback gap | Migration 0009 stores authoritative bytes with job ownership in one transaction. Fresh 42-test storage gate covers connection termination, ordering, active guards, legacy import and missing-ID fallback denial. |
| R03 embedding admission | Reported usage absent from ledger and exhausted budget still issued HTTP (2 failed) | Reported/estimated/uncertain classification, exact cache-hit no-HTTP/no-charge and durable orphan reservation checks pass. Abrupt subprocess `os._exit(23)` leaves pending cost charged under the new fence. |
| R04 provider capabilities | Explicit output token key ignored; incompatible temperature/key accepted (3 failed) | Existing SSE/config/embedding transport suite: 82 PASS. Provider/model unchanged. |
| R05 trace propagation | Missing wire/worker parent, then retry/admission counters absent | Real SDK/OTLP collector privacy/context/failure checks pass. Current Python 19 collector +30 budget tests and .NET 46 focused tests; full live cross-service collector acceptance remains separate. |
| R06 dataset | Missing coverage, actual intent/provenance mismatch, unknown usage/overflow and model-ID rejection | Revised 53-test offline/CLI gate passes. 24 public cases/12 subsets × TR/EN; model and golden source identities bound, missing values remain unknown. Semantic quality unmeasured. |
| R11 optional sources | Missing project repository returned failed/config_error (2 failed) | Guidance/composition tests now require honest partial availability, without invented sources. Broader runtime subset: 224 PASS. |

## Additional executed gates

| Layer / command | Actual result / boundary |
| --- | --- |
| Clean hash environment | WSL Python 3.13.12 at `/tmp/mrbekox-readiness-ci-20261025/bin/python`; two hash locks installed together, editable `--no-deps --no-build-isolation`, `pip check`: PASS. Previous 50 runtime pins preserved; additive OTel SDK/exporter packages only. Existing `.venv` untouched. |
| `tools/verify_storage.py`, clean interpreter | Earlier 17-test snapshot passed; final fresh cluster 42 tests and `0009 → 0005 → 0009` passed. Old venv attempt was BLOCKED by incomplete embedded-postgres, not a behavioral RED. A Docker-target downgrade was rejected by automatic review and never run; the safer brand-new embedded cluster completed the authorized migration gate instead. |
| Full Python, clean interpreter | PASS 1261/9 skips with paid/network opt-ins 0 and explicit dedicated DB/broker overrides; no `docker/.env` discovery. A prior stopped attempt exposed 72 fixture setup errors (new FK omitted from explicit reset lists); five lists were corrected without CASCADE/constraint/test changes. |
| Canonical manifest | PASS (`manifest tutarli`), no provider calls. |
| Existing grounding corpus | PASS, 9 cases, 0 provider calls; new dataset separately verified by evaluator tests. |
| Browser fixture acceptance | Final source PASS, real Chrome155, 8/8 scenarios: normal, lost terminal GET, reconnect, research restoration, provisional recovery/clock skew/expiry/final offline. Additional actual Mermaid component smoke passes. These are loopback fixtures, not live backend/provider. |
| `python -m unittest discover -s deploy/tests -v` | Final PASS, 22 tests, 6.707 s. Existing Docker context policy first failed for local `out/`; all three image deny lists now exclude it. Static policy evidence, not a live image scan. |
| Python advisory audit | `uv tool run --from pip-audit==2.10.1 pip-audit --disable-pip --no-deps -r requirements.lock --format json`: PASS, 60 dependencies, no known vulnerabilities at query time. Does not prove absence of unknown vulnerabilities. |
| Python dev advisory audit | PASS, 74 dependencies, no known vulnerabilities at query time. |
| Python SAST | Bandit 1.9.4 on `app tools`: raw exit 1, 0 high/96 medium/33 low, 27,728 LOC at the delivery scan, no skipped checks or new suppressions. Source triage: 95 SQL-template flags use validated identifiers and bound data; enum token labels are not credentials; heartbeat is container-local; assertions follow enforced invariants; telemetry exception isolation preserves outcomes; CLI subprocesses use fixed argument arrays without shell evaluation. This is scoped triage, not a clean raw scan or whole-stack certification. |
| Frontend dependency audit | Final production and all/dev graphs each show 0 high/critical, 2 moderate. Production blocking high/critical gate exits 0; full raw audit exits 1 for the trusted-build selector-parser warnings, documented with vendor reachability. Next16.4.1, Axios1.20.0, Zod4.6.6, Mermaid12.2.0, Vitest4.1.12/Vite7.3.7 and targeted compatible transitive patches installed without force/peer overrides. |

Dedicated targets: PostgreSQL 18.6 on loopback 25432. Initial Docker-backed broker vhost stopped
with `reopen_for_writes` timeout; shared-host `IO/WalSync` waits were measured. Final successful
suites used the same pinned RabbitMQ 4.3.6 on 35672/35673 with a task-owned durable WSL bind path.
No fsync/durability setting was relaxed. Images are immutable CI digests, with task labels and no production mounts.
DB/vhost fixtures are disposable; .NET and Python broker suites run serially.

Final .NET command uses Release `--no-build`, normal console + TRX output, and
`--blame-hang --blame-hang-timeout 10m --blame-hang-dump-type none`. Final Python command is
`-m pytest tests -q --maxfail=1 --durations=10 -o faulthandler_timeout=180`; an explicit storage DB URL
includes real storage tests. Fail-fast would fail the gate; the successful run executed every case.

Code review used runtime, integration and quality specialists with bounded worker/critic waves under
four slots. Fresh independent reviews found the cross-resource checkpoint race, acceptance-client
constructor mismatch and SSE sibling boundary; all were reproduced before repair. Query-token auth
support was rejected as absent, claim casing was not asserted as the sole JWT cause, and raw query
capture was fixed at its actual Information-log boundary. No formal repository-wide scan is claimed.

## Acceptance layers kept separate

Static review, unit/contract/fixture, real PostgreSQL/RabbitMQ, browser with fixtures, real provider,
full-service acceptance and deployment/capacity will each receive their own final status. No real
provider request, staging operation or deployment has been run. Paid acceptance is BLOCKED without
an explicit operation-specific budget. Deployment/capacity is BLOCKED without an approved target and scenario.

## GPT-6 Luna integration on 2026-12-03

These results apply to the local changes based on `8dcefdc`.

| Check | Result |
| --- | --- |
| Provider/configuration regressions and worker deadline | 93 passed and 3 skipped on Windows, including the opt-in live smoke skip |
| Hash-locked runtime checks | Adapter, telemetry, dotenv and worker deadline tests passed 187 cases with two discovery skips. Production composition and evaluation gates passed 19 cases with the live smoke skipped |
| Brokerless CI subset on hash-locked Windows Python | 1,090 passed and 75 skipped. Live provider and network opt-ins were disabled |
| Worker state, QA and research | 89 passed on Windows. The three deadline regressions also reproduced against the previous worker |
| Compose and deployment preflight | 25 passed |
| Existing local Docker configuration | Compose validation exited 0 with a process-only placeholder key. The rendered worker environment resolved to GPT-6 Luna over Responses and reused the key for OpenAI embeddings |
| Canonical profile manifest | Check exited 0 |
| Grounding corpus | Nine grounding cases and 24 behavior cases validated offline, with zero provider calls |
| Real PostgreSQL | All 63 storage tests passed against a disposable embedded PostgreSQL cluster, with successful migrations to `0009`, down to `0005` and back to `0009`. The Windows test cluster used the C locale |
| PostgreSQL deadline and cancellation fencing | 7 integration tests passed against a separate disposable PostgreSQL cluster |
| Real RabbitMQ | 17 broker tests passed on the CI-pinned 4.3.6 image, including consumer recovery after a real broker restart. Fixed loopback ports and a disposable persistent test volume kept the endpoint and topology stable across restart |
| Live OpenAI Responses and semantic acceptance | Pending an authorized OpenAI project key and paid test opt-in |

The local default is `gpt-6-luna` through the official Responses API. The actual
Docker configuration uses the generation key for OpenAI embeddings when a separate
embedding key is absent. See the [model documentation](https://developers.openai.com/api/docs/models/gpt-6-luna)
and [streaming contract](https://developers.openai.com/api/reference/resources/responses/streaming-events).

## OpenAI generation retry policy on 2026-12-04

OpenAI generation honors a temporary failure's `Retry-After` within the run
deadline and attempt budget. Billing and quota failures end the call. Ambiguous
server and transport failures after send retain uncertain usage. See the
[OpenAI rate limit guide](https://developers.openai.com/api/docs/guides/rate-limits).

| Check | Result |
| --- | --- |
| Hash-locked Windows Python brokerless CI subset | 1,111 passed, 75 skipped. This includes updated OpenAI transport, budget and telemetry coverage |
| Combined real PostgreSQL and RabbitMQ | 140 passed on hash-locked Windows Python across `worker`, `intake`, `control`, `events`, `content_sync`, `integration` and `messaging_broker`. The test cluster used C locale, the broker used the pinned RabbitMQ 4.3.6 image and both used isolated loopback endpoints |
| Live OpenAI and full-service acceptance | Pending. Paid and external-network tests were disabled for the above runs |

## Application acceptance checks on 2026-12-04

| Check | Result |
| --- | --- |
| Local Compose and author bundle | A process-only placeholder rendered through Compose. The worker settings resolved to GPT-6 Luna over Responses and selected one key for generation and embeddings. Validation of the configured read-only author bundle passed |
| Deployment checks | 25 passed with Python UTF-8 mode |
| .NET API and delivery | 28 passed against disposable PostgreSQL and RabbitMQ. Coverage included outbox delivery, broker outage recovery, cancellation, late completion rejection, content removal masking, SignalR, SSE and credential lifetime |
| Browser acceptance | Eight Chrome fixture scenarios passed on Next.js `16.4.6`, including reconnect, lost terminal events and provisional terminal recovery |
| Frontend checks | 283 Vitest cases passed with one worker. Lint exited 0 with 20 warnings. The production Next.js `16.4.6` build completed with TypeScript checking enabled |
| Frontend dependency gate | The `16.4.1` build stopped with a security update notice. Next.js and its ESLint configuration were pinned to `16.4.6` and the lock integrity matched the official npm metadata. The runtime high-severity audit gate passed with three remaining moderate findings in the DOMPurify and typography dependency chains |
| Live OpenAI and full service | Pending on an authorized OpenAI project key and live test opt-in |

The frontend patch includes the fixes described in the
[November 2026 Next.js security release](https://nextjs.org/blog/november-2026-security-release).
The browser and .NET results cover their separate fixture and real-infrastructure paths.

The DOMPurify finding remains dependency-maintenance work. The agent answer
path renders React Markdown. The separate Mermaid renderer delivers SVG image
data from an opaque iframe and serves a bundle containing DOMPurify 3.4.12.
The lock resolves a separate copy at 3.4.17. Both versions should be tracked
against the [DOMPurify advisory](https://github.com/advisories/GHSA-qm7q-q8h9-jg8q).

## Live OpenAI smoke on 2026-12-04

The opt-in GPT-6 Luna smoke test passed against the official Responses endpoint
with the supplied project credential. One generation request returned the
expected answer, the Luna model family and provider-reported input and output
token usage. The embedding, semantic quality and HTTPS full-service gates
require their separate acceptance evidence.

## Media migration and security verification on 2026-12-04

The API now uses Magick.NET Q16 for image processing and a constrained FFmpeg
8.1.4 executable for APNG decoding and the bounded static PNG fallback. The API
image includes the FFmpeg source archive, LGPL notice and build recipe.

| Check | Result |
| --- | --- |
| Media compatibility | 108 tests passed on Windows and 108 passed on Linux amd64 with the bundled FFmpeg build. Coverage includes original PNG16 channel precision and alpha, GIF/WebP/APNG animation, thumbnails and cancellation |
| Media resource checks | Six isolated Linux cases completed within a 384 MiB container limit. These included exact-cap PNG16, near-cap GIF/APNG and a 10-image batch under the 20 MiB HTTP envelope. No cgroup memory-limit or OOM events occurred |
| .NET brokerless CI subset | 477 passed, including the media suite |
| Worker brokerless CI subset | 1,113 passed and 75 skipped with paid and network opt-ins disabled |
| Frontend | 283 tests passed. ESLint exited 0 with errors-only output. The AMD64 production image built and passed standalone homepage and Mermaid route checks |
| Deployment configuration | 31 tests passed |
| Dependency advisories | .NET with transitive dependencies, 74 Python lock entries and the production npm lock reported zero known advisories. The npm lock resolves DOMPurify 3.5.0. The Mermaid vendor bundle is a separate dependency artifact |
| Upload security review | Codex Security Standard completed a scoped source review with zero reported findings in the upload pipeline |
| Container and secret checks | Trivy found no HIGH or CRITICAL vulnerabilities and no secret matches in the three local AMD64 application images. A separate secret scan of the reviewed source also returned zero matches |
