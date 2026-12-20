"""Optional Temporal activity/workflow example; separate Temporal server required.
No external side effects. Temporal owns workflow history and retry; AgentOpsIQ receives a trace
after the client observes completion. Never retry a non-idempotent effect without a key.
"""
import asyncio,os
from datetime import timedelta
from temporalio import activity,workflow
from temporalio.common import RetryPolicy
from temporalio.client import Client as TemporalClient
from temporalio.worker import Worker
with workflow.unsafe.imports_passed_through():
    from agentopsiq.sdk import Client
@activity.defn
async def fixture_tool(run_id:str)->str:
    return 'synthetic_result'
@workflow.defn
class AgentWorkflow:
    @workflow.run
    async def run(self,run_id:str)->str:
        return await workflow.execute_activity(fixture_tool,run_id,start_to_close_timeout=timedelta(seconds=10),retry_policy=RetryPolicy(initial_interval=timedelta(seconds=1),maximum_attempts=3))
async def main():
    temporal=await TemporalClient.connect(os.getenv('TEMPORAL_ADDRESS','localhost:7233'))
    sdk=Client(os.getenv('AGENTOPSIQ_URL','http://127.0.0.1:8000'),os.environ['AGENTOPSIQ_API_TOKEN'],'temporal-client')
    run=await asyncio.to_thread(sdk.start,'temporal-example','v1')
    async with Worker(temporal,task_queue='agentopsiq-demo',workflows=[AgentWorkflow],activities=[fixture_tool]):
        try:
            # Span covers client-observed workflow invocation, not Temporal internal activity attempts.
            with sdk.span(run,'temporal_workflow','workflow'):
                await temporal.execute_workflow(AgentWorkflow.run,run,id=run,task_queue='agentopsiq-demo')
            await asyncio.to_thread(sdk.finish,run)
        except Exception:
            await asyncio.to_thread(sdk.finish,run,'failed');raise
        finally:sdk.close()
if __name__=='__main__':asyncio.run(main())
