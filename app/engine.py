"""WikiFruit local evidence store. No third-party modules or model calls."""
from __future__ import annotations
import base64, collections, contextlib, datetime as dt, gzip, json, os, re, sqlite3, tempfile, time, zlib
from pathlib import Path
from sources import ROOT, PRIVATE, BASE, KINDS, gather, mid, ref, digest, dump, norm

CST=dt.timezone(dt.timedelta(hours=8))
def now(): return dt.datetime.now(CST).isoformat(timespec='seconds')
@contextlib.contextmanager
def staging(private):
    folder=tempfile.TemporaryDirectory(dir=private)
    try:
        yield folder.name
    finally:
        for n in range(7):
            try:
                folder.cleanup()
                break
            except OSError as exc:
                if getattr(exc,'winerror',None) not in (32,145) or n==6:raise
                time.sleep(.05*(n+1))
def read(p,default=None):
    return json.loads(p.read_text(encoding='utf-8-sig')) if p.exists() else default

def _atomic_retry(path,action):
    # A Windows reader can make replace report access denied (5) as well
    # as sharing/lock violations (32/33). Never change permissions or delete
    # the destination. Give a busy file at most 1.02 seconds of backoff.
    for delay in (.02,.04,.08,.16,.32,.4,None):
        try:return action()
        except OSError as e:
            if delay is None:raise
            code=getattr(e,'winerror',None)
            if code not in (32,33):
                if (code!=5 or os.path.islink(path) or not os.path.isfile(path)
                        or not os.access(path,os.W_OK)):raise
            time.sleep(delay)

def atomic(path, content):
    path.parent.mkdir(parents=True,exist_ok=True)
    if isinstance(content,str):content=content.encode('utf8')
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
            tmp=Path(f.name)
            f.write(content);f.flush();os.fsync(f.fileno())
        _atomic_retry(path,lambda:os.replace(tmp,path))
    except BaseException as error:
        if tmp is not None:
            try:_atomic_retry(tmp,lambda:tmp.unlink(missing_ok=True))
            except OSError:
                error.add_note('写入失败后的临时文件未能清理。')
        raise
@contextlib.contextmanager
def writer(folder):
    folder.mkdir(parents=True,exist_ok=True)
    # OS lock released at process exit, including crashes.
    with contextlib.closing(sqlite3.connect(folder/'write-lock.sqlite',timeout=15)) as db, db:
        db.execute('begin immediate')
        yield
def stamp(ms):
    if ms is None:return '—'
    s=int(ms)//1000
    return f'{s//3600:02}:{s//60%60:02}:{s%60:02}'
def ident(s):
    if not isinstance(s,str) or not re.fullmatch('[a-z0-9][a-z0-9_-]{0,90}',s):
        raise ValueError(f'无效标识 {s}')
    return s
def events(root):
    states={}
    for f in sorted((root/'memory'/'actions').glob('*.json')):
        e=read(f);key=ident(e['id'])
        prev=states.get(key,{})
        if e.get('previous')!=prev.get('event'):raise ValueError(f'检测到任务版本冲突 {key}')
        if e['state'] not in ('open','review','done','cancelled'):raise ValueError(key)
        if e['due']:dt.date.fromisoformat(e['due'])
        if e['state']=='review' and e['due']:raise ValueError('待核实事项不设置提醒')
        if e['state'] in ('done','cancelled') and not e['reason']:raise ValueError('需要写明关闭依据')
        states[key]=e
    return sorted(states.values(),key=lambda e:(e['state']!='open',e['due'] or '9999',e['id']))

def change(root,key,state,*,title=None,owner=None,due=None,note=None,refs=None,reason='',expect=None):
    with writer(root/'private'):
        prev=next((t for t in events(root) if t['id']==key),{})
        if prev and expect!=prev['event']:raise ValueError('事项已存在或版本发生变化，请核实后带 --expect '+prev['event'])
        if not prev and (not title or expect or state not in ('review','open')):raise ValueError('新增事项需要标题和有效初始状态')
        if state in ('done','cancelled') and not reason:raise ValueError('关闭事项需写 --reason')
        if state not in ('review','open','done','cancelled'):raise ValueError('未知状态')
        x={'id':ident(key),'title':'','due':'','owner':'','note':'','refs':[],**prev}
        for k,v in dict(title=title,due=due,owner=owner,note=note,refs=refs).items():
            if v is not None:x[k]=v
        if x['due']:dt.date.fromisoformat(x['due'])
        if state=='review' and x['due']:raise ValueError('未确认事项不指定日期')
        if state=='open' and not x['owner']:raise ValueError('请指定责任人')
        if refs:
            with current(root) as db:
                for r in refs: resolve(db,r)
        x.update(state=state,recorded=now(),reason=reason,previous=prev.get('event'))
        x['event']=digest(dump(x))[:12]
        folder=root/'memory'/'actions'
        dest=folder/(f'{len(list(folder.glob("*.json"))):08}-{key}-{x["event"]}.json')
        if dest.exists():raise ValueError('事件已存在')
        atomic(dest,dump(x)+'\n')
        return x
