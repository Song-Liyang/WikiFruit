"""Exact retrieval across one or many utterances, with audited name expansion."""
from __future__ import annotations
import collections, re, functools
from engine import state,fetch,resolve,stamp
from sources import norm,KINDS,GROUPS,PREFIX

def expand(terms,query,literal=False):
    phrases={norm(w) for term in terms for w in [term['name'],*term['aliases'],*term['hidden']]}
    parts=[norm(query)] if norm(query) in phrases else list(dict.fromkeys(norm(x) for x in query.split() if norm(x)))
    if not parts or len(parts)>12 or len(query)>300:raise ValueError('请输入 1–12 个关键词，可用空格分开')
    sets=[]
    for q in parts:
        v=[q]
        if not literal:
            for term in terms:
                labels=[norm(w) for w in [term['name'],*term['aliases'],*term['hidden']]]
                if q in labels:
                    v+=labels;break
        sets.append(list(dict.fromkeys(v)))
    return sets

@functools.lru_cache(256)
def short_pattern(word):
    if re.fullmatch('[a-z0-9]{1,4}',word):
        return re.compile(r'(?<![a-z0-9])'+re.escape(word)+r'(?![a-z0-9])')
def contains(word,body):
    if word not in body:return False
    p=short_pattern(word)
    return not p or bool(p.search(body))

