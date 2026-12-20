"""Optional span-only OTLP export; use approved private collector. No raw prompt/call payloads."""
def tracer():
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    provider=TracerProvider(resource=Resource.create({'service.name':'aisx-agent-worker'}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    # Return provider to caller for shutdown; don't replace a host app's global provider.
    return provider,provider.get_tracer('agentopsiq')
def traced_operation(trace_provider_tracer,name,run_id,operation):
    with trace_provider_tracer.start_as_current_span(name) as span:
        span.set_attribute('aisx.run_id',run_id)
        return operation()
