# AISX AgentOpsIQ v1.0.0
Enterprise-oriented agent observability and reliability platform. Working single-node
reference with distributed trace ingestion, trace explorer, durable synthetic workflow
checkpoints, bounded retry, failure replay/recovery lineage, usage/cost, SLO alerts,
authenticated Prometheus exposition and a dashboard. It does not remotely control real
agents or execute arbitrary tools. External applications own their effects and recovery.

## Local Windows / VS Code
Extract AISX_AgentOpsIQ, open root, Python 3.11/3.12 recommended.
    python -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install ".[dev]"
    python -m pytest -q
    $token = python -c "import secrets; print(secrets.token_urlsafe(32))"
    $env:AGENTOPSIQ_TOKENS = (@{$token=@{tenant='demo';actor='roman';role='operator'}} | ConvertTo-Json -Depth 4 -Compress)
    $env:AGENTOPSIQ_API_TOKEN = $token
    python -m agentopsiq
Visit http://127.0.0.1:8000. Connect with token (privately retrieve from shell).
Create fixture success/transient/permanent, refresh and inspect traces/checkpoints.
After a permanent failure choose either recover or replay (one child per failed run).
Set SLO for demo-agent with minimum samples 3. Operator reasons are codes, not raw data.
From another activated terminal with same client token:
    python -m scripts.demo
This creates an external synthetic trace across two service clients and three fixtures,
recovers failure, configures SLO, and prints evidence. Repeat runs create new records.
## Linux/macOS
    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install ".[dev]"
    export AGENTOPSIQ_API_TOKEN=$(python -c 'import secrets; print(secrets.token_urlsafe(32))')
    export AGENTOPSIQ_TOKENS=$(python -c 'import os,json; print(json.dumps({os.environ["AGENTOPSIQ_API_TOKEN"]:{"tenant":"demo","actor":"roman","role":"operator"}}))')
    python -m agentopsiq
Use python -m unittest discover -s tests -v when pytest unavailable.
## API
All /v1 and /metrics routes require bearer authentication. GET /health, /ready public;
readiness checks DB, not worker or external dependencies. /v1/schema authenticated.
- GET /v1/me (all), GET /v1/runs?limit=100 and /v1/runs/{id} (operator/reader)
- POST /v1/runs (ingest/operator; operator only demo). Body agent, revision,
  classification public/synthetic, mode external/demo, scenario success/transient/permanent,
  max_attempts 1-5. Returns run id (32 hex). External starts running; fixture queued.
- POST /v1/runs/{id}/spans (ingest/operator; external only; completed spans).
- POST /v1/runs/{id}/finish (ingest/operator; external only), {"status":"succeeded"} or failed.
- POST /v1/runs/{id}/recover or /replay (operator; failed demo only) {"reason":"reviewed"}.
- GET /v1/summary?window_seconds=3600 (operator/reader).
- PUT /v1/slo (operator), GET /v1/slo, /v1/alerts (operator/reader).
- POST /v1/alerts/{id}/ack (operator), {"reason":"reviewed"}; GET /v1/audit (operator).
- GET /metrics (operator/reader) Prometheus text gauges scoped to token tenant.
Role mapping static and local; no public exposure; same tenant ingest actors can modify
external runs; enforce per-agent authorization and SSO before sensitive workloads.
No raw payloads by design: span_id hex16; optional parent_id hex16; name/service/decision/
error_code safe identifiers; kind workflow/decision/tool/llm/checkpoint/task; started/ended
epoch seconds; status ok/error; attempt; optional input/output tokens and cost (LLM only).
Use UTC synchronized clocks. ID idempotency: same payload same span ID returns duplicate;
conflict rejected; children may arrive before parents, finish rejects unresolved parents
and empty trace. Parent cycles rejected. Finish is caller-attested overall outcome.
Limits: 64 KiB write body, 1000 spans per external run, 200 run/alert/audit list, 20 SLO
policies per tenant, 10k latest terminal runs per summary, 60s-24h window. No automatic
retention, rate limit or independent verification. SQLite single node/worker; no HA claim.
## Reliability
Built-in pure fixture workflow plan -> retrieve -> generate -> validate.
Each committed step writes span/checkpoint and next state in one DB transaction; worker polls
~100ms. Transient retrieval fails on first attempt; retry with exponential delay starting
100ms, bounded max_attempts; permanent failure never retried automatically. On DB/process
crash, committed checkpoints persist; uncommitted work rolls back. No non-idempotent effects.
Recover creates child in success scenario with copied completed checkpoints; assumes fixture
fault removed; resumes at failed step. Replay creates child from start with original scenario.
Original terminal record remains immutable; one child per failed run. Cost of inherited
prior work belongs to original run; recovered child metrics account only new spans. External
runs are observable only: never automatically replay external side effects; host orchestrator
owns recovery and checkpointing. No cancellation or stale-external-run detector implemented.
## Instrument existing apps
Install this package (editable locally or private wheel). Use separate tenant for test
fixtures; avoid cross-application agent-name collisions. Import agentopsiq.sdk.Client:
    from agentopsiq.sdk import Client
    cli=Client(url, token, "patentiq-retriever")
    run=cli.start("patentiq", "git-sha")
    with cli.span(run,"retrieve","tool") as span:
        # invoke approved read-only operation; no raw data in span fields
        pass
    cli.finish(run)
    cli.close()
