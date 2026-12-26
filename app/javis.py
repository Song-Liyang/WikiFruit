"""Evidence-first question answering for local use. No calls to a model service."""
from __future__ import annotations
from collections import Counter
import datetime as dt
import re

import engine as E
import retrieve as R
from sources import KINDS, norm

# Prefer the longest complete name. Related terms are not aliases.
def vocabulary(state, text):
    surface=norm(text)
    names=[]
    for term in state['terms']:
        for raw in [term['name'],*term['aliases'],*term['hidden']]:
            word=norm(raw)
            if len(word)>1 and R.contains(word,surface):
                names.append((word,term))
    found=[]
    for word,term in sorted(names,key=lambda x:(-len(x[0]),surface.index(x[0]))):
        if any(word in v['matched'] or v['id']==term['id'] for v in found):continue
        found.append(dict(id=term['id'],name=term['name'],matched=word,note=term['note']))
    return found


def fragments(q):
    pieces=re.findall(r'[a-z0-9]+(?:[.-][a-z0-9]+)*|[\u3400-\u9fff]+',norm(q))
    return {x for w in pieces if len(w)>1 for x in (
        [w] if w.isascii() else [w[i:i+k] for k in (2,3,4) for i in range(len(w)-k+1)])}


def pick(state,q,limit=4):
    names=vocabulary(state,q)
    target={x['id'] for x in names}
    rest=norm(q)
    for name in names:rest=rest.replace(name['matched'],' ')
    rest=re.sub(r'帮我|请问|今天|最近|这次|上次|昨天|一下|什么|怎么|是不是|有没有|是否|现在|为什么|知道|时候|可以|我们|需要|哪些|到底|准备|下次|说过|进展|情况|之前|后来|还有|问题|目前|关于|已经|会议|讨论|变化|原话|记得|结论|会前|材料|结果如何|最新',' ',rest)
    words=fragments(rest)
    words={v for v in words if v not in ('了吗','了么','的是','能否','怎样','哪里','事情','相关','如何','当时','多久')}
    counts=Counter()
    for t in state['topics']:
        sample=norm(t['title']+' '+t['summary']+' '+' '.join(s['title']+' '+s['text'] for s in t['sections']))
        counts.update(w for w in words if R.contains(w,sample))
    def overlap(txt):
        return sum(min(len(w),5)/(1+counts[w]*.25) for w in words if R.contains(w,txt))
    ranked=[]
    for t in state['topics']:
        head=norm(t['title']);brief=norm(t['summary'])
        match=len(set(t['terms']) & target)
        direct=sum(any(R.contains(norm(w),head) for w in (v['name'],v['matched'])) for v in names)
        score=match*4+direct*5+2*overlap(head)+overlap(brief)
        if norm(t['id'])==norm(q):score+=70
        sections=[]
        for i,s in enumerate(t['sections']):
            body=norm(s['title']+' '+s['text'])
            v=overlap(body)+overlap(norm(s['title']))+sum(
                any(R.contains(norm(w),body) for w in (n['name'],n['matched'])) for n in names)*2
            sections.append((v+i/max(len(t['sections']),1)*.8,i,s))
        if not sections:continue
        sections.sort(reverse=True)
        score+=sections[0][0]
        if names and not match and not direct and not any(
                R.contains(norm(n['name']),brief+' '+norm(sections[0][2]['text'])) for n in names):
            continue
        if score<2.15:continue
        best=sections[0]
        picks=[best]
        if len(sections)>1:
            recent=next((x for x in sections if x[1]==len(t['sections'])-1),None)
            if sections[1][0]>=1.5 or recent!=best and recent[0]>1:
                picks.append(recent if recent!=best and recent[0]>=sections[1][0]*.7 else sections[1])
        ranked.append((score,t['updated'],t['id'],t,[x[2] for x in sorted(picks,key=lambda a:a[1])]))
    ranked.sort(reverse=True)
    return names,words,ranked[:limit]


def pins(db,refs):
    result=[]
    for rid in refs:
        m,j=E.resolve(db,rid)
        p=m['parts'][j]
        result.append(dict(ref=rid,title=m['title'],day=m['day'],kind=p[1],time=E.stamp(p[2]),speaker=p[3]))
    return result