def compile_memory(root,pool):
    raw=read(root/'memory'/'context.json',{})
    terms=raw.get('terms',[]); terms_by_label={}; known=set()
    for t in terms:
        key=ident(t['id'])
        if key in known:raise ValueError('重复术语 '+key)
        known.add(key)
        for word in [key,t['name'],*t['aliases'],*t['hidden']]:
            w=norm(word)
            if not w or terms_by_label.setdefault(w,key)!=key:raise ValueError('有歧义的别名 '+word)
    for t in terms:
        if set(t['related'])-known:raise ValueError('不存在的关系 '+t['name'])
    topics=[]; keys=set(); pinned={}; citations=0
    for f in sorted((root/'memory').glob('*.json')):
        if f.name=='context.json':continue
        for t in read(f):
            key=ident(t['id'])
            if key in keys:raise ValueError('重复专题 '+key)
            keys.add(key);dt.date.fromisoformat(t['updated'])
            t['terms']=list(dict.fromkeys(terms_by_label[norm(w)] for w in t.get('terms',[]) if norm(w) in terms_by_label))
            for section in t['sections']:
                matched=[]
                for spec in section['refs']:
                    m=pool.get(spec['uid'])
                    if not m:raise ValueError('缺来源 '+t['title']+' '+spec['quote'])
                    rows=[p for p in m['parts'] if p['kind']==spec['kind'] and spec['quote'] in p['text'] and
                          (not spec.get('pid') or p['pid']==spec['pid'])]
                    if len(rows)!=1:raise ValueError(f"{key} | {m['day']} {m['title']} | {spec['quote']} 命中 {len(rows)} 段")
                    rid=ref(mid(m['uid']),rows[0])
                    matched.append(rid)
                    pinned[digest(dump(spec))]=rid
                if not matched:raise ValueError('缺引文 '+section['title'])
                section['refs']=list(dict.fromkeys(matched))
                citations+=len(section['refs'])
            topics.append(t)
    # Editorial additions live in their own immutable files. A late discovery is
    # inserted by evidence date, without overwriting a more recent summary.
    revisions=[]
    for f in (root/'memory'/'updates').glob('*.json'):
        packet=read(f)
        revisions.extend(packet.get('entries',[packet]))
    for entry in sorted(revisions,key=lambda e:e['n']):
        topic=next((x for x in topics if x['id']==entry['id']),None)
        if not topic:
            if not entry.get('title') or not entry.get('summary'):raise ValueError('新专题需要标题和摘要')
            topic=dict(id=ident(entry['id']),title=entry['title'],summary=entry['summary'],terms=[],updated=entry['day'],sections=[])
            topics.append(topic)
        sec=dict(title=entry['heading'],text=entry['text'],refs=entry['refs'])
        if not sec['refs'] or not sec['text']:raise ValueError('新小节需要证据和正文')
        if entry['day']>=topic['updated']:
            topic['sections'].append(sec)
            topic['updated']=entry['day']
            if entry.get('summary'):topic['summary']=entry['summary']
        else:
            sec['title']='补录 '+entry['day']+' · '+sec['title']
            topic['sections'].insert(max(0,len(topic['sections'])-1),sec)
        for term in entry.get('terms',[]):
            if term not in known:raise ValueError('词条不存在 '+term)
            if term not in topic['terms']:topic['terms'].append(term)
        citations+=len(sec['refs'])
    return dict(terms=terms,topics=sorted(topics,key=lambda x:x['updated'],reverse=True),
                tasks=events(root),focus=raw.get('focus',[]),warnings=raw.get('warnings',[])),pinned,citations

