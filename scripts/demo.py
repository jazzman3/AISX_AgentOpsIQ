"""Exercise external distributed trace, fixture workflows, SLO and recovery."""
import os,time,json
import httpx
from agentopsiq.sdk import Client
def main():
    url=os.getenv('AGENTOPSIQ_URL','http://127.0.0.1:8000');token=os.environ['AGENTOPSIQ_API_TOKEN']
    a=Client(url,token,'orchestrator');b=Client(url,token,'retriever')
    run=a.start('PatentIQ','demo-v1')
    with a.span(run,'plan','decision',decision='retrieve_then_answer') as root:
        trace,parent=b.parse_traceparent(a.traceparent(run,root['span_id']))
        with b.span(trace,'retrieve','tool',parent_id=parent):time.sleep(.01)
        with a.span(run,'generate','llm') as s:s.update(input_tokens=120,output_tokens=35,cost_usd=.00022)
    a.finish(run)
    ids=[]
    for scenario in ('success','transient','permanent'):
        ids.append(a.post('/v1/runs',{'agent':'demo-agent','revision':'v1','mode':'demo','classification':'synthetic','scenario':scenario})['id'])
    for _ in range(100):
        runs=[a.http.get('/v1/runs/'+i).json() for i in ids]
        if all(r['status'] in ('succeeded','failed') for r in runs):break
        time.sleep(.1)
    assert [r['status'] for r in runs]==['succeeded','succeeded','failed']
    child=a.post('/v1/runs/'+ids[-1]+'/recover',{'reason':'fixture_fault_removed'})
    for _ in range(100):
        recovered=a.http.get('/v1/runs/'+child['id']).json()
        if recovered['status']=='succeeded':break
        time.sleep(.1)
    assert recovered['status']=='succeeded'
    a.http.put('/v1/slo',json={'agent':'demo-agent','success_target':.99,'min_samples':3,'p95_ms':5000}).raise_for_status()
    report={'external':a.http.get('/v1/runs/'+run).json(),'fixtures':runs,'recovered':recovered,'slo':a.http.get('/v1/slo').json(),'alerts':a.http.get('/v1/alerts').json(),'summary':a.http.get('/v1/summary').json()}
    print(json.dumps(report,indent=2));a.close();b.close()
if __name__=='__main__':main()
