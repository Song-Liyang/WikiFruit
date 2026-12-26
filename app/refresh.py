"""Read available minutes, keep a separate sync receipt, regenerate local views."""
import sys, json
from engine import ROOT, PRIVATE, now, sync, atomic, read
from fruit import pull,triage
from sources import require_minutes

def run():
    require_minutes()
    at=now();receipt=read(PRIVATE/'health.json',{})
    result={'checked':at,'last_online_success':receipt.get('last_online_success'),'batches':[]}
    try:
        # Never loop on an identical unsuccessful batch.
        for _ in range(6):
            batch=pull();result['batches'].append(batch)
            if not batch['remaining'] or not batch['saved'] or batch['failed']:break
        result['online']=batch['status']
        if batch['status'] in ('ok','idle'):result['last_online_success']=now()
        if batch['status']=='partial':result['error']='有场次等待补录，详情见本机同步记录。'
        if batch['status']=='failed':result['error']='本批未取到可用的会议详情。'
    except (RuntimeError,ValueError,OSError) as e:
        result.update(online='blocked',error=str(e))
    try:
        local=sync()
        result.update(local=local,unread=triage()['unread'])
    except (RuntimeError,ValueError,OSError) as e:
        result.update(local_error=str(e))
    result['change_in_health']=any(receipt.get(k)!=result.get(k) for k in
        ('online','error','local_error'))
    atomic(PRIVATE/'health.json',json.dumps(result,ensure_ascii=False,indent=2))
    return result
def main():
    try:r=run()
    except ValueError as exc:
        print(str(exc),file=sys.stderr)
        return 1
    if r.get('error'):print('听记同步未完成。'+r['error'])
    if r.get('local_error'):print('本机未发布新版。'+r['local_error']);return 1
    local=r['local']
    print('本机会议正文截至',local['last'],'· 新增记录',local['new'],'· 变更记录',local['changed'],'· 待审阅',r['unread'])
    print('版本',local['version'],'·',ROOT/'WikiFruit.html')
    if not r.get('error'):print('本次已检查钉钉可用目录。')
    return 2 if r.get('error') else 0
if __name__=='__main__':sys.exit(main())
