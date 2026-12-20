import unittest,tempfile,time,os
from pathlib import Path
from fastapi.testclient import TestClient
from agentopsiq.api import create_app
from agentopsiq.models import Identity
from agentopsiq.sdk import Client
A='a'*40;B='b'*40;R='r'*40;I='i'*40
def header(t):return {'Authorization':'Bearer '+t}
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=str(Path(self.tmp.name)/'ops.db');self.tokens={A:Identity(tenant='a',actor='operator',role='operator'),B:Identity(tenant='b',actor='other',role='operator'),R:Identity(tenant='a',actor='reader',role='reader'),I:Identity(tenant='a',actor='ingest',role='ingest')}
        self.app=create_app(self.db,self.tokens,worker=False);self.store=self.app.state.store;self.c=TestClient(self.app)
    def tearDown(self):self.c.close();self.tmp.cleanup()
    def post(self,path,data,t=A):return self.c.post(path,json=data,headers=header(t))
    def get(self,path,t=A):return self.c.get(path,headers=header(t))
    def start(self,mode='demo',scenario='success',t=A,**kw):return self.post('/v1/runs',{'agent':'agent','revision':'v1','classification':'synthetic','mode':mode,'scenario':scenario,**kw},t)
    def complete(self,rid):
        for _ in range(30):
            r=self.store.detail('a',rid)
            if r['status'] in ('succeeded','failed'):return r
            self.store.tick()
            if r['status']=='waiting':time.sleep(.11)
        self.fail('Run not terminal')
    def span(self,rid,id='1'*16,parent=None,**kw):
        return self.post('/v1/runs/'+rid+'/spans',{'span_id':id,'parent_id':parent,'name':'retrieve','service':'svc','kind':'tool','started':10,'ended':11,'status':'ok',**kw},I)
    def test_auth(self):self.assertEqual(self.c.get('/v1/runs').status_code,401)
    def test_ready_static_schema(self):
        self.assertEqual(self.c.get('/ready').status_code,200);self.assertEqual(self.c.get('/').status_code,200);self.assertEqual(self.get('/v1/schema').status_code,200)
    def test_roles(self):
        self.assertEqual(self.start(t=R).status_code,403);self.assertEqual(self.start(t=I).status_code,403);self.assertEqual(self.get('/v1/runs',I).status_code,403)
    def test_tenant_scope(self):
        r=self.start().json();self.assertEqual(self.get('/v1/runs/'+r['id'],B).status_code,404);self.assertEqual(self.get('/v1/runs',B).json(),[])
    def test_success(self):
        r=self.complete(self.start().json()['id']);self.assertEqual(r['status'],'succeeded');self.assertEqual(len(r['spans']),5);self.assertEqual(len(r['checkpoints']),4);self.assertEqual(r['usage']['output_tokens'],35)
    def test_retry(self):
        r=self.complete(self.start(scenario='transient').json()['id']);self.assertEqual(r['status'],'succeeded');self.assertEqual(len([s for s in r['spans'] if s['status']=='error']),1);self.assertTrue(any(s['attempt']==2 for s in r['spans']))
    def test_exhaustion(self):
        r=self.complete(self.start(scenario='transient',max_attempts=1).json()['id']);self.assertEqual(r['status'],'failed');self.assertEqual(r['step'],1)
    def test_permanent_no_retry(self):
        r=self.complete(self.start(scenario='permanent').json()['id']);self.assertEqual(r['status'],'failed');self.assertEqual(r['attempt'],1);self.assertEqual(len(r['checkpoints']),1)
    def test_recover(self):
        r=self.complete(self.start(scenario='permanent').json()['id']);c=self.post('/v1/runs/'+r['id']+'/recover',{'reason':'fixed'}).json();self.assertEqual(c['step'],1);self.assertEqual(c['parent_run'],r['id']);out=self.complete(c['id']);self.assertEqual(out['status'],'succeeded');self.assertEqual(len(out['checkpoints']),4);self.assertEqual(self.store.detail('a',r['id'])['status'],'failed');self.assertEqual(self.post('/v1/runs/'+r['id']+'/recover',{'reason':'again'}).status_code,409)
    def test_replay(self):
        r=self.complete(self.start(scenario='permanent').json()['id']);c=self.post('/v1/runs/'+r['id']+'/replay',{'reason':'reproduce'}).json();self.assertEqual(c['step'],0);self.assertEqual(self.complete(c['id'])['status'],'failed')
    def test_no_external_recover(self):
        rid=self.start(mode='external',t=I).json()['id'];self.span(rid);self.post('/v1/runs/'+rid+'/finish',{'status':'failed'},I)
        self.assertEqual(self.post('/v1/runs/'+rid+'/replay',{'reason':'denied'}).status_code,409)
    def test_restart(self):
        r=self.start().json();self.store.tick();self.store=create_app(self.db,self.tokens,worker=False).state.store;self.assertEqual(self.complete(r['id'])['status'],'succeeded')
    def test_span_idempotency(self):
        rid=self.start(mode='external',t=I).json()['id'];self.assertEqual(self.span(rid).json(),{'duplicate':False});self.assertEqual(self.span(rid).json(),{'duplicate':True});self.assertEqual(self.span(rid,name='different').status_code,409)
    def test_out_of_order_parent(self):
        rid=self.start(mode='external',t=I).json()['id'];self.assertEqual(self.span(rid,parent='2'*16).status_code,200);self.assertEqual(self.post('/v1/runs/'+rid+'/finish',{'status':'succeeded'},I).status_code,422);self.assertEqual(self.span(rid,id='2'*16).status_code,200);self.assertEqual(self.post('/v1/runs/'+rid+'/finish',{'status':'succeeded'},I).status_code,200)
    def test_cycle(self):
        rid=self.start(mode='external',t=I).json()['id'];self.span(rid,parent='2'*16);self.assertEqual(self.span(rid,id='2'*16,parent='1'*16).status_code,422)
    def test_terminal_immutable(self):
        rid=self.start(mode='external',t=I).json()['id'];self.span(rid);self.post('/v1/runs/'+rid+'/finish',{'status':'succeeded'},I);self.assertEqual(self.span(rid,id='2'*16).status_code,409);self.assertEqual(self.post('/v1/runs/'+rid+'/finish',{'status':'failed'},I).status_code,409)
    def test_usage_unknown(self):
        rid=self.start(mode='external',t=I).json()['id'];self.span(rid,kind='llm');self.assertEqual(self.get('/v1/runs/'+rid).json()['usage']['unknown_cost_spans'],1)
    def test_usage_only_llm(self):
        rid=self.start(mode='external',t=I).json()['id'];self.assertEqual(self.span(rid,cost_usd=.1).status_code,422)
    def test_external_cost(self):
        rid=self.start(mode='external',t=I).json()['id'];self.span(rid,kind='llm',input_tokens=12,output_tokens=3,cost_usd=.0001);self.post('/v1/runs/'+rid+'/finish',{'status':'succeeded'},I);self.assertAlmostEqual(self.get('/v1/summary').json()['known_cost_usd'],.0001)
    def test_body_cap(self):self.assertEqual(self.c.post('/v1/runs',content=b'x'*70000,headers=header(A)).status_code,413)
    def test_slo_insufficient(self):
        self.c.put('/v1/slo',json={'agent':'agent','min_samples':2},headers=header(A));self.assertEqual(self.get('/v1/slo').json()[0]['state'],'insufficient_data')
    def test_slo_breach_ack_resolve(self):
        self.complete(self.start(scenario='permanent').json()['id']);self.complete(self.start().json()['id'])
        self.c.put('/v1/slo',json={'agent':'agent','min_samples':2,'success_target':.99,'p95_ms':100000},headers=header(A));s=self.get('/v1/slo').json()[0];self.assertEqual(s['state'],'breach');alerts=self.get('/v1/alerts').json();self.assertEqual(len(alerts),1);self.get('/v1/slo');self.assertEqual(len(self.get('/v1/alerts').json()),1)
        aid=alerts[0]['id'];self.assertEqual(self.post('/v1/alerts/'+aid+'/ack',{'reason':'seen'},R).status_code,403);self.assertEqual(self.post('/v1/alerts/'+aid+'/ack',{'reason':'seen'}).status_code,200);self.assertEqual(self.get('/v1/alerts').json()[0]['status'],'open')
        self.c.put('/v1/slo',json={'agent':'agent','min_samples':2,'success_target':.5,'p95_ms':100000},headers=header(A));self.assertEqual(self.get('/v1/slo').json()[0]['state'],'healthy');self.assertEqual(self.get('/v1/alerts').json()[0]['status'],'resolved')
    def test_metrics(self):
        self.complete(self.start().json()['id']);self.assertIn('agentopsiq_completed_runs_1h 1',self.get('/metrics').text);self.assertIn('agentopsiq_completed_runs_1h 0',self.get('/metrics',B).text)
    def test_traceparent(self):
        run='a'*32;span='b'*16;self.assertEqual(Client.parse_traceparent(Client.traceparent(run,span)),(run,span))
        with self.assertRaises(ValueError):Client.parse_traceparent('bad')
    def test_audit(self):
        self.start();self.assertEqual(self.get('/v1/audit').json()[0]['action'],'start');self.assertEqual(self.get('/v1/audit',R).status_code,403)
if __name__=='__main__':unittest.main()