def revise(root,key,heading,text,refs,version,summary=None,title=None,terms=None):
    key=ident(key);folder=root/'memory'/'updates'
    if not refs or not text.strip() or not heading.strip():raise ValueError('需提供小节标题、正文和至少一条引文')
    with writer(root/'private'),current(root) as db:
        s=state(db)
        if s['version']!=version:raise ValueError('版本有变，请重新阅读后再写')
        if not any(t['id']==key for t in s['topics']) and not (title and summary):
            raise ValueError('新专题需 --title 和 --summary')
        if set(terms or [])-{w['id'] for w in s['terms']}:raise ValueError('请使用词条 ID')
        days=[resolve(db,r)[0]['day'] for r in refs]
        if not max(days):raise ValueError('证据缺少日期')
        event=dict(id=key,heading=heading,text=text,refs=list(dict.fromkeys(refs)),day=max(days),
                   summary=summary,title=title,terms=terms or [])
        sig=digest(dump(event))[:20]
        dest=folder/(key+'-'+sig+'.json')
        if dest.exists():return '已记录'
        files=list(folder.glob('*.json'))
        for f in files:
            prior=read(f)
            if any(v['id']==key and v['version']==version for v in prior.get('entries',[prior])):raise ValueError('同一版本已有更新，请先 sync 并重读专题')
        event.update(n=len(files)+1,observed=now(),version=version)
        atomic(dest,dump(event))
        return dest.name

def rows_from(m):
    key=mid(m['uid']);seen=set()
    for p in m['parts']:
        rid=ref(key,p)
        if rid in seen:raise ValueError('重复引文 '+rid)
        seen.add(rid)
        yield [rid,p['kind'],p['ms'],p['speaker'],p['text'],p['pid'],p['loc']]
def fetch(db,key):
    d=db.execute("select data from docs where id=?",(key,)).fetchone()
    if d is None:raise ValueError('没有这条来源 '+key)
    return json.loads(zlib.decompress(d[0]))
def resolve(db,rid):
    m=fetch(db,rid.partition('.')[0])
    for n,p in enumerate(m['parts']):
        if p[0]==rid:return m,n
    raise ValueError('引文已变更或不存在 '+rid)
def connect(f):
    return sqlite3.connect(f.resolve().as_uri()+'?mode=ro',uri=True)
@contextlib.contextmanager
def current(root=ROOT):
    pointer=read(root/'private'/'current.json')
    if not pointer:raise ValueError('尚未建库，请先运行 sync')
    db=connect(root/'private'/(ident(pointer['db'])+'.sqlite'))
    try:yield db
    finally:db.close()
def state(db):
    return json.loads(db.execute('select body from state').fetchone()[0])
def details(db):
    return list(db.execute('select id,day,title,hash,asr,summary,note,issues from docs order by day desc,title,id'))
def topic_page(db,t):
    out=['# '+t['title'],'','证据更新至 '+t['updated'],'',t['summary'],'']
    for sec in t['sections']:
        out+=['## '+sec['title'],'',sec['text'],'']
        for rid in sec['refs']:
            m,i=resolve(db,rid);p=m['parts'][i]
            out.append(f"- {m['day']} · {m['title']} · {KINDS[p[1]]} {stamp(p[2])} · "+'['+rid+'](../WikiFruit.html#ref='+rid+')')
        out+=['']
    return '\n'.join(out)
def brief(s):
    c=s['counts']
    out=['# WikiFruit · 会话交接','',f"版本 {s['version']} · 生成于 {s['built']}（上海）",
         f"会议正文截止 {s['last']}，含转写 {c['asr']} 场，仅摘要 {c['summary_only']} 场，空记录 {c['empty']} 场。另有 {c['notes']} 则手记或对话摘记。",
         '',*['- '+w for w in s['warnings']],'','## 近期关注','',*['- '+x for x in s['focus']],'','## 事项','']
    for x in s['tasks']:
        if x['state'] not in ('open','review'):continue
        label='待核对' if x['state']=='review' else ('已确认 '+(x['due'] or '未定期限'))
        out.append(f"- {label} · {x['title']}。{x['note']} [{x['id']}]")
    out+=['','## 可接续的主题','']
    for t in s['topics']:
        out+=['### '+t['title']+' · '+t['updated'],'',t['summary'],'',t['sections'][-1]['text'],'',
              '定位 '+t['id']+' · '+' '.join(t['sections'][-1]['refs']),'']
    out+=['## 名称对齐','']
    for t in s['terms']:
        out+=['- '+t['name']+' · '+t['note']+(' 检索变体包括 '+'、'.join(t['hidden'])+'。' if t['hidden'] else '')]
    out+=['','## 使用范围','',
          '本页只供本人和获准的个人助手接续工作。摘记不是原话，讨论不代表执行完毕。遇到冲突时并列不同日期及来源。未能查到新证据时，请明说所用版本和缺口。',
          '在本机工作目录使用 python -X utf8 fruit.py ask "问题"、search 关键词 或 show 引文ID。只有本页时应说明尚未核验原文。更改应保留日期和证据。']
    return '\n'.join(out)+'\n'
