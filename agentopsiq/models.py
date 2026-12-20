from typing import Literal,Annotated
from pydantic import BaseModel,Field,ConfigDict,model_validator
import re
class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
Name=Annotated[str,Field(pattern=r'^[A-Za-z0-9_.-]{1,80}$')]
SpanID=Annotated[str,Field(pattern=r'^[0-9a-f]{16}$')]
class Identity(Strict):
    tenant:Name
    actor:Name
    role:Literal['ingest','operator','reader']
class Start(Strict):
    agent:Name
    revision:Name
    classification:Literal['public','synthetic']
    mode:Literal['external','demo']='external'
    scenario:Literal['success','transient','permanent']='success'
    max_attempts:int=Field(default=3,ge=1,le=5)
class Span(Strict):
    span_id:SpanID
    parent_id:SpanID|None=None
    name:Name
    service:Name
    kind:Literal['workflow','decision','tool','llm','checkpoint','task']
    started:float=Field(ge=0,le=4102444800)
    ended:float=Field(ge=0,le=4102444800)
    status:Literal['ok','error']
    attempt:int=Field(default=1,ge=1,le=100)
    error_code:Name|None=None
    input_tokens:int|None=Field(default=None,ge=0,le=100000000)
    output_tokens:int|None=Field(default=None,ge=0,le=100000000)
    cost_usd:float|None=Field(default=None,ge=0,le=100000)
    decision:Name|None=None
    @model_validator(mode='after')
    def valid(self):
        if self.ended<self.started or self.ended-self.started>86400:raise ValueError('Invalid span interval')
        if self.parent_id==self.span_id:raise ValueError('Self parent')
        if self.status=='error' and not self.error_code:raise ValueError('Error code required')
        if self.status=='ok' and self.error_code:raise ValueError('Unexpected error code')
        if self.kind!='llm' and any(x is not None for x in (self.input_tokens,self.output_tokens,self.cost_usd)):raise ValueError('Usage only on LLM spans')
        return self
class Finish(Strict):
    status:Literal['succeeded','failed']
class SLO(Strict):
    agent:Name
    window_seconds:int=Field(default=3600,ge=60,le=86400)
    success_target:float=Field(default=.99,ge=.5,le=1)
    p95_ms:float=Field(default=2000,gt=0,le=86400000)
    min_samples:int=Field(default=5,ge=1,le=10000)
class Reason(Strict):
    reason:Name
