"""Javis local console. No remote bind, file server, shell input or external resources."""
from __future__ import annotations
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import sys
import threading
import time
import webbrowser

import engine as E
import fruit
from four_sources import coverage
import javis
import retrieve as R
from sources import ROOT, PRIVATE, KINDS, GROUPS, minutes_enabled, require_minutes, dump, norm

ASSETS={'/':('console.html','text/html'),'/console.js':('console.js','text/javascript'),
        '/console.css':('console.css','text/css')}
PUBLIC_ACTIONS={'home','lookup','ask','context','topic','documents',
                'prep','job','terms','versions','task-history','triage'}
ACTION_NAMES={'note','mark','task','verify','sync','refresh','revise'}

def field(data,key,limit=300,required=False):
    value=data.get(key,'')
    if not isinstance(value,str) or len(value)>limit or '\0' in value or required and not value.strip():
        raise ValueError('请检查字段长度和内容')
    return value.strip()

def section_data(db,topic):
    out=topic.copy()
    out['sections']=[{**s,'links':javis.pins(db,s['refs'])} for s in topic['sections']]
    return out

def home(db,s):
    a=fruit.agenda()
    docs=E.details(db)
    missing=[dict(id=k,title=t,day=d,asr=asc,summary=sm,reason='')
             for k,d,t,h,asc,sm,n,i in docs if not n and (not asc or not sm)]
    return dict(**{k:s[k] for k in ('version','built','last','counts','warnings','focus','tasks','citations')},
          todays=fruit.since_today(),topics=[{k:t[k] for k in ('id','title','summary','terms','updated')}
                    | {'sections':len(t['sections'])} for t in s['topics']],terms=s['terms'],
          due=a['due'],unread=len(a['new']),coverage=coverage(s,PRIVATE),
          gaps=missing,availableKinds=KINDS,
          verification=E.read(PRIVATE/'verified.json',{}),
          online=minutes_enabled(),
          recent=[dict(id=k,day=d,title=t,asr=asc,summary=sm) for k,d,t,h,asc,sm,n,_ in docs if not n][:9])

def documents(db,data):
    q=field(data,'q')
    kind=field(data,'kind',25)
    offset=int(data.get('offset',0))
    if not 0<=offset<100000:raise ValueError('页码无效')
    flag=field(data,'filter',30)
    since=field(data,'since',10); until=field(data,'until',10) or '9999'
    result=[]
    unread={x['id'] for x in fruit.agenda()['new']}
    for k,d,title,h,a,b,n,issues in E.details(db):
        if not since<=d<=until or q and norm(q) not in norm(title):continue
        if flag=='unread' and k not in unread:continue
        if flag=='missing' and (n or a and b):continue
        if flag=='noasr' and (n or a):continue
        if kind=='meeting' and n:continue
        if kind and not n and kind not in ('meeting','summary','asr'):continue
        if kind=='summary' and not b or kind=='asr' and not a:continue
        origin=E.fetch(db,k)['parts'][0][1] if n else 'meeting'
        if n and kind and origin not in GROUPS.get(kind,(kind,)):continue
        result.append(dict(id=k,day=d,title=title,asr=a,summary=b,note=n,unread=k in unread,origin=origin))
    return dict(total=len(result),offset=offset,items=result[offset:offset+28])

def read(action,data):
    if action=='job':return current_job()
    if action=='triage':return fruit.triage(limit=12)
    key=field(data,'id',260)
    q=field(data,'q')
    offset=int(data.get('offset',0))
    if not 0<=offset<100000:raise ValueError('页码无效')
    if action=='versions':
        out=[]
        for f in sorted((PRIVATE/'history').glob('*.json'),key=lambda x:x.stat().st_mtime,reverse=True)[:35]:
            v=E.read(f)
            out.append(dict(version=v['version'],built=v['built'],last=v['last'],counts=v['counts'],
                            topics=len(v['topics']),citations=v['citations']))
        return out
    if action=='task-history':
        return [e for f in sorted((ROOT/'memory'/'actions').glob('*.json')) if (e:=E.read(f))['id']==key]
    with E.current() as db:
        s=E.state(db)
        if action=='home':return home(db,s)
        if action=='terms':return s['terms']
        if action=='documents':return documents(db,data)
        if action=='topic':
            topic=next((t for t in s['topics'] if t['id']==key),None)
            if not topic:raise ValueError('未找到专题')
            return section_data(db,topic)
        if action in ('ask','prep'):
            return javis.answer(db,q)
        if action=='context':
            kind=field(data,'kind',25)
            m=E.fetch(db,key.partition('.')[0])
            if not kind and '.' not in key:
                kind='summary' if any(p[1]=='summary' for p in m['parts']) else ''
            result=R.view(db,key,around=4,offset=offset,limit=36,kind=kind)
            result['kinds']=dict(E.collections.Counter(p[1] for p in m['parts']))
            result['more']=sum(1 for p in m['parts'] if not kind or p[1]==kind)>offset+36
            result['kind']=kind
            return result
        if action=='lookup':
            kind=field(data,'kind',24)
            if kind and kind not in GROUPS and kind not in KINDS:raise ValueError('来源类型无效')
            return R.lookup(db,q,limit=20,kind=kind,order='time' if data.get('time') else 'score',
                          since=field(data,'since',10),until=field(data,'until',10) or '9999',
                          literal=data.get('literal') is True,only_title=data.get('title') is True)
    raise ValueError('此功能当前不可用')

