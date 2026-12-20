import os,json,hmac,asyncio,logging
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI,Request,HTTPException,Depends,Query
from fastapi.responses import JSONResponse,FileResponse,PlainTextResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from .models import Identity,Start,Span,Finish,SLO,Reason
from .store import Store
log=logging.getLogger('agentopsiq')
class BodyLimit:
    def __init__(self,app):self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or scope['method'] not in ('POST','PUT'):return await self.app(scope,receive,send)
        chunks=[];size=0
        while True:
            m=await receive()
            if m['type']=='http.disconnect':return
            chunk=m.get('body',b'');size+=len(chunk)
            if size>65536:return await JSONResponse({'detail':'Request too large'},413)(scope,receive,send)
            chunks.append(chunk)
            if not m.get('more_body'):break
        sent=False
        async def replay():
            nonlocal sent
            if not sent:sent=True;return {'type':'http.request','body':b''.join(chunks),'more_body':False}
            return await receive()
        await self.app(scope,replay,send)
def create_app(db=None,tokens=None,worker=True):
    if db is None:db=os.getenv('AGENTOPSIQ_DB','state/agentops.db')
    if tokens is None:
        raw=json.loads(os.getenv('AGENTOPSIQ_TOKENS','{}'))
        if not raw or any(len(k)<32 for k in raw):raise ValueError('Configure >=32 character bearer tokens')
        tokens={k:Identity.model_validate(v) for k,v in raw.items()}
    store=Store(db);tenants=sorted({v.tenant for v in tokens.values()})
    async def loop():
        n=0
        while True:
            try:
                if worker:await asyncio.to_thread(store.tick)
                if n%100==0:
                    for tenant in tenants:await asyncio.to_thread(store.evaluate,tenant)
            except Exception:log.error('Worker or SLO iteration failed; inspect storage')
            n+=1;await asyncio.sleep(.1)
    @asynccontextmanager
    async def life(app):
        task=asyncio.create_task(loop()) if worker else None
        try:yield
        finally:
            if task:
                task.cancel()
                try:await task
                except asyncio.CancelledError:pass
    app=FastAPI(title='AISX AgentOpsIQ',version='1.0.0',docs_url=None,redoc_url=None,openapi_url=None,lifespan=life)
    app.state.store=store;app.add_middleware(BodyLimit)
    @app.exception_handler(RequestValidationError)
    async def invalid(request,exc):return JSONResponse({'detail':'Schema validation failed'},422)
    @app.middleware('http')
    async def headers(request,call_next):
        response=await call_next(request);response.headers['Cache-Control']='no-store';response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Content-Security-Policy']="default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        return response
    def auth(request:Request):
        a=request.headers.get('authorization','')
        if a.startswith('Bearer '):
            for k,v in tokens.items():
                if hmac.compare_digest(k.encode(),a[7:].encode()):return v
        raise HTTPException(401,'Bearer token required')
    def require(*roles):
        def check(i=Depends(auth)):
            if i.role not in roles:raise HTTPException(403,'Role denied')
            return i
        return check
    @app.get('/health')
    def health():return {'status':'ok'}
    @app.get('/ready')
    def ready():
        try:
            with store.tx(False) as c:c.execute('SELECT 1 FROM runs LIMIT 1')
            return {'status':'ready','scope':'storage'}
        except Exception:raise HTTPException(503,'Storage unavailable')
    @app.get('/v1/me')
    def me(i=Depends(auth)):return i
    @app.get('/v1/schema')
    def schema(i=Depends(auth)):return app.openapi()
    @app.post('/v1/runs')
    def start(r:Start,i=Depends(require('ingest','operator'))):
        if r.mode=='demo' and i.role!='operator':raise HTTPException(403,'Fixture execution requires operator')
        return store.create(i,r)
    @app.get('/v1/runs')
    def runs(limit:int=Query(100,ge=1,le=200),i=Depends(require('reader','operator'))):return store.list(i.tenant,limit)
    @app.get('/v1/runs/{id}')
    def detail(id:str,i=Depends(require('reader','operator'))):return store.detail(i.tenant,id)
    @app.post('/v1/runs/{id}/spans')
    def span(id:str,s:Span,i=Depends(require('ingest','operator'))):return store.ingest(i,id,s)
    @app.post('/v1/runs/{id}/finish')
    def finish(id:str,s:Finish,i=Depends(require('ingest','operator'))):return store.finish(i,id,s.status)
    @app.post('/v1/runs/{id}/recover')
    def recover(id:str,r:Reason,i=Depends(require('operator'))):return store.retry(i,id,r.reason)
    @app.post('/v1/runs/{id}/replay')
    def replay(id:str,r:Reason,i=Depends(require('operator'))):return store.replay(i,id,r.reason)
    @app.get('/v1/summary')
    def summary(window_seconds:int=Query(3600,ge=60,le=86400),i=Depends(require('reader','operator'))):return store.summary(i.tenant,window_seconds)
    @app.put('/v1/slo')
    def set_slo(s:SLO,i=Depends(require('operator'))):return store.set_slo(i,s)
    @app.get('/v1/slo')
    def slo(i=Depends(require('reader','operator'))):return store.evaluate(i.tenant)
    @app.get('/v1/alerts')
    def alerts(i=Depends(require('reader','operator'))):return store.alerts(i.tenant)
    @app.post('/v1/alerts/{id}/ack')
    def ack(id:str,r:Reason,i=Depends(require('operator'))):return store.ack(i,id,r.reason)
    @app.get('/v1/audit')
    def audit(i=Depends(require('operator'))):return store.audit_list(i.tenant)
    @app.get('/metrics',response_class=PlainTextResponse)
    def metrics(i=Depends(require('reader','operator'))):
        m=store.summary(i.tenant,3600);policies=store.evaluate(i.tenant)
        out={'completed_runs_1h':m['completed'],'failed_runs_1h':m['failed'],'error_spans_1h':m['error_spans'],'retry_spans_1h':m['retry_attempt_spans'],'known_cost_usd_1h':m['known_cost_usd'],'output_tokens_1h':m['output_tokens'],'open_alerts':store.open_count(i.tenant),'breached_slos':sum(p['state']=='breach' for p in policies),'insufficient_slos':sum(p['state']=='insufficient_data' for p in policies),'summary_truncated':int(m['truncated'])}
        if m['p95_ms'] is not None:out['p95_run_seconds_1h']=m['p95_ms']/1000;out['success_rate_1h']=m['success_rate']
        return PlainTextResponse(''.join(f'# TYPE agentopsiq_{k} gauge\nagentopsiq_{k} {v}\n' for k,v in out.items()),media_type='text/plain; version=0.0.4')
    static=Path(__file__).parent/'static'
    app.mount('/static',StaticFiles(directory=static),name='static')
    @app.get('/')
    def root():return FileResponse(static/'index.html')
    return app
