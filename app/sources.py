"""One read-only view over DingTalk deliveries, historical exports and dated notes."""
from __future__ import annotations
import gzip, hashlib, json, re, unicodedata
from datetime import date
from pathlib import Path
if __package__:
    from .ingest import _clean, discover_local
else:
    from ingest import _clean, discover_local

ROOT = Path(__file__).resolve().parent
PRIVATE = ROOT / 'private'
def settings(root=ROOT):
    """Private opt-ins live outside the reusable application and public demo."""
    path = root/'settings.json'
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError:
        raise ValueError("settings.json 需要使用有效的 UTF-8 JSON 格式。") from None
    if not isinstance(data, dict):
        raise ValueError("settings.json 顶层需要是 JSON 对象。")
    return data

BASE = ROOT / 'inputs'
KINDS = {'summary':'听记摘要','asr':'转写','note':'手记','chat':'对话摘记'}
PREFIX = {k:k[0] for k in KINDS}
GROUPS = {'meeting':('asr','summary')}

def minutes_enabled():
    return settings().get('minutes_online') is True

def require_minutes():
    if not minutes_enabled():
        raise ValueError('在线听记默认关闭。如需只读接入，请先在工作目录的 settings.json 中启用 minutes_online。')

def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(',',':'),sort_keys=True)
def digest(value):
    return hashlib.sha256((value if isinstance(value,bytes) else value.encode('utf8'))).hexdigest()
def norm(value):
    text=unicodedata.normalize('NFKC',value).casefold()
    return re.sub(r'\s+', ' ',text).strip()
def mid(uid):
    return 'm'+digest(uid)[:12]
def fingerprint(p):
    return digest(dump([p['kind'],p['pid'],p['ms'],p['speaker'],p['text']]))
def ref(mid_, p):
    return mid_+'.'+PREFIX[p['kind']]+fingerprint(p)[:12]
def recovered(path):
    data=json.loads(gzip.decompress(path.read_bytes()))
    for i,m in enumerate(data['meetings']):
        parts=[]
        for key,kind in [('lines','asr'),('items','summary')]:
            for j,v in enumerate(m[key]):
                text=_clean(v['text'])
                if not text: continue
                loc=path.name+f'#/meetings/{i}/{key}/{j}'
                if kind=='asr':
                    loc+=f" ({m['source']} / page {v['page']} / index {v['pos']})"
                parts.append(dict(kind=kind, text=text,ms=v.get('start'),pid=str(v.get('pid',v.get('summaryLine',j))),
                                  speaker=_clean(v.get('speaker','')),loc=loc))
        yield dict(uid=m['id'],day=date.fromisoformat(m['date'][:10]).isoformat(),title=_clean(m['title']),parts=parts,issues=[])
def notes(folder):
    for f in sorted(folder.glob('*.md')):
        if f.is_symlink(): continue
        doc=f.read_text(encoding='utf-8-sig').splitlines()
        if not re.match(r'^\d{4}-\d{2}-\d{2}[-_]',f.name):
            raise ValueError('手记文件名使用 YYYY-MM-DD-标题.md '+f.name)
        day=date.fromisoformat(f.name[:10]).isoformat()
        title=doc[0][2:] if doc and doc[0].startswith('# ') else f.stem[11:]
        parts=[]
        for j,line in enumerate(doc,1):
            if not line.strip() or (j==1 and line.startswith('# ')): continue
            parts.append(dict(kind='chat' if f.stem.endswith('-chat') else 'note',
                              text=_clean(line),pid=str(j),ms=None,speaker='',loc=f'inbox/{f.name}:L{j}'))
        if parts: yield dict(uid='note/'+f.name,day=day,title=_clean(title),parts=parts,issues=[])
def reconcile(old,new):
    # Keep one representation per kind. Never merge same-day title lookalikes.
    if not old: return new
    problems=list(old['issues'])
    oldgroups={kind:[p for p in old['parts'] if p['kind']==kind] for kind in ('asr','summary')}
    for kind in oldgroups:
        latest=[p for p in new['parts'] if p['kind']==kind]
        if not latest: continue
        prior=oldgroups[kind]
        if not prior: oldgroups[kind]=latest;continue
        if kind=='summary' and latest[0]['loc'].startswith('recovered-'):
            continue  # Local fullSummary is not truncated to the reader's selection.
        if kind=='asr':
            byid={p['pid']:p for p in prior}
            disagree=any(p['pid'] in byid and p['text']!=byid[p['pid']]['text'] for p in latest)
            retained={p['pid'] for p in latest}
            missing=len(byid.keys()-retained)
            if disagree or missing:
                problems.append(f'不同来源的转写有差异，保留先前版本待复核（缺 {missing} 段）')
                continue
        oldgroups[kind]=latest
    if new['day']!=old['day'] and new['day'] and old['day']:
        problems.append('同一会议的日期有差异，需核对')
    problems = list(dict.fromkeys(problems+new['issues']))
    if oldgroups['asr']:
        problems = [msg for msg in problems if msg not in ('转写为空','无正文','转写为空、失败或分页不完整，待补录')
                    and not re.fullmatch('转写第 [0-9]+ 页读取失败',msg)]
    elif oldgroups['summary']:
        problems = [msg for msg in problems if msg!='无正文']
    return dict(uid=old['uid'],day=new['day'] or old['day'],title=new['title'] or old['title'],
                parts=oldgroups['asr']+oldgroups['summary'],issues=problems)
def gather(base=BASE,private=PRIVATE,root=ROOT,*,allow_empty=False):
    sources=[]; pool={}
    def pull(name,records):
        n=0
        for m in records:
            if not m['uid']: raise ValueError('缺少源 ID '+str(name))
            pool[m['uid']]=reconcile(pool.get(m['uid']),m);n+=1
        sources.append([name,n])
    if base.is_dir(): pull('本机听记导出',discover_local(base,cache=private/'cache'))
    for path in sorted(private.glob('recovered-*.json.gz')):pull(path.name,recovered(path))
    if any((private/'packs').glob('*.zip')):
        from packs import discover_packs
        pull('听记归档包',discover_packs(private/'packs'))
    if (private/'live').is_dir():
        from pull import discover_live
        pull('本机钉钉增量',discover_live(private/'live'))
    pull('手记及对话',notes(root/'inbox'))
    if not pool and not allow_empty:
        raise ValueError('尚无输入，请先在 inbox 下添加 YYYY-MM-DD-标题.md 手记。')
    return pool,sources
