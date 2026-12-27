"""Local command line for adding, reviewing and retrieving material."""
from __future__ import annotations
import argparse, datetime as dt, json, re, sys, uuid
from pathlib import Path
import engine as E
from sources import ROOT, PRIVATE, BASE, KINDS, GROUPS, dump, digest, gather, require_minutes
from retrieve import lookup, render, view, render_view, contains

def since_today():return E.now()[:10]
def agenda(root=ROOT,today=None):
    today=today or since_today()
    checked=E.read(root/'private'/'checked.json',{})
    with E.current(root) as db:
        s=E.state(db);rows=E.details(db)
    snapshot={k:h for k,d,t,h,*_ in rows}
    initial=not checked.get('snapshot')
    fresh=[dict(id=k,day=d,title=t,asr=a,summary=b,note=n) for k,d,t,h,a,b,n,i in rows
           if not initial and checked['snapshot'].get(k)!=h]
    due=[];review=[];open_items=[]
    for x in E.events(root):
        if x['state']=='review':review.append(x)
        if x['state']!='open':continue
        open_items.append(x)
        if x['due'] and x['due']<=today and x['event'] not in checked.get('notified',[]):due.append(x)
    return dict(version=s['version'],through=s['last'],as_of=today,initial=initial,new=fresh,due=due,review=review,
                active=open_items,attention=s['warnings'],snapshot=snapshot)
def mark(root,version,notified,reviewed=None):
    with E.writer(root/'private'):
        a=agenda(root);path=root/'private'/'checked.json'
        old=E.read(path,{})
        if a['version']!=version:raise ValueError('版本已经变化，请重新审阅。')
        valid={t['event'] for t in a['due']}
        if set(notified)-valid:raise ValueError('只能标记本次实际提醒的有效事项')
        if reviewed is None and a['new']:raise ValueError('需要明确提供已读来源 --reviewed ID ...')
        keys=set(reviewed or [])
        if keys-set(a['snapshot']):raise ValueError('已读来源不存在')
        snap=old.get('snapshot',{}).copy()
        if a['initial']:snap=a['snapshot']
        for k in keys:snap[k]=a['snapshot'][k]
        data={'at':E.now(),'version':version,'snapshot':snap,'notified':sorted(set(old.get('notified',[]))|set(notified))}
        E.atomic(path,dump(data));return {'checked':len(keys),'baseline':a['initial'],'notified':len(notified)}
def capture(text,title,day=None,chat=False,root=ROOT):
    day=day or since_today();dt.date.fromisoformat(day)
    if not text.strip() or '\n' in title:raise ValueError('便签内容为空或标题含换行')
    slug=re.sub(r'[^\w-]','-',title)[:36]
    path=root/'inbox'/(day+'-'+slug+'-'+uuid.uuid4().hex[:10]+('-chat' if chat else '')+'.md')
    E.atomic(path,'# '+title+'\n'+text.strip()+'\n')
    return path.name
def verification(root=ROOT):
    with E.current(root) as db:
        s=E.state(db);ids=set();counter=0
        if db.execute('pragma integrity_check').fetchone()[0]!='ok':raise ValueError('数据库检查失败')
        for key,day,title,h,a,b,n,issues in E.details(db):
            m=E.fetch(db,key)
            if len(m['parts'])!=a+b+n:raise ValueError('计数不符 '+key)
            for rid,kind,ms,who,text,pid,loc in m['parts']:
                p=dict(kind=kind,ms=ms,speaker=who,text=text,pid=pid)
                if not loc or rid!=E.ref(key,p) or rid in ids:raise ValueError('定位冲突 '+rid)
                ids.add(rid)
        for t in s['topics']:
            if (root/'wiki'/(t['id']+'.md')).read_text(encoding='utf8')!=E.topic_page(db,t):raise ValueError('专题输出不同步')
            for section in t['sections']:
                if set(section['refs'])-ids:raise ValueError('专题引用丢失')
                counter+=1
        if sum(len(x['refs']) for t in s['topics'] for x in t['sections'])!=s['citations']:
            raise ValueError('专题引文计数不同步，请重新同步')
        if E.events(root)!=s['tasks']:raise ValueError('事项更新后需同步')
        if (root/'NOW.md').read_text(encoding='utf8')!=E.brief(s):raise ValueError('交接页与索引不一致')
        if (root/'desk.html').exists():
            html=(root/'WikiFruit.html').read_text(encoding='utf8')
            head,tail=(root/'desk.html').read_text(encoding='utf8').split('__WIKIFRUIT_DATA__')
            if not html.startswith(head) or not html.endswith(tail):raise ValueError('阅读页模板已变化')
            web=json.loads(E.gzip.decompress(E.base64.b64decode(html[len(head):len(html)-len(tail)],validate=True)))
            meetings=web.pop('meetings')
            if web!=s or len(meetings)!=len(E.details(db)):raise ValueError('阅读页与索引不一致')
            for m,(key,*_) in zip(meetings,E.details(db)):
                orig=E.fetch(db,key);orig['parts']=[r[:5] for r in orig['parts']]
                if m!=orig:raise ValueError('页面缺段 '+key)
        return dict(version=s['version'],verified=len(ids),sections=counter,citations=s['citations'],topics=len(s['topics']),terms=len(s['terms']),counts=s['counts'])
