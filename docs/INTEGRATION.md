# Extend existing AISX projects rather than replace them
Library inventory identified 05-ai-saas-observability.zip and Enterprise_MLOps_LLMOps_Platform.zip.
GitHub list returned zero accessible repositories; no existing code was inspected/modified.
1. Inventory current logging, metrics and trace schema; preserve existing dashboard, registry,
   model training, evaluation and deployment pipelines. Use AgentOpsIQ as agent-specific
   run lineage and reliability service. Pick a new tenant/agent/revision naming standard.
2. Install AgentOpsIQ SDK in a feature branch. Instrument synthetic read-only workflows first.
   Map request IDs to AgentOps run IDs; span ID stable across retry of delivery, different
   for actual retry attempt; pass traceparent across trusted service boundaries.
3. Use provider-reported LLM usage; never send prompts, documents, credentials or raw tool args.
   Set agent revision and classification; align clocks. Start before work, finish after
   delivery/parent reconciliation. Monitor ingestion failures and durable outbox in host.
4. Keep LangGraph/Temporal checkpoint/retry logic in existing owner; use AgentOps telemetry to
   observe. Do not call /recover or /replay on external workflows. Introduce reviewed idempotency
   keys and compensation for side effects, new workflow IDs for business retries.
5. Use existing Prometheus and Grafana rather than launching duplicates: add scoped /metrics
   scrape job and import dashboard, review metric labels, rules and access. Add Langfuse/OTel
   only if no existing instrumented tracer; correlate via run_id without double reporting.
6. Evaluate a test set in EvalIQ, keep InferenceIQ model serving/latency separately. Link trace
   run ID to existing release evidence and notify incident owner.
7. Verify test-case trace completeness, tenant isolation, alert semantics, cost reconciliation,
   and fault recovery before staging; remove redundant instrumentation after evidence review.