def answer(db, question, *, limit=5, kind='', since='', until='9999'):
    q=question.strip()
    if not q or len(q)>300:raise ValueError('问题长度为 1 至 300 字')
    state=E.state(db)
    names,words,ranked=pick(state,q)
    label='时间范围内的原始材料' if since or until!='9999' or kind else '有出处的专题'
    if since or until!='9999' or kind:ranked=[]
    result=dict(question=q,version=state['version'],through=state['last'],matches=names,
                focus=[],topics=[],sections=[],tasks=[],sources=[],query='',label=label)
    if re.search('待办|到期|提醒|未决|没定|待核对|有哪些事',q) and not names and not ranked:
        result.update(label='本人事项',tasks=[t for t in state['tasks'] if t['state'] in ('review','open')])
        return result
    if re.search('最近在想|最近关注|上次停在|接着上次|继续上次|有什么变化|上回停在',q) and not names:
        result.update(label='近期关注',focus=state['focus'],
            topics=[dict(id=t['id'],title=t['title'],summary=t['summary'],updated=t['updated'])
                    for t in state['topics'][:5]],tasks=[t for t in state['tasks'] if t['state']=='open'])
        return result
    for score,day,key,t,sections in ranked:
        result['topics'].append(dict(id=key,title=t['title'],summary=t['summary'],updated=day))
    if ranked:
        best=ranked[0]
        for section in best[4]:
            places=pins(db,section['refs'])
            result['sections'].append(dict(title=section['title'],text=section['text'],refs=places,
                                        day=max(x['day'] for x in places)))
        result['sections'].sort(key=lambda x:x['day'])
    anchor=' '.join(x['name'] for x in names[:2])
    if not anchor:
        remaining=re.sub(r'请问|我想问|帮我找|查一下|发生了什么|上次|有没有|有什么|现在|最近|到底|当时|最新|进展|怎样|如何|怎么|哪次|什么|[呢啊吗了？?，。！]',' ',q)
        anchor=' '.join(v for v in remaining.split()[:6] if len(v)>1) or q
    extra=sorted((w for w in words if len(w)>=2 and not w.isdigit() and w not in norm(anchor)),
                 key=lambda w:(-len(w),norm(q).find(w)))
    if ranked:
        t=ranked[0][3]
        body=norm(t['title']+' '+t['summary']+' '+' '.join(s['text'] for s in ranked[0][4]))
        extra=[w for w in extra if R.contains(w,body)]
    if not names and ranked:
        title=norm(ranked[0][3]['title'])
        candidate=next((x for x in sorted(words,key=lambda v:(-len(v),v)) if x in title),None)
        if candidate:anchor=candidate
    opts=dict(limit=limit,kind=kind,since=since,until=until,per=1)
    precise=anchor
    if names and extra and len(anchor)+len(extra[0])<285:
        precise=anchor+' '+extra[0]
    records=R.lookup(db,precise,**opts)
    if not records['hits'] and precise!=anchor:
        records=R.lookup(db,anchor,**opts)
    if not records['hits'] and not names and extra and ranked:
        records=R.lookup(db,extra[0],**opts)
    result.update(sources=records['hits'],query=records['query'],matched=records['matched'],
                  families=records['families'])
    if ranked and records['hits']:
        recent=R.lookup(db,records['query'],order='time',limit=2,per=1)
        result['newer']=[x for x in recent['hits'] if x['day']>ranked[0][1]
                                 and x['origin']=='meeting']
    for t in state['tasks']:
        if t['state'] not in ('open','review'):continue
        body=norm(t['title']+' '+t['note'])
        direct=any(R.contains(norm(n['name']),body) or R.contains(n['matched'],body) for n in names)
        if direct or any(R.contains(w,body) for w in words if len(w)>=3) or any(
                ref in t['refs'] for r in ranked[:2] for s in r[4] for ref in s['refs']):
            result['tasks'].append(t)
    if not ranked:result['label']='原始记录线索' if result['sources'] else '暂无直接依据'
    return result


def render(result):
    lines=[f"Javis · {result['label']} · 会议截至 {result['through'] or '无'} · {result['version']}"]
    for x in result['focus']:lines.append('- '+x)
    if result['topics']:
        lead=result['topics'][0]
        lines.extend(['',lead['title']+' 〔'+lead['id']+'〕',lead['summary']])
        for sec in result['sections']:
            lines.extend(['',sec['day']+' · '+sec['title'],sec['text']])
            for p in sec['refs']:
                lines.append(f"  {p['day']} · {p['title']} · {KINDS[p['kind']]} {p['time']} [{p['ref']}]")
    if result.get('newer'):
        lines.extend(['','另有较新的相关线索，尚待核对是否改变上述判断。'])
        for h in result['newer']:lines.append(h['day']+' '+h['title']+' ['+h['id']+']')
    for t in result['tasks']:
        lines+=['',('已确认' if t['state']=='open' else '待核对')+' · '+t['title'],t['note']]
    if result['sources']:
        lines+=['','可回查的资料 · '+result['query']]
        for h in result['sources']:
            lines.append(h['day']+' · '+h['title']+' ['+h['id']+']')
            for p in h['passages']:lines.append('  '+KINDS[p['kind']]+' '+p['time']+' '+p['text']+' ['+p['ref']+']')
    if len(lines)==1:lines.append('当前资料里没有找到可用证据。可用更短的项目名或原句重查。')
    return '\n'.join(lines)