def pull():
    require_minutes()
    from pull import pull as refresh
    pool,_=gather(allow_empty=True)
    known={k for k in pool if not k.startswith('note/')}
    partial={k for k in known if not any(p['kind']=='asr' for p in pool[k]['parts'])}
    return refresh(PRIVATE/'live',known,summary_only=partial)

def triage(root=ROOT,limit=12):
    a=agenda(root);new=a['new'];result=[]
    with E.current(root) as db:
        s=E.state(db)
        if s['version']!=a['version']:raise ValueError('资料有更新，请重新执行')
        for row in new[:limit]:
            m=E.fetch(db,row['id'])
            head=E.norm(m['title'])
            body='\n'.join(E.norm(p[4]) for p in m['parts'])
            scores={}
            for t in s['terms']:
                names=[E.norm(v) for v in [t['name'],*t['aliases'],*t['hidden']]]
                score=max((6*contains(n,head)+min(5,body.count(n)) for n in names if contains(n,head) or contains(n,body)),default=0)
                if score:scores[t['id']]=score
            candidates=sorted(((sum(scores.get(k,0) for k in t['terms']),t['id']) for t in s['topics']),reverse=True)
            lines=[]
            for p in m['parts']:
                if p[1]=='summary' and len(p[4])>=35 or p[1] in ['note','chat'] or (
                        p[1]=='asr' and re.search('定下来|改成|决定|取消|暂停|不需要|先不|再确认|负责|已经|打算|待确认',p[4])):
                    lines.append([p[0],p[1],E.stamp(p[2]),p[4][:180]])
                if len(lines)>=4:break
            result.append(dict(**row,possible_topics=[k for v,k in candidates[:3] if v],leads=lines,issues=m['issues']))
    return dict(version=s['version'],through=s['last'],unread=len(new),items=result,due=a['due'])
def parser():
    p=argparse.ArgumentParser(description='WikiFruit · 本地知识工作台')
    sub=p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('manage',help='在本机浏览器打开 Javis 管理台')
    s=sub.add_parser('ask',help='Javis · 带上个人专题和引文回答问题')
    s.add_argument('question',nargs='+')
    s.add_argument('--json',action='store_true')
    s.add_argument('--since',default='');s.add_argument('--until',default='9999')
    s.add_argument('--kind',choices=[*KINDS,*GROUPS],default='')
    for x in ['status','sources','verify','pull','refresh','agenda','mcp','tasks','topics','terms']:sub.add_parser(x)
    s=sub.add_parser('sync');s.add_argument('--accept-reviewed-source-changes',action='store_true')
    s=sub.add_parser('mark');s.add_argument('version');s.add_argument('--notified',nargs='*',default=[]);s.add_argument('--reviewed',nargs='*')
    s=sub.add_parser('topic');s.add_argument('id')
    s=sub.add_parser('decisions',help='按对象、属性和范围回看指定日期的决定与证据')
    s.add_argument('subject');s.add_argument('attribute');s.add_argument('scope')
    s.add_argument('--as-of',default=since_today(),metavar='YYYY-MM-DD')
    s.add_argument('--json',action='store_true')
    s=sub.add_parser('triage');s.add_argument('--limit',type=int,default=12)
    s=sub.add_parser('append');s.add_argument('id');s.add_argument('heading');s.add_argument('text')
    s.add_argument('--refs',nargs='+',required=True);s.add_argument('--version',required=True)
    s.add_argument('--title');s.add_argument('--summary');s.add_argument('--terms',nargs='+')
    s=sub.add_parser('note');s.add_argument('title');s.add_argument('text');s.add_argument('--day');s.add_argument('--chat',action='store_true')
    s=sub.add_parser('task');s.add_argument('id');s.add_argument('state',choices=['review','open','done','cancelled'])
    for k in ['title','owner','due','note','reason','expect']:s.add_argument('--'+k)
    s.add_argument('--refs',nargs='+')
    for command in ('search','prep'):
        s=sub.add_parser(command);s.add_argument('keywords',nargs='+')
        s.add_argument('--since',default='');s.add_argument('--until',default='9999')
        s.add_argument('--limit',type=int,default=8);s.add_argument('--per',type=int,default=2)
        s.add_argument('--order',choices=['time','old','score'],default='score')
        s.add_argument('--kind',choices=[*KINDS,*GROUPS],default='')
        for k in ['literal','title','json']:s.add_argument('--'+k,action='store_true')
    s=sub.add_parser('show');s.add_argument('id');s.add_argument('--around',type=int,default=3)
    s.add_argument('--offset',type=int,default=0);s.add_argument('--limit',type=int,default=25)
    s.add_argument('--kind',choices=list(KINDS),default='');s.add_argument('--json',action='store_true')
    return p