For distributed propagation use Client.traceparent(run,span["span_id"]); transmit header
only within trusted service; receiving Client.parse_traceparent(header) yields run and parent.
Do not trust this header for authentication. Wrap operations in spans and set input_tokens,
output_tokens, cost_usd on LLM spans if known. On exception, span records generic error code;
host should finalize failed; telemetry delivery errors are surfaced. No durable SDK buffer;
persist identical span payload for reliable retry or integrate outbox in host.
## SLOs and cost
Terminal run window measured from server start registration to terminal status, includes
queue/delay and failure; not model-only latency. success_rate = succeeded/completed;
p95 nearest rank over all terminal runs. Error budget consumption = failures /
((1-target)*completed), undefined when target=1 or insufficient sample. Minimum sample
guard, truncated window -> insufficient. SLO evaluation on read and background (~10s,
plus processing); open alerts deduplicated by tenant/agent/kind; ack does not resolve;
resolve only healthy with adequate sample. No samples does not auto-resolve. Alerts
are local records; use Prometheus rules for firing state and configure separate Alertmanager
for notifications. Fixture usage/cost values are synthetic; external supplied data not
independently measured. Unknown cost/tokens counted; known totals omit unknown. Budget
is based on completed runs including retries/recovery children; no billing oracle.
## Optional integrations (not installed/executed in build)
Separate isolated env and lock approved exact versions after compatibility checks.
- pip install ".[langgraph]"; python -m agentopsiq.integrations.langgraph_example.
  Real SQLite LangGraph checkpoint example with thread_id run; synthetic nodes. Host graph
  owns resume, use durable checkpointer and idempotent effects. Do not use sample for real data.
- pip install ".[temporal]"; start approved Temporal dev/test server (e.g. temporal server
  start-dev), set TEMPORAL_ADDRESS; python -m agentopsiq.integrations.temporal_example.
  Activity retry in Temporal; client-observed workflow span only, not automatic activity spans.
- pip install ".[otel]"; configure OTEL_EXPORTER_OTLP_TRACES_ENDPOINT full approved HTTP
  /v1/traces URL and auth headers; agentopsiq.integrations.otel.tracer() returns provider,
  tracer; call traced_operation/tracer context and provider.shutdown(). Separate trace sink
  correlation via aisx.run_id; no automatic OTLP-to-AgentOpsIQ ingestion.
- pip install ".[langfuse]"; configure approved LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY,
  LANGFUSE_HOST for compatible installed SDK; emit_generation sends limited metadata/usage.
  No auto-trace ingestion or prompt capture. Verify SDK/server major compatibility.
## Docker / monitoring
    docker compose up --build -d
Create deploy/scrape-token.txt (reader token for tenant, no newline necessary), ensure
Prometheus container can read only this file, configure GF_SECURITY_ADMIN_PASSWORD
through approved secrets. Run:
    docker compose -f compose.yaml -f deploy/compose.monitoring.yaml up --build -d
Prometheus loopback :9090, Grafana loopback :3000, gateway :8000. Provisioned datasource/
dashboard and warning alert rules included. Pins are example release tags; scan and pin
digest, configure Grafana access and Alertmanager separately. Do not expose externally.
Monitoring stack not launched here. For multiple tenants use separate reader and scrape
job; isolate Grafana/Prometheus RBAC; don't scrape unrestricted tenant data centrally.
Docker gateway non-root, read-only root, named SQLite volume. Avoid down -v.
## Production path
Threat model, TLS private ingress, OIDC short-lived workload identity, per-agent authorization,
rate limits and payload controls, retention/DLP, durable ingestion/outbox, managed Postgres,
distributed orchestration and HA, centralized tamper-evident audit and backup/restore,
alert routing, incident escalation and load/chaos/security/accessibility testing. No raw prompt
text stored by API schema; identifier strings still must not contain sensitive data.
Do not conflate AgentOpsIQ with EvalIQ (quality), InferenceIQ (serving) or MLOps model lifecycle.
Integrate via SDK rather than replicate observability dashboard. Existing repositories were
not available through GitHub connector; no source modified or published.
## Evidence
docs/VERIFICATION.md, docs/test_results.txt, examples/live_demo.json, examples/metrics.txt.
25 unittest tests passed; local HTTP demo, compileall, JS syntax. Browser binary absent.
LangGraph, Temporal, OTel, Langfuse, Prometheus, Grafana, Docker and CI not live-tested.