def mutate(action,data):
    if action=='verify':return fruit.verification()
    if action=='sync':return E.sync()
    if action=='refresh':
        require_minutes()
        from refresh import run
        return run()
    with E.current() as db:
        s=E.state(db)
        if s['version']!=field(data,'version'):raise ValueError('当前版本已变，请刷新核实')
    key=field(data,'id')
    if action=='mark':
        return fruit.mark(ROOT,s['version'],[],[key])
    if action=='note':
        day=field(data,'day',10) or fruit.since_today()
        title=field(data,'title',100,True)
        text=field(data,'text',12000,True)
        fruit.capture(text,title,day)
    elif action=='task':
        state=field(data,'state',15,True)
        if state not in ('review','open','done','cancelled'):raise ValueError('事项状态无效')
        entry=next((t for t in s['tasks'] if t['id']==key),None)
        if not entry and state not in ('open','review'):raise ValueError('没有该事项')
        if key and not entry:raise ValueError('没有该事项')
        if entry and entry['state'] in ('done','cancelled'):raise ValueError('事项已关闭')
        params=dict(expect=field(data,'expect',50) or None,reason=field(data,'reason',300),
                    owner='本人' if state=='open' else None)
        if state in ('review','open'):
            params.update(title=field(data,'title',180,True),note=field(data,'text',1200),
                          due=field(data,'day',10) if state=='open' else '')
        E.change(ROOT,key or 'local-'+secrets.token_hex(6),state,**params)
    elif action=='revise':
        refs=field(data,'refs',1200,True).split()
        if len(refs)>24:raise ValueError('请分节引用')
        E.revise(ROOT,key,field(data,'heading',150,True),field(data,'text',5000,True),refs,s['version'],
              field(data,'summary',600) or None,field(data,'title',150) or None)
    else:raise ValueError('未允许的操作')
    try:return E.sync()
    except Exception:raise ValueError('已写入本机，索引未更新。请先检查来源版本，再执行重建，勿重复添加。') from None

_guard=threading.Lock()
_job={'state':'idle'}
def current_job():
    with _guard:return _job.copy()

def submit(action,data):
    if action not in ACTION_NAMES:raise ValueError('未允许的操作')
    def runner():
        try:
            r=mutate(action,data)
            info={k:r[k] for k in ('version','verified','topics','citations','new','changed','online','error','local_error') if k in r}
            if action=='verify':E.atomic(PRIVATE/'verified.json',dump(dict(checked=E.now(),**info)))
            result=dict(state='partial' if any(info.get(k) for k in ('error','local_error')) else 'done',info=info)
        except Exception as exc:
            result=dict(state='failed',error=str(exc)[:200] if isinstance(exc,ValueError) else '未完成，请检查本机运行记录。')
        with _guard:_job.update(result,ended=E.now())
    with _guard:
        if _job.get('state')=='running':raise ValueError('已有维护操作进行中')
        _job.clear()
        _job.update(action=action,state='running',start=E.now(),id=secrets.token_hex(6))
        threading.Thread(target=runner,daemon=False).start()
        return _job.copy()

class Console(BaseHTTPRequestHandler):
    server_version='WikiFruit'
    def log_message(self,*args):pass
    def setup(self):
        super().setup()
        self.connection.settimeout(12)
    def send(self,status,body,kind='application/json'):
        self.send_response(status)
        self.send_header('Content-Type',kind+'; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.headers.get('Host')!=self.server.host or self.path not in ASSETS:
            return self.send(404,b'{}')
        name,kind=ASSETS[self.path]
        self.send(200,(ROOT/name).read_bytes(),kind)
    def do_POST(self):
        token=self.headers.get('X-WikiFruit','')
        if (self.headers.get('Host')!=self.server.host or self.path!='/api' or
            self.headers.get('Origin')!=self.server.origin or
            self.headers.get_content_type()!='application/json' or not token.isascii() or
            not secrets.compare_digest(token,self.server.secret)):
            return self.send(403,b'{}')
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=65536:raise ValueError('请求体超限')
            data=json.loads(self.rfile.read(size))
            if not isinstance(data,dict):raise ValueError('参数类型错误')
            action=field(data,'action',32,True)
            self.server.last=time.monotonic()
            if action in PUBLIC_ACTIONS:
                result=read(action,data)
            elif action=='exit':
                result={'stopping':True}
                self.server.exiting=True
            else:
                result=submit(action,data)
            payload=dump(dict(ok=True,data=result)).encode()
        except Exception as exc:
            message=str(exc)[:180] if isinstance(exc,ValueError) else '请求未完成，请核对本机索引。'
            return self.send(400,dump(dict(ok=False,error=message)).encode())
        self.send(200,payload)

def new_server():
    server=ThreadingHTTPServer(('127.0.0.1',0),Console)
    server.timeout=1.0
    server.host='127.0.0.1:'+str(server.server_port)
    server.origin='http://'+server.host
    server.secret=secrets.token_urlsafe(32)
    server.last=time.monotonic()
    server.exiting=False
    return server

def serve():
    if not (PRIVATE/'current.json').exists():
        try:E.sync()
        except ValueError as exc:raise SystemExit(str(exc)) from None
    with new_server() as server:
        url=server.origin+'/#'+server.secret
        if '--no-open' not in sys.argv:
            if not webbrowser.open(url):print(url,flush=True)
        else:print(url,flush=True)
        while not server.exiting and time.monotonic()-server.last<3600:
            server.handle_request()

if __name__=='__main__':serve()
