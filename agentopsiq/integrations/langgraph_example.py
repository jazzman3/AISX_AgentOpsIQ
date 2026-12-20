"""Optional LangGraph persisted synthetic workflow; uses a separate SQLite checkpointer.
Use a stable unique thread_id per run. Real tools must be idempotent.
Run python -m agentopsiq.integrations.langgraph_example after installing .[langgraph].
"""
import os
from typing import TypedDict
from agentopsiq.sdk import Client
class State(TypedDict):
    run_id:str
    planned:bool
    retrieved:bool
def main():
    from langgraph.graph import StateGraph,START,END
    from langgraph.checkpoint.sqlite import SqliteSaver
    client=Client(os.getenv('AGENTOPSIQ_URL','http://127.0.0.1:8000'),os.environ['AGENTOPSIQ_API_TOKEN'],'langgraph')
    run=client.start('langgraph-example','v1')
    def plan(s:State):
        with client.span(s['run_id'],'plan','decision',decision='retrieve'):return {'planned':True}
    def retrieve(s:State):
        with client.span(s['run_id'],'retrieve','tool'):return {'retrieved':True}
    graph=StateGraph(State);graph.add_node('plan',plan);graph.add_node('retrieve',retrieve);graph.add_edge(START,'plan');graph.add_edge('plan','retrieve');graph.add_edge('retrieve',END)
    try:
        with SqliteSaver.from_conn_string('langgraph-checkpoints.db') as saver:
            app=graph.compile(checkpointer=saver)
            config={'configurable':{'thread_id':run}}
            app.invoke({'run_id':run,'planned':False,'retrieved':False},config)
        client.finish(run)
    except Exception:
        # Host graph owns recovery. Do not claim an external run can be resumed by AgentOpsIQ.
        try:client.finish(run,'failed')
        except Exception:pass
        raise
    finally:client.close()
if __name__=='__main__':main()
