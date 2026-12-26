import json, unittest, hashlib
from pathlib import Path
if __package__:
    from .test_support import Scratch
else:
    from test_support import Scratch
import engine as E
from sources import mid, ref, dump, reconcile
from fruit import agenda, mark, verification, triage
from retrieve import lookup,view

def meeting(key='one',day='2024-12-01'):
    return {'uid':key,'day':day,'title':'例会','issues':[],'parts':[
      dict(pid='987654321987654321',kind='asr',ms=83000,text='纸周夜读在讨论 cross stitch。',speaker='值班员',loc='test.json#/0'),
      dict(pid='2',kind='asr',ms=103000,text='书签明天再确认。',speaker='读者',loc='test.json#/1'),
      dict(pid='3',kind='summary',ms=None,text='已经决定。',speaker='',loc='test.json#/2')]}

class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.t=Scratch()
        self.root=r=Path(self.t.name)
        self.pool={'one':meeting()}
        self.rid=ref(mid('one'),self.pool['one']['parts'][0])
        E.atomic(r/'memory/context.json',dump({'terms':[dict(id='club',name='纸舟夜读',aliases=[],hidden=['纸周夜读'],related=[],note='检索变体')]}))
        E.atomic(r/'desk.html','start __WIKIFRUIT_DATA__ end')
        self.initial=self.store()
    def tearDown(self):self.t.cleanup()
    def store(self):
        with E.writer(self.root/'private'):return E.store(self.root,self.pool,[['demo',len(self.pool)]])
    def test_two_anchors_one_paragraph(self):
        specs=[dict(uid='one',quote=q,kind='asr') for q in ('在讨论','cross')]
        E.atomic(self.root/'memory/double.json',dump([dict(id='demo',title='主题',summary='讨论',
            updated=self.pool['one']['day'],sections=[dict(title='依据',text='演示',refs=specs)])]))
        self.assertEqual(self.store()['citations'],1)
        self.assertEqual(verification(self.root)['citations'],1)
    def test_chinese_and_english(self):
        with E.current(self.root) as db:
            self.assertEqual(lookup(db,'纸舟夜读 书签')['matched'],1)
            self.assertEqual(lookup(db,'纸舟夜读',literal=True)['matched'],0)
            self.assertEqual(lookup(db,'OSS',literal=True)['matched'],0)
            self.assertEqual(lookup(db,'值班员')['matched'],1)
            self.assertEqual(lookup(db,'已经决定',kind='asr')['matched'],0)
            self.assertEqual(lookup(db,'例会',since='2024-12-02')['matched'],0)
            self.assertEqual(len(view(db,self.rid)['parts']),2)
            self.assertEqual(view(db,self.rid)['parts'][0]['time'],'00:01:23')
            self.assertEqual(view(db,self.rid)['parts'][0]['pid'],'987654321987654321')
    def test_noop_and_corruption_repair(self):
        file=self.root/'WikiFruit.html';original=file.read_bytes()
        first=self.store()
        self.assertEqual(first['version'],self.initial['version'])
        self.assertEqual(first['reused'],1)
        self.assertEqual(file.read_bytes(),original)
        file.write_text('bad')
        self.store()
        self.assertEqual(file.read_bytes(),original)
        self.assertEqual(verification(self.root)['verified'],3)
    def test_missing_or_short_source(self):
        self.pool['one']['parts'].pop(0)
        with self.assertRaises(ValueError):self.store()
        self.pool={}
        with self.assertRaises(ValueError):self.store()
        with E.current(self.root) as db:self.assertEqual(E.state(db)['version'],self.initial['version'])
    def test_altered_quote_stops_before_publish(self):
        E.atomic(self.root/'memory/test.json',dump([dict(id='topic',title='知识',summary='项目',updated='2024-12-01',
                 sections=[dict(title='变化',text='测试',refs=[dict(uid='one',quote='在讨论',kind='asr')])])]))
        self.store();old=(self.root/'WikiFruit.html').read_bytes()
        self.pool['one']['parts'][0]['text']+='变更'
        with self.assertRaises(ValueError):self.store()
        self.assertEqual((self.root/'WikiFruit.html').read_bytes(),old)
    def test_append_versions_and_late_record(self):
        E.revise(self.root,'desk','状态','新近结论',[self.rid],self.initial['version'],'最近状态','示例',['club'])
        self.pool['two']=meeting('two','2024-10-01')
        v=self.store()['version']
        with self.assertRaises(ValueError):E.revise(self.root,'desk','过期','说明',[self.rid],self.initial['version'])
        E.revise(self.root,'desk','旧记录','旧结论',[ref(mid('two'),self.pool['two']['parts'][0])],v,'过时摘要')
        self.store()
        with E.current(self.root) as db:
            t=E.state(db)['topics'][0]
            self.assertEqual(t['summary'],'最近状态')
            self.assertEqual(t['sections'][-1]['text'],'新近结论')
    def test_reminders_held_then_sent_once(self):
        r=self.root
        pending=E.change(r,'x','review',title='还要问')
        self.assertFalse(agenda(r)['due'])
        with self.assertRaises(ValueError):E.change(r,'x','open',owner='本人',due='2001-01-01')
        opened=E.change(r,'x','open',owner='本人',due='2001-01-01',expect=pending['event'])
        other=E.change(r,'y','open',owner='本人',title='待办',due='2001-01-01')
        status=self.store()
        self.assertEqual(len(agenda(r)['due']),2)
        mark(r,status['version'],[opened['event']])
        self.assertEqual(agenda(r)['due'],[other])
        with self.assertRaises(ValueError):E.change(r,'y','done',expect=other['event'])
        E.change(r,'y','cancelled',reason='用户撤销',expect=other['event'])
        self.assertFalse(agenda(r)['due'])
        self.assertEqual(len(list((r/'memory/actions').glob('*.json'))),4)
    def test_meeting_ids_and_incremental_review(self):
        r=self.root;mark(r,self.initial['version'],[])
        self.pool['two']=meeting('two')
        self.pool['three']=meeting('three')
        result=self.store()
        self.assertEqual((result['new'],result['reused']),(2,1))
        self.assertEqual(triage(r)['unread'],2)
        self.assertEqual(len(agenda(r)['new']),2)
        mark(r,result['version'],[],[mid('two')])
        self.assertEqual(agenda(r)['new'][0]['id'],mid('three'))
        self.assertEqual(len(agenda(r)['new']),1)
    def test_same_id_conflict(self):
        a=meeting();b=meeting()
        b['parts'][0]['text']='相反的说法'
        merged=reconcile(a,b)
        self.assertTrue(merged['issues'])
        self.assertEqual(merged['parts'][0],a['parts'][0])
    def test_invalid_template_preserves_preceding_outputs(self):
        old=(self.root/'NOW.md').read_bytes()
        E.atomic(self.root/'desk.html','corrupt')
        self.pool['two']=meeting('two')
        with self.assertRaises(ValueError):self.store()
        self.assertEqual((self.root/'NOW.md').read_bytes(),old)
        with E.current(self.root) as db:self.assertEqual(len(E.details(db)),1)
if __name__=='__main__':unittest.main()
