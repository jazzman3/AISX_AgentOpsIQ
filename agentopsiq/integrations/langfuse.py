"""Optional SDK: separate approved telemetry sink; stores explicit synthetic metadata only."""
def emit_generation(run_id,input_tokens,output_tokens):
    from langfuse import get_client
    client=get_client()
    with client.start_as_current_observation(as_type='generation',name='agent-generation') as obs:
        obs.update(metadata={'aisx_run_id':run_id},usage_details={'input':input_tokens,'output':output_tokens})
    client.flush()
