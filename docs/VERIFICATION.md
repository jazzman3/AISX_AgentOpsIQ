# Verification | December 19, 2026
- 25 standard-library unittest tests passed; Pytest-compatible, pytest not installed.
- Python compilation and Node JavaScript syntax passed.
- Live HTTP demo: one distributed external trace, 3 spans across two services;
  success fixture 5 spans/4 checkpoints; transient fixture 6 spans/4 checkpoints and 1 retry;
  permanent fixture failed with 3 spans/1 checkpoint; child recovered successfully.
- 5 terminal runs, 4 succeeded, 1 failed, 80% success; p95 1102.46 ms of this local
  synthetic demo (includes polling); 480 mock input / 140 output tokens, $0.00088 provided
  synthetic cost, 1 retry span, SLO breach and alert. Not actual LLM usage, real agent
  reliability or benchmark/SLA. See examples/live_demo.json and metrics.txt.
- Test coverage includes tenant scope, role, body cap, exact idempotency, conflict/cycle,
  child before parent, terminal immutability, retry exhaustion, restart checkpoint,
  replay and recovery lineage, external replay denial, cost unknown, SLO sample guard/
  dedup/ack/recovery, authenticated scrape, SDK traceparent and audit.
- No live optional SDKs, Prometheus, Grafana, Docker, GitHub CI, cloud, security/load/chaos
  or accessibility validation; browser assets served and JS checked but Playwright binary
  unavailable. Test result is not certification.