def highlight(text,vocab,width=135):
    if len(text)<=width:return text
    folded=norm(text);at=min((folded.index(w) for w in vocab if w in folded),default=0)
    pos=0
    for i,c in enumerate(text):
        pos+=len(norm(c))
        if pos>=at:break
    start=max(0,i-width//3)
    return ('…' if start else '')+text[start:start+width]+('…' if start+width<len(text) else '')
def lookup(db,query,*,since='',until='9999',limit=10,literal=False,kind='',only_title=False,order='score',per=2,diverse=True):
    s=state(db)
    groups=expand(s['terms'],query,literal)
    allowed=GROUPS.get(kind,(kind,)) if kind else tuple(KINDS)
    def matches(string):
        return [{v for v in g if contains(v,string)} for g in groups]
    def hit(string):return all(any(contains(v,string) for v in g) for g in groups)
    topics=[];support={};guides=[]
    for t in s['topics']:
        if not since<=t['updated']<=until:continue
        hay=norm(' '.join([t['title'],t['summary'],*(q['title']+q['text'] for q in t['sections'])]))
        if not hit(hay) or only_title:continue
        topics.append([t['id'],t['title'],t['summary']])
        if literal:continue
        for i,sec in enumerate(t['sections']):
            piece=norm(sec['title']+' '+sec['text'])
            if not any(matches(piece)):continue
            match=sum(contains(g[0],piece) for g in groups)
            weight=3*match+5*hit(piece)+2*hit(norm(sec['title']))+i/len(t['sections'])
            selected=[]
            for rid in sec['refs']:
                k=rid.partition('.')[0]
                if kind and rid.split('.')[1][0] not in {PREFIX[t] for t in allowed}:continue
                selected.append(rid)
                support[k]=max(support.get(k,0),weight)
            if selected:guides.append((weight,t['id'],sec['title'],selected))
    meetings=[]
    sql='select id,day,title,body,asr,summary,note from docs where day between ? and ?'
    for key,day,title,body,a,b,n in db.execute(sql,(since,until)):
        head=norm(title)
        if only_title:body=''
        if not hit(head+'\n'+body):continue
        if kind and not {'asr':a,'summary':b,'meeting':not n}.get(kind,n):continue
        if kind and kind!='meeting':
            rows=[p for p in fetch(db,key)['parts'] if p[1] in allowed]
            if not rows:continue
            body='' if only_title else '\n'.join(norm(p[3])+'|'+norm(p[4]) for p in rows)
            if not hit(head+'\n'+body):continue
        score=sum(15*contains(g[0],head)+7*any(contains(w,head) for w in g)+12*contains(g[0],body)+
                  min(5,sum(body.count(w) for w in g if contains(w,body))) for g in groups)+support.get(key,0)
        if len(groups)==1 and head==groups[0][0]:score=100
        if n and not kind:score-=4
        meetings.append((score,day,title,key,a,b,n))
    if order=='time':meetings.sort(key=lambda x:(x[1],x[0],x[3]),reverse=True)
    elif order=='old':meetings.sort(key=lambda x:(x[1],-x[0],x[3]))
    else:meetings.sort(key=lambda x:(x[0],x[1],x[3]),reverse=True)
    families=collections.Counter()
    picks=[];seen_types=set()
    for row in meetings:
        key,n=row[3],row[6]
        family='notes' if n else 'meeting'
        families[family]+=1
        if family not in seen_types:
            picks.append(row);seen_types.add(family)
    if diverse and order=='score' and not kind and limit>1:
        # Include a top result for each matching source before filling by score.
        first={x[3] for x in picks}
        meetings=picks+[row for row in meetings if row[3] not in first]
    hits=[]
    for score,day,title,key,a,b,n in meetings[:limit]:
        m=fetch(db,key)
        candidates=[]
        for i,p in enumerate(m['parts']):
            if p[1] not in allowed:continue
            body=norm(p[3])+'|'+norm(p[4]);matched=matches(body)
            groups_hit={j for j,h in enumerate(matched) if h}
            if not groups_hit:continue
            direct=sum(contains(g[0],body) for g in groups)
            rank=6*len(groups_hit)+direct*3+2*(p[1]=='asr')+min(len(body),100)/100
            candidates.append((rank,-i,groups_hit,set().union(*matched),p))
        passages=[];seen=set()
        while candidates and len(passages)<per:
            best=max(candidates,key=lambda x:(len(x[2]-seen),x[0],x[1]))
            candidates.remove(best);seen|=best[2]
            p=best[-1]
            passages.append(dict(ref=p[0],kind=p[1],time=stamp(p[2]),speaker=p[3],
                                 text=highlight(p[4],best[3]),matches=sorted(best[3])))
        hits.append(dict(id=key,day=day,title=title,asr=a,summary=b,note=n,origin=m['parts'][0][1] if n else 'meeting',issues=m['issues'],passages=passages,
                         title_only=not passages and per>0))
    evidence=[];used=set()
    if not literal and not only_title and not since and until=='9999' and not kind:
        for weight,k,title,ids in sorted(guides,reverse=True):
            if k in used:continue
            used.add(k)
            evidence.append(dict(id=k,title=title,refs=ids[:6]))
            if len(evidence)>=3:break
    return dict(query=query,version=s['version'],through=s['last'],families=dict(families),terms=groups,topics=topics,matched=len(meetings),hits=hits,guides=evidence)
def render(r):
    lines=[f"会议正文截至 {r['through']}  ·  版本 {r['version']}  ·  匹配 {r['matched']} 份，显示 {len(r['hits'])} 份"]
    if r.get('families'):
        lines.append('本机命中  '+'  ·  '.join(f"{name} {r['families'].get(k,0)}" for k,name in
            [('meeting','听记'),('notes','手记与其他摘记')]))
    expanded=[' / '.join(x) for x in r['terms'] if len(x)>1]
    if expanded:lines.append('含检索变体，需结合语境判定  '+' | '.join(expanded))
    for k,name,summary in r['topics']:lines.append(f'专题 [{k}] {name}\n  {summary}')
    for g in r.get('guides',[]):
        lines.append("  专题引文（供回查） "+g['title']+"  "+"  ".join(g['refs']))
    for h in r['hits']:
        what=KINDS.get(h.get('origin'),'摘记') if h['note'] else ('有转写' if h['asr'] else ('仅摘要' if h['summary'] else '仅目录'))
        lines.append(f"\n{h['day']} · {h['title']} · {what} [{h['id']}]")
        for p in h['passages']:
            label=KINDS[p['kind']]+(' '+p['time'] if p['time']!='—' else '')+' '+p['speaker']
            lines.append(f"  [{p['ref']}] {label.strip()}  {p['text']}")
        if h.get('title_only'):lines.append('  只命中标题，没有匹配的正文。')
    if not r['hits']:lines.append('原始记录没有直接匹配这些检索词。可沿上方专题引文核对不同表述。' if r.get('guides') else '资料范围内无匹配记录。可改用短关键词，不能据此断定事情没有发生。')
    return '\n'.join(lines)
def view(db,token,around=3,offset=0,limit=25,kind=''):
    if '.' in token:
        m,i=resolve(db,token);kind=m['parts'][i][1]
        rows=[p for p in m['parts'] if p[1]==kind]
        at=next(i for i,p in enumerate(rows) if p[0]==token)
        offset=max(0,at-around)
        rows=rows[offset:at+around+1]
    else:
        m=fetch(db,token)
        rows=[p for p in m['parts'] if not kind or p[1]==kind][offset:offset+limit]
    return dict(id=m['id'],day=m['day'],title=m['title'],issues=m['issues'],offset=offset,
                parts=[dict(ref=r,kind=k,time=stamp(ms),speaker=who,text=text,pid=pid,loc=loc) for r,k,ms,who,text,pid,loc in rows])
def render_view(m):
    out=[m['day']+' · '+m['title']+' ['+m['id']+']',*m['issues']]
    for p in m['parts']:
        out.append(f"[{p['ref']}] {KINDS[p['kind']]} {p['time']} {p['speaker']}  {p['text']}\n  ↳ {p['loc']}  #{p['pid']}")
    return '\n'.join(out)