def run(a):
    c=a.cmd
    if c=='manage':
        import console_app
        return console_app.serve()
    if c=='ask':
        import javis
        with E.current() as db:
            reply=javis.answer(db,' '.join(a.question),since=a.since,until=a.until,kind=a.kind)
        return reply if a.json else javis.render(reply)
    if c=='sources':
        from four_sources import coverage
        with E.current() as db:return coverage(E.state(db),PRIVATE)
    if c=='sync':return E.sync(accept=a.accept_reviewed_source_changes)
    if c=='pull':return pull()
    if c=='refresh':
        require_minutes()
        from refresh import run
        return run()
    if c=='triage':return triage(limit=max(1,a.limit))
    if c=='append':
        update=E.revise(ROOT,a.id,a.heading,a.text,a.refs,a.version,a.summary,a.title,a.terms)
        return dict(update=update,**E.sync())
    if c=='verify':
        receipt=verification()
        E.atomic(PRIVATE/'verified.json',dump(dict(checked=E.now(),**receipt)))
        return receipt
    if c=='tasks':return E.events(ROOT)
    if c=='mcp':
        import stdio_mcp
        stdio_mcp.main();return
    if c=='note':
        name=capture(a.text,a.title,a.day,a.chat)
        return dict(name=name,**E.sync())
    if c=='task':
        fields=vars(a).copy()
        for k in ('cmd','state','id'):fields.pop(k)
        x=E.change(ROOT,a.id,a.state,**fields)
        return dict(event=x,**E.sync())
    if c=='agenda':
        result=agenda();result.pop('snapshot');return result
    if c=='mark':return mark(ROOT,a.version,a.notified,a.reviewed)
    with E.current() as db:
        if c=='decisions':
            import decisions
            result=decisions.query(db,ROOT,a.subject,a.attribute,a.scope,a.as_of)
            return result if a.json else decisions.render(result)
        s=E.state(db)
        if c=='status':
            return {k:s[k] for k in ['version','built','counts','sources','citations','last','warnings']}|dict(topics=len(s['topics']),terms=len(s['terms']),latest=s.get('latest',{}))
        if c=='topics':return '\n'.join(t['id']+' · '+t['updated']+' · '+t['title'] for t in s['topics'])
        if c=='terms':return s['terms']
        if c=='topic':
            t=next((t for t in s['topics'] if t['id']==a.id),None)
            if not t:raise ValueError('未找到专题，使用 topics 列出目录')
            return E.topic_page(db,t)
        if c=='show':
            info=view(db,a.id,max(0,a.around),max(0,a.offset),max(1,a.limit),a.kind)
            return info if a.json else render_view(info)
        if c in ('search','prep'):
            q=' '.join(a.keywords)
            r=lookup(db,q,since=a.since,until=a.until,limit=max(1,a.limit),per=max(0,a.per),literal=a.literal,kind=a.kind,only_title=a.title,order=a.order)
            if c=='search':return r if a.json else render(r)
            if a.order=='score':
                latest=lookup(db,q,since=a.since,until=a.until,limit=3,per=1,order='time',literal=a.literal,kind=a.kind,only_title=a.title)
                ids={m['id'] for m in r['hits']}
                r['hits']+=[m for m in latest['hits'] if m['id'] not in ids]
            r['hits'].sort(key=lambda m:m['day'])
            refs={h['id'] for h in r['hits']}
            tasks=[t for t in E.events(ROOT) if t['state'] in ['review','open'] and
                   (any(i.split('.')[0] in refs for i in t['refs']) or any(any(w in E.norm(t['title']+t['note']) for w in group) for group in r['terms']))]
            if a.json:return r|dict(tasks=tasks)
            return '\n'.join(['# '+q+' · 会前材料',*s['warnings'],'请按时间核对变化，分清决定、设想与执行证据。','',render(r),
                               '','## 尚需核对',*[t['title']+' · '+t['note'] for t in tasks]]).strip()
def main():
    try:
        args=parser().parse_args()
        data=run(args)
        if data is not None:print(data if isinstance(data,str) else json.dumps(data,ensure_ascii=False,indent=2))
        if args.cmd=='pull' and data.get('status') not in ('ok','idle'):return 2
        if args.cmd=='refresh' and (data.get('error') or data.get('local_error')):return 2
    except (ValueError,RuntimeError,OSError,E.sqlite3.Error) as ex:
        print('WikiFruit · '+str(ex),file=sys.stderr);return 1
    return 0
if __name__=='__main__':sys.exit(main())