def export(root,db,s,template=None):
    for t in s['topics']:
        atomic(root/'wiki'/(t['id']+'.md'),topic_page(db,t))
    atomic(root/'wiki'/'README.md','# 专题目录\n\n'+'\n'.join(f"- [{t['title']}]({t['id']}.md) · {t['updated']}" for t in s['topics'])+'\n')
    atomic(root/'NOW.md',brief(s))
    cloud=['# WikiFruit · 个人专题','',f"版本 {s['version']} · 整理于 {s['built']}（上海） · 会议证据截至 {s['last']}",
           '', '私人工作摘编，供本人跨会话接续。保留来源日期、转写位置和短编号，未附原文。摘要和对话摘记不能当作逐字引文。后续如有更新，应优先检查对应原件。','']
    for t in s['topics']:
        cloud += ['## '+t['title']+' 〔'+t['id']+'〕','',t['summary'],'']
        for sec in t['sections']:
            cloud+=['### '+sec['title'],'',sec['text'],'']
            srcs=collections.defaultdict(list)
            for rid in sec['refs']:
                m,i=resolve(db,rid);p=m['parts'][i]
                # Cloud citations contain no private chat names, filenames, or original text.
                label=m['day']+' · '+KINDS[p[1]]
                srcs[label].append((stamp(p[2])+' ' if p[2]!=None else '')+rid)
            for key,rr in srcs.items():cloud+=['- '+key+'  '+'、'.join(rr)]
            cloud+=['']
    atomic(root/'TOPICS.md','\n'.join(cloud))
    template=template or root/'desk.html'
    if template.exists():
        page=template.read_text(encoding='utf8')
        if page.count('__WIKIFRUIT_DATA__')!=1:raise ValueError('阅读页数据占位符有误')
        import io
        buf=io.BytesIO()
        with gzip.GzipFile(fileobj=buf,mode='wb',compresslevel=3,mtime=0) as z:
            z.write((dump(s)[:-1]+',"meetings":[').encode())
            for i,(k,*_) in enumerate(details(db)):
                m=fetch(db,k)
                m['parts']=[p[:5] for p in m['parts']]
                if i:z.write(b',')
                z.write(dump(m).encode())
            z.write(b']}')
        atomic(root/'WikiFruit.html',page.replace('__WIKIFRUIT_DATA__',base64.b64encode(buf.getvalue()).decode('ascii')))
