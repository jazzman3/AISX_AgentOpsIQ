import sqlite3,json,time,uuid,math
from contextlib import contextmanager
from pathlib import Path
from fastapi import HTTPException
from .models import Span
def uid():return uuid.uuid4().hex
def sid():return uuid.uuid4().hex[:16]
def now():return time.time()
def dump(x):return json.dumps(x,sort_keys=True,separators=(',',':'))
STEPS=('plan','retrieve','generate','validate')
class Store:
    def __init__(self,path):
        self.path=path;Path(path).parent.mkdir(parents=True,exist_ok=True)
        with self.tx() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,tenant TEXT NOT NULL,agent TEXT,revision TEXT,classification TEXT,mode TEXT,scenario TEXT,status TEXT,step INTEGER DEFAULT 0,attempt INTEGER DEFAULT 0,max_attempts INTEGER,next_at REAL,created REAL,finished REAL,parent_run TEXT,root_span TEXT);
            CREATE INDEX IF NOT EXISTS run_tenant_time ON runs(tenant,created DESC);
            CREATE INDEX IF NOT EXISTS run_queue ON runs(mode,status,next_at);
            CREATE TABLE IF NOT EXISTS spans(run_id TEXT,span_id TEXT,parent_id TEXT,payload TEXT,PRIMARY KEY(run_id,span_id),FOREIGN KEY(run_id) REFERENCES runs(id));
            CREATE TABLE IF NOT EXISTS checkpoints(run_id TEXT,step INTEGER,state TEXT,created REAL,PRIMARY KEY(run_id,step),FOREIGN KEY(run_id) REFERENCES runs(id));
            CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,tenant TEXT,actor TEXT,action TEXT,target TEXT,reason TEXT,created REAL);
            CREATE TABLE IF NOT EXISTS slos(tenant TEXT,agent TEXT,policy TEXT,PRIMARY KEY(tenant,agent));
            CREATE TABLE IF NOT EXISTS alerts(id TEXT PRIMARY KEY,tenant TEXT,agent TEXT,kind TEXT,status TEXT,opened REAL,closed REAL,acked REAL,actor TEXT);
            CREATE INDEX IF NOT EXISTS alert_lookup ON alerts(tenant,agent,kind,status);
            ''')
    @contextmanager
    def tx(self,write=True):
        c=sqlite3.connect(self.path,timeout=5,isolation_level=None);c.row_factory=sqlite3.Row
        try:
            c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA busy_timeout=5000')
            c.execute('PRAGMA journal_mode=WAL')
            c.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield c
            c.commit()
        except BaseException:c.rollback();raise
        finally:c.close()
    def find(self,c,tenant,id):
        row=c.execute('SELECT * FROM runs WHERE tenant=? AND id=?',(tenant,id)).fetchone()
        if not row:raise HTTPException(404,'Run not found')
        return dict(row)
    def audit(self,c,ident,action,target,reason=''):
        c.execute('INSERT INTO audit(tenant,actor,action,target,reason,created) VALUES(?,?,?,?,?,?)',(ident.tenant,ident.actor,action,target,reason,now()))
    def create(self,ident,r,parent=None,c=None):
        if c is None:
            with self.tx() as conn:return self.create(ident,r,parent,conn)
        rid=uid();t=now();root=sid() if r.mode=='demo' else None
        c.execute('INSERT INTO runs(id,tenant,agent,revision,classification,mode,scenario,status,max_attempts,next_at,created,parent_run,root_span) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(rid,ident.tenant,r.agent,r.revision,r.classification,r.mode,r.scenario,'queued' if r.mode=='demo' else 'running',r.max_attempts,t,t,parent,root))
        self.audit(c,ident,'start' if parent is None else 'replay',rid,parent or '')
        return self.find(c,ident.tenant,rid)
    def list(self,tenant,limit):
        with self.tx(False) as c:return [dict(r) for r in c.execute('SELECT * FROM runs WHERE tenant=? ORDER BY created DESC LIMIT ?',(tenant,limit))]
    def detail(self,tenant,id):
        with self.tx(False) as c:
            r=self.find(c,tenant,id)
            r['spans']=[json.loads(x['payload']) for x in c.execute('SELECT payload FROM spans WHERE run_id=?',(id,))]
            r['spans'].sort(key=lambda x:(x['started'],x['span_id']))
            r['checkpoints']=[{'step':x['step'],'state':json.loads(x['state']),'created':x['created']} for x in c.execute('SELECT * FROM checkpoints WHERE run_id=? ORDER BY step',(id,))]
            r['usage']=self.usage(r['spans']);return r
    @staticmethod
    def usage(spans):
        llm=[s for s in spans if s['kind']=='llm']
        return {'input_tokens':sum(s['input_tokens'] or 0 for s in llm),'output_tokens':sum(s['output_tokens'] or 0 for s in llm),'known_cost_usd':round(sum(s['cost_usd'] or 0 for s in llm),8),'unknown_usage_spans':sum(s['input_tokens'] is None or s['output_tokens'] is None for s in llm),'unknown_cost_spans':sum(s['cost_usd'] is None for s in llm)}
    def putspan(self,c,rid,s):
        c.execute('INSERT INTO spans VALUES(?,?,?,?)',(rid,s.span_id,s.parent_id,dump(s.model_dump())))
    def ingest(self,ident,id,s):
        with self.tx() as c:
            r=self.find(c,ident.tenant,id)
            if r['mode']!='external':raise HTTPException(409,'External spans only')
            old=c.execute('SELECT payload FROM spans WHERE run_id=? AND span_id=?',(id,s.span_id)).fetchone()
            if old:
                if old['payload']==dump(s.model_dump()):return {'duplicate':True}
                raise HTTPException(409,'Span ID conflict')
            if r['status']!='running':raise HTTPException(409,'Run is terminal')
            rows=c.execute('SELECT span_id,parent_id FROM spans WHERE run_id=?',(id,)).fetchall()
            if len(rows)>=1000:raise HTTPException(413,'Span limit per run')
            parents={x['span_id']:x['parent_id'] for x in rows};parents[s.span_id]=s.parent_id
            seen={s.span_id};p=s.parent_id
            while p:
                if p in seen:raise HTTPException(422,'Parent cycle')
                seen.add(p);p=parents.get(p)
            self.putspan(c,id,s);return {'duplicate':False}
    def finish(self,ident,id,status):
        with self.tx() as c:
            r=self.find(c,ident.tenant,id)
            if r['mode']!='external':raise HTTPException(409,'External runs only')
            if r['status']==status:return r
            if r['status']!='running':raise HTTPException(409,'Run already terminal')
            rows=c.execute('SELECT span_id,parent_id FROM spans WHERE run_id=?',(id,)).fetchall();ids={x['span_id'] for x in rows}
            if not rows or any(x['parent_id'] and x['parent_id'] not in ids for x in rows):raise HTTPException(422,'Empty trace or unresolved parent')
            c.execute('UPDATE runs SET status=?,finished=? WHERE id=?',(status,now(),id));self.audit(c,ident,'finish',id,status)
            return self.find(c,ident.tenant,id)
    def tick(self,tenant=None):
        # Pure built-in fixture step; all writes atomic. No external side effects.
        with self.tx() as c:
            query="SELECT * FROM runs WHERE mode='demo' AND status IN ('queued','waiting') AND next_at<=?"
            params=[now()]
            if tenant is not None:query+=' AND tenant=?';params.append(tenant)
            r=c.execute(query+' ORDER BY next_at,created LIMIT 1',params).fetchone()
            if not r:return None
            r=dict(r);step=r['step'];attempt=r['attempt']+1;t=now();name=STEPS[step]
            fail=name=='retrieve' and (r['scenario']=='permanent' or r['scenario']=='transient' and attempt==1)
            # Retry only transient fixture; permanent failures are never automatically retried.
            kind={'plan':'decision','retrieve':'tool','generate':'llm','validate':'task'}[name]
            span=Span(span_id=sid(),parent_id=r['root_span'],name=name,service='demo-agent',kind=kind,started=t,ended=now(),status='error' if fail else 'ok',attempt=attempt,error_code=('TRANSIENT' if r['scenario']=='transient' else 'PERMANENT') if fail else None,decision='retrieve_then_generate' if name=='plan' else None,input_tokens=120 if kind=='llm' else None,output_tokens=35 if kind=='llm' else None,cost_usd=.00022 if kind=='llm' else None)
            self.putspan(c,r['id'],span)
            if fail:
                retry=r['scenario']=='transient' and attempt<r['max_attempts']
                c.execute('UPDATE runs SET status=?,attempt=?,next_at=?,finished=? WHERE id=?',('waiting' if retry else 'failed',attempt,t+min(2**(attempt-1)*.1,2) if retry else t,None if retry else t,r['id']))
                if not retry:self.root(c,r,'error',t)
            else:
                c.execute('INSERT INTO checkpoints VALUES(?,?,?,?)',(r['id'],step+1,dump({'completed_step':name,'next_step':STEPS[step+1] if step+1<len(STEPS) else None,'fixture':True}),t))
                done=step+1==len(STEPS)
                c.execute('UPDATE runs SET step=?,attempt=0,status=?,next_at=?,finished=? WHERE id=?',(step+1,'succeeded' if done else 'queued',t,t if done else None,r['id']))
                if done:self.root(c,r,'ok',t)
            return self.find(c,r['tenant'],r['id'])
    def root(self,c,r,status,t):
        self.putspan(c,r['id'],Span(span_id=r['root_span'],name='workflow',service='demo-agent',kind='workflow',started=r['created'],ended=t,status=status,error_code='WORKFLOW_FAILED' if status=='error' else None))
    def retry(self,ident,id,reason):
        # Recover from saved checkpoint into NEW child run. Original evidence immutable.
        from .models import Start
        with self.tx() as c:
            r=self.find(c,ident.tenant,id)
            if r['mode']!='demo' or r['status']!='failed':raise HTTPException(409,'Only failed fixture runs can recover')
            if c.execute('SELECT 1 FROM runs WHERE parent_run=? AND tenant=?',(id,ident.tenant)).fetchone():raise HTTPException(409,'Recovery/replay child already exists')
            new=self.create(ident,Start(agent=r['agent'],revision=r['revision'],classification=r['classification'],mode='demo',scenario='success',max_attempts=r['max_attempts']),id,c)
            c.execute('UPDATE runs SET step=? WHERE id=?',(r['step'],new['id']))
            c.execute('INSERT INTO checkpoints SELECT ?,step,state,created FROM checkpoints WHERE run_id=?',(new['id'],id))
            self.audit(c,ident,'recover',new['id'],reason);return self.find(c,ident.tenant,new['id'])
    def replay(self,ident,id,reason):
        from .models import Start
        with self.tx() as c:
            r=self.find(c,ident.tenant,id)
            if r['mode']!='demo' or r['status']!='failed':raise HTTPException(409,'Only failed fixture runs can replay')
            if c.execute('SELECT 1 FROM runs WHERE parent_run=? AND tenant=?',(id,ident.tenant)).fetchone():raise HTTPException(409,'Recovery/replay child already exists')
            child=self.create(ident,Start(agent=r['agent'],revision=r['revision'],classification=r['classification'],mode='demo',scenario=r['scenario'],max_attempts=r['max_attempts']),id,c)
            self.audit(c,ident,'replay_reason',child['id'],reason);return child
    def summary(self,tenant,window,agent=None,c=None,include_usage=True):
        if c is None:
            with self.tx(False) as conn:return self.summary(tenant,window,agent,conn,include_usage)
        sql="SELECT * FROM runs WHERE tenant=? AND finished>=? AND status IN ('succeeded','failed')"
        params=[tenant,now()-window]
        if agent:sql+=' AND agent=?';params.append(agent)
        rows=c.execute(sql+' ORDER BY finished DESC LIMIT 10001',params).fetchall()
        truncated=len(rows)>10000;rows=rows[:10000]
        lat=sorted(max(0,(r['finished']-r['created'])*1000) for r in rows);success=sum(r['status']=='succeeded' for r in rows)
        # Join bounded terminal runs, aggregate usage without retaining span content.
        total={'input_tokens':0,'output_tokens':0,'known_cost_usd':0.,'unknown_usage_spans':0,'unknown_cost_spans':0};errors=0;attempts=0
        for r in rows if include_usage else []:
            spans=[json.loads(x['payload']) for x in c.execute('SELECT payload FROM spans WHERE run_id=?',(r['id'],))]
            for k,v in self.usage(spans).items():total[k]+=v
            errors+=sum(s['status']=='error' for s in spans);attempts+=sum(s['attempt']>1 for s in spans)
        total['known_cost_usd']=round(total['known_cost_usd'],8)
        return {'window_seconds':window,'completed':len(rows),'succeeded':success,'failed':len(rows)-success,'success_rate':success/len(rows) if rows else None,'p95_ms':round(lat[math.ceil(.95*len(lat))-1],2) if lat else None,'error_spans':errors,'retry_attempt_spans':attempts,'truncated':truncated,**total}
    def set_slo(self,ident,s):
        with self.tx() as c:
            if not c.execute('SELECT 1 FROM slos WHERE tenant=? AND agent=?',(ident.tenant,s.agent)).fetchone():
                if c.execute('SELECT count(*) FROM slos WHERE tenant=?',(ident.tenant,)).fetchone()[0]>=20:raise HTTPException(429,'SLO policy limit')
            c.execute('INSERT INTO slos VALUES(?,?,?) ON CONFLICT(tenant,agent) DO UPDATE SET policy=excluded.policy',(ident.tenant,s.agent,dump(s.model_dump())))
            self.audit(c,ident,'slo_set',s.agent);return s.model_dump()
    def evaluate(self,tenant):
        with self.tx() as c:
            result=[]
            for x in c.execute('SELECT policy FROM slos WHERE tenant=?',(tenant,)).fetchall():
                p=json.loads(x['policy']);m=self.summary(tenant,p['window_seconds'],p['agent'],c,False)
                enough=m['completed']>=p['min_samples'] and not m['truncated']
                burning={'availability':enough and m['success_rate']<p['success_target'],'latency':enough and m['p95_ms']>p['p95_ms']}
                for kind,breach in burning.items():
                    alert=c.execute("SELECT * FROM alerts WHERE tenant=? AND agent=? AND kind=? AND status='open'",(tenant,p['agent'],kind)).fetchone()
                    if breach and not alert:c.execute('INSERT INTO alerts(id,tenant,agent,kind,status,opened) VALUES(?,?,?,?,?,?)',(uid(),tenant,p['agent'],kind,'open',now()))
                    elif enough and not breach and alert:c.execute("UPDATE alerts SET status='resolved',closed=? WHERE id=?",(now(),alert['id']))
                budget=(1-p['success_target'])*m['completed']
                m={k:v for k,v in m.items() if k in ('window_seconds','completed','succeeded','failed','success_rate','p95_ms','truncated')}
                result.append({'policy':p,'observed':m,'state':'breach' if any(burning.values()) else 'healthy' if enough else 'insufficient_data','error_budget_consumed':round(m['failed']/budget,4) if enough and budget>0 else None})
            return result
    def alerts(self,tenant):
        with self.tx(False) as c:return [dict(x) for x in c.execute('SELECT * FROM alerts WHERE tenant=? ORDER BY opened DESC LIMIT 200',(tenant,))]
    def open_count(self,tenant):
        with self.tx(False) as c:return c.execute("SELECT count(*) FROM alerts WHERE tenant=? AND status='open'",(tenant,)).fetchone()[0]
    def ack(self,ident,id,reason):
        with self.tx() as c:
            r=c.execute('SELECT * FROM alerts WHERE tenant=? AND id=?',(ident.tenant,id)).fetchone()
            if not r:raise HTTPException(404,'Alert not found')
            if r['status']!='open' or r['acked'] is not None:raise HTTPException(409,'Alert not open or already acknowledged')
            c.execute('UPDATE alerts SET acked=?,actor=? WHERE id=?',(now(),ident.actor,id));self.audit(c,ident,'ack',id,reason)
            return dict(c.execute('SELECT * FROM alerts WHERE id=?',(id,)).fetchone())
    def audit_list(self,tenant):
        with self.tx(False) as c:return [dict(x) for x in c.execute('SELECT * FROM audit WHERE tenant=? ORDER BY id DESC LIMIT 200',(tenant,))]
