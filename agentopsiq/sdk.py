"""Minimal synchronous instrumentation SDK. Explicit metadata only; never captures function arguments."""
import contextvars,uuid,time
from contextlib import contextmanager
import httpx
PARENT=contextvars.ContextVar('agentops_parent',default=None)
class Client:
    def __init__(self,url,token,service,timeout=5):
        self.http=httpx.Client(base_url=url.rstrip('/'),headers={'Authorization':'Bearer '+token},timeout=timeout,follow_redirects=False,trust_env=False)
        self.service=service
    def close(self):self.http.close()
    def post(self,path,data):
        r=self.http.post(path,json=data);r.raise_for_status();return r.json()
    def start(self,agent,revision,classification='synthetic'):
        return self.post('/v1/runs',{'agent':agent,'revision':revision,'classification':classification,'mode':'external'})['id']
    def finish(self,run_id,status='succeeded'):return self.post(f'/v1/runs/{run_id}/finish',{'status':status})
    @staticmethod
    def traceparent(run_id,span_id):
        return f'00-{run_id}-{span_id}-01'
    @staticmethod
    def parse_traceparent(header):
        import re
        if not re.fullmatch(r'00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}',header):raise ValueError('Invalid traceparent')
        _,trace,parent,_=header.split('-')
        if int(trace,16)==0 or int(parent,16)==0:raise ValueError('Invalid IDs')
        return trace,parent
    @contextmanager
    def span(self,run_id,name,kind='task',parent_id=None,attempt=1,decision=None):
        prior=PARENT.get();parent_id=parent_id or (prior[1] if prior and prior[0]==run_id else None)
        span_id=uuid.uuid4().hex[:16];token=PARENT.set((run_id,span_id));start=time.time()
        span={'span_id':span_id,'parent_id':parent_id,'name':name,'service':self.service,'kind':kind,'started':start,'attempt':attempt,'decision':decision,'status':'ok'}
        original=None
        try:
            yield span
        except BaseException as exc:
            original=exc;span['status']='error';span['error_code']='OPERATION_FAILED';raise
        finally:
            PARENT.reset(token);span['ended']=max(start,time.time())
            # Only allowlisted fields. If posting fails it is explicit (not silent data loss).
            allowed={'span_id','parent_id','name','service','kind','started','ended','status','attempt','error_code','input_tokens','output_tokens','cost_usd','decision'}
            try:self.post(f'/v1/runs/{run_id}/spans',{k:v for k,v in span.items() if k in allowed})
            except Exception:
                if original is None:raise
                original.add_note('AgentOpsIQ span delivery failed')