def store(root,pool,sources,accept=False):
    private=root/'private';prev=read(private/'current.json',{})
    meta,pinned,citations=compile_memory(root,pool)
    old={};previous={}
    if prev:
        with current(root) as db:
            old={r[0]:r for r in details(db)}
            previous=state(db)
    docs={mid(uid):m for uid,m in pool.items()}
    if len(docs)!=len(pool):raise ValueError('ID 冲突')
    counts=collections.Counter(dict(total=0,asr=0,summary_only=0,empty=0,notes=0,paragraphs=0,lines=0))
    hashes={};sizes={};last='';loss=[];latest={}
    for k,m in docs.items():
        c=collections.Counter(p['kind'] for p in m['parts'])
        n=(c['asr'],c['summary'],sum(v for kind,v in c.items() if kind not in ('asr','summary')))
        for kind in c:latest[kind]=max(latest.get(kind,''),m['day'])
        sizes[k]=n;hashes[k]=digest(dump(m))
        if n[2]:counts['notes']+=1
        else:
            counts['total']+=1
            counts['asr' if n[0] else 'summary_only' if n[1] else 'empty']+=1
            counts['paragraphs']+=n[0];counts['lines']+=n[1]
            if n[0]+n[1]:last=max(last,m['day'])
        if k in old and (old[k][4]>n[0] or old[k][5] and not n[1]):loss.append(k)
    removed=old.keys()-docs.keys()
    changed=sorted(k for k in old.keys()&docs.keys() if hashes[k]!=old[k][3])
    added=sorted(docs.keys()-old.keys())
    invalid=[rid for h,rid in prev.get('pins',{}).items() if h in pinned and rid!=pinned[h]]
    if (removed or loss or invalid) and not accept:
        atomic(private/'review.json',dump({'missing':sorted(removed),'less':loss,'stale':invalid}))
        raise ValueError('旧来源消失、转写减少或引文已改。旧版仍可用，先查 private/review.json')
    version=digest(dump([hashes,meta,sources,citations,'wf-3']))[:16]
    delta=dict(added=added,changed=changed,removed=sorted(removed))
    if not old:delta['added']=[]
    if (not added and not changed and not removed) and previous:
        delta=previous.get('delta',delta)
    s={**meta,'version':version,'built':previous['built'] if prev.get('version')==version else now()[:16].replace('T',' '),
       'counts':dict(counts),'last':last,'sources':sources,'citations':citations,'delta':delta}
    s['latest']=latest
    if (dt.datetime.now(CST).date()-dt.date.fromisoformat(last or '1970-01-01')).days>2:
        s['warnings'].insert(0,'最新可查会议为 '+(last or '未知')+'。之后的讨论可能尚未同步。')
    name='index-'+version;target=private/(name+'.sqlite')
    result=dict(version=version,last=last,counts=dict(counts),topics=len(s['topics']),citations=citations,
                new=len(added),changed=len(changed),reused=len(docs)-len(added)-len(changed))
    template=root/'desk.html'
    build_key=digest(Path(__file__).read_bytes()+Path(__file__).with_name('sources.py').read_bytes()+
                     (template.read_bytes() if template.exists() else b''))
    # A no-op run still verifies that the reader and the handoff pages exist and match.
    if prev.get('build')==build_key and s==previous and prev.get('exports') and all(
            (root/f).is_file() and digest((root/f).read_bytes())==h for f,h in prev['exports'].items()):
        return result
    with staging(private) as tmp:
        new=Path(tmp)/'staging.db'
        stage=Path(tmp)/'rendered'
        with contextlib.closing(sqlite3.connect(new)) as db:
            if prev:
                with current(root) as before:before.backup(db)
            else:
                db.executescript('''CREATE TABLE docs(id TEXT PRIMARY KEY,day TEXT,title TEXT,hash TEXT,asr INT,summary INT,note INT,issues TEXT,body TEXT,data BLOB);
                CREATE TABLE state(body TEXT);''')
            for k in removed:db.execute('delete from docs where id=?',(k,))
            refresh_format=db.execute('pragma user_version').fetchone()[0]!=2
            for k in list(docs) if refresh_format else added+changed:
                m=docs[k]
                rows=list(rows_from(m))
                body='\n'.join(norm(p[3])+'|'+norm(p[4]) for p in rows)
                item={key:m[key] for key in ('day','title','issues')}
                item.update(id=k,parts=rows)
                db.execute('insert or replace into docs values(?,?,?,?,?,?,?,?,?,?)',
                           (k,m['day'],m['title'],hashes[k],*sizes[k],dump(m['issues']),body,zlib.compress(dump(item).encode(),2)))
            db.execute('pragma user_version=2')
            db.execute('delete from state')
            db.execute('insert into state values(?)',(dump(s),))
            db.commit()
            if db.execute('pragma quick_check').fetchone()[0]!='ok': raise ValueError('索引损坏')
            for t in s['tasks']:
                for r in t['refs']:resolve(db,r)
            if len(details(db))!=len(docs):raise ValueError('计数不一致')
            export(stage,db,s,template)
        paths=sorted((f.relative_to(stage) for f in stage.rglob('*') if f.is_file()),key=lambda f:f.name=='WikiFruit.html')
        hashes_export={f.as_posix():digest((stage/f).read_bytes()) for f in paths}
        if refresh_format or previous!=s or prev.get('db')!=name or not target.exists():os.replace(new,target)
        backup=Path(tmp)/'backup';wrote=[]
        try:
            for f in paths:
                if (root/f).is_file():
                    buf=(root/f).read_bytes()
                    if digest(buf)==hashes_export[f.as_posix()]:continue
                    atomic(backup/f,buf)
                (root/f).parent.mkdir(parents=True,exist_ok=True)
                os.replace(stage/f,root/f)
                wrote.append(f)
            atomic(private/'current.json',dump(dict(db=name,version=version,pins=pinned,build=build_key,exports=hashes_export)))
        except BaseException:
            for f in reversed(wrote):
                if (backup/f).exists():os.replace(backup/f,root/f)
                else:(root/f).unlink(missing_ok=True)
            raise
    snapshot=private/'history'/(version+'.json')
    if not snapshot.exists():atomic(snapshot,dump(s))
    # Keep the current and one previous derived DB. Memory history is never pruned.
    keep={target}
    for f in sorted(private.glob('index-*.sqlite'),key=lambda p:p.stat().st_mtime,reverse=True):
        if f==target or not re.fullmatch(r'index-[0-9a-f]{16}\.sqlite',f.name):continue
        if len(keep)<2:keep.add(f)
        else:
            with contextlib.suppress(PermissionError):f.unlink()
    return result
def sync(root=ROOT,base=BASE,accept=False):
    with writer(root/'private'):
        pool,src=gather(base,root/'private',root)
        return store(root,pool,src,accept)
