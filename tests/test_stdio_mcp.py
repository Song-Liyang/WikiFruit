"""Real stdin/stdout process tests. Builds a disposable, synthetic, offline store."""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import unittest
import zlib
from pathlib import Path


if __package__:
    from .test_support import Scratch
else:
    from test_support import Scratch
HERE = Path(__file__).resolve().parents[1] / 'app'
CURRENT = '2026-07-28'
PREFIX = 'io.modelcontextprotocol/'
REF = 'm000000000000.a000000000004'
SENTINEL = 'NEVER_RETURN_STORAGE_FIELDS'


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def request(i, method, modern=True, **params):
    if modern:
        params['_meta'] = {PREFIX+'protocolVersion': CURRENT, PREFIX+'clientCapabilities': {}}
    obj = {'jsonrpc': '2.0', 'method': method, 'params': params}
    if i is not None:
        obj['id'] = i
    return obj


def tool(i, name, modern=True, **args):
    return request(i, 'tools/call', modern, name=name, arguments=args)


def fake_store(folder, version='v1'):
    """Fixture has more than five meetings, a long passage and private metadata."""
    folder.mkdir(exist_ok=True)
    state = dict(
        version=version, last='2024-11-30', built='2024-12-01 06:00',
        counts={'total': 9}, warnings=['测试资料存在遗漏'], sources=[SENTINEL],
        terms=[dict(id='kiwi', name='Kiwi', aliases=['猕猴桃'], hidden=['机尾果'])],
        topics=[dict(id='review', title='Kiwi 评审', updated='2024-11-30',
                     summary='总结本周进展', private=SENTINEL,
                     sections=[dict(title=f'第 {n} 节', text='讨论记录', refs=[REF]) for n in range(7)])],
        tasks=[dict(id='proof', title='Kiwi 评审', owner='主持人', due='', state='review',
                    note='核对会议纪要', reason='', refs=[REF], private=SENTINEL)])
    db = sqlite3.connect(folder/(version+'.sqlite'))
    try:
        db.execute('create table state(body text)')
        db.execute('insert into state values(?)', (encode(state),))
        db.execute('create table docs(id text primary key,day text,title text,body text,'
                   'asr int,summary int,note int,data blob)')
        for i in range(9):
            key = 'm'+str(i).zfill(12)
            day = f'2024-11-{30-i:02}'
            title = '项目例会'+str(i)
            parts = [[f'{key}.a{j:012}', 'asr', 60000+j*1000, '主持人' if j == 2 else '同事',
                      '机尾果'+'补充说明'*1500 if j == 4 else f'测试段落 {j}', SENTINEL, SENTINEL]
                     for j in range(9)]
            parts.append([key+'.s000000000000', 'summary', None, '', '这是新的 AI 摘要', SENTINEL, SENTINEL])
            m = dict(id=key, title=title, day=day, parts=parts, issues=[])
            body = '\n'.join(p[3]+'|'+p[4] for p in parts).casefold()
            db.execute('insert into docs values(?,?,?,?,?,?,?,?)',
                       (key, day, title, body, 9, 1, 0, zlib.compress(encode(m))))
        db.commit()
    finally:
        db.close()
    (folder/'current.json').write_bytes(encode({'db': version}))


class StdioTest(unittest.TestCase):
    def setUp(self):
        tmp = Scratch()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / '离线工作台'
        self.root.mkdir()
        for name in ('stdio_mcp', 'engine', 'retrieve', 'sources', 'ingest'):
            shutil.copyfile(HERE/(name+'.py'), self.root/(name+'.py'))
        self.private = self.root/'private'
        fake_store(self.private)
        self.command = [sys.executable, '-B', '-X', 'utf8', str(self.root/'stdio_mcp.py')]

    def run_messages(self, *lines):
        payload = b''.join((x if isinstance(x, bytes) else encode(x))+b'\n' for x in lines)
        proc = subprocess.run(self.command, cwd=self.root.parent, input=payload,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, b'')
        self.assertNotIn(SENTINEL.encode(), proc.stdout)
        rows = []
        for line in proc.stdout.split(b'\n'):
            if not line:
                continue
            self.assertLess(len(line), 65536)
            obj = json.loads(line.decode('utf-8'))
            if isinstance(obj, list):
                rows.append(obj)
                continue
            self.assertEqual(obj['jsonrpc'], '2.0')
            if 'structuredContent' in obj.get('result', {}):
                result = obj['result']
                self.assertEqual(result['structuredContent'], json.loads(result['content'][0]['text']))
                self.assertLessEqual(len(encode(result['structuredContent'])), 24576)
            rows.append(obj)
        return rows

    def snapshot(self):
        return {p.name: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                for p in self.private.iterdir()}

    def test_stateless_tools_and_immutable_files(self):
        before = self.snapshot()
        msgs = self.run_messages(
            request('discover', 'server/discover'), request(1, 'tools/list'),
            tool(2, 'wf_status'), tool(3, 'wf_search', query='猕猴桃 主持人', limit=5),
            tool(4, 'wf_context', ref=REF, around=3), tool(5, 'wf_topic', id='review'),
            tool(6, 'wf_task', id='proof'), tool(7, 'wf_topic', id='review', section=7))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(msgs), 8)
        results = {row['id']: row['result'] for row in msgs}
        self.assertIn(CURRENT, results['discover']['supportedVersions'])
        for result in results.values():
            self.assertEqual(result['resultType'], 'complete')
            self.assertEqual(result['_meta'][PREFIX+'serverInfo']['name'], 'wikifruit')
        for key in ('discover', 1):
            self.assertEqual(results[key]['cacheScope'], 'private')
            self.assertEqual(results[key]['ttlMs'], 0)
        tools = results[1]['tools']
        self.assertEqual(len(tools), 5)
        for spec in tools:
            self.assertTrue(spec['annotations']['readOnlyHint'])
            self.assertFalse(spec['annotations']['openWorldHint'])
            self.assertFalse(spec['inputSchema']['additionalProperties'])
        data = {i: results[i]['structuredContent'] for i in range(2, 8)}
        self.assertEqual(data[2]['pending_count'], 1)
        self.assertEqual(data[3]['matched'], 9)
        self.assertEqual(len(data[3]['hits']), 5)
        first = data[3]['hits'][0]['passages']
        self.assertEqual(len(first), 2)
        self.assertIn(REF, {p['ref'] for p in first})
        self.assertTrue(data[3]['alias_expansion'])
        parts = data[4]['parts']
        self.assertEqual(len(parts), 7)
        self.assertEqual(parts[3]['ref'], REF)
        self.assertEqual(parts[3]['time'], '00:01:04')
        self.assertEqual(len(parts[3]['text']), 1500)
        self.assertTrue(all(p['kind'] == 'asr' for p in parts))
        self.assertEqual(len(data[5]['sections']), 5)
        self.assertEqual(data[5]['section_count'], 7)
        self.assertEqual(data[6]['state'], 'review')
        self.assertEqual(data[7]['sections'][0]['section'], 7)

    def test_lookup_scope_and_empty_results(self):
        rows = self.run_messages(
            tool(1, 'wf_search', query='猕猴桃', literal=True),
            tool(2, 'wf_search', query='猕猴桃', kind='summary'),
            tool(3, 'wf_search', query='猕猴桃', since='2024-11-29', until='2024-11-30', order='old'),
            tool(4, 'wf_context', ref=REF, around=0))
        data = {row['id']: row['result']['structuredContent'] for row in rows}
        self.assertEqual(data[1]['matched'], 0)
        self.assertEqual(data[2]['matched'], 0)
        self.assertEqual(data[3]['matched'], 2)
        self.assertEqual(data[3]['hits'][0]['day'], '2024-11-29')
        self.assertEqual(data[3]['topics'][0]['id'], 'review')
        self.assertEqual(data[3]['tasks'][0]['id'], 'proof')
        self.assertEqual(len(data[4]['parts']), 1)

    def test_legacy_clients(self):
        for version in ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05'):
            with self.subTest(version=version):
                rows = self.run_messages(
                    request(1, 'initialize', False, protocolVersion=version, capabilities={},
                            clientInfo={'name': 'test', 'version': '1'}),
                    request(None, 'notifications/initialized', False),
                    request(2, 'ping', False), request(3, 'tools/list', False),
                    tool(4, 'wf_status', False))
                self.assertEqual(len(rows), 4)
                self.assertEqual(rows[0]['result']['protocolVersion'], version)
                self.assertEqual(rows[1]['result'], {})
                self.assertEqual(len(rows[2]['result']['tools']), 5)
                self.assertNotIn('resultType', rows[3]['result'])
                self.assertEqual('structuredContent' in rows[3]['result'], version >= '2025-06-18')

    def test_batch_only_for_march_2025(self):
        batch = [request(2, 'ping', False), tool(3, 'wf_status', False),
                 request(None, 'notifications/initialized', False)]
        rows = self.run_messages(
            request(1, 'initialize', False, protocolVersion='2025-03-26'), batch)
        self.assertEqual(len(rows), 2)
        self.assertEqual([obj['id'] for obj in rows[-1]], [2, 3])
        self.assertFalse(rows[-1][1]['result']['isError'])
        modern, = self.run_messages([request(1, 'ping')])
        self.assertEqual(modern['error']['code'], -32600)

    def test_protocol_errors_and_resynchronization(self):
        unsupported = request(1, 'server/discover')
        unsupported['params']['_meta'][PREFIX+'protocolVersion'] = '2100-01-01'
        rows = self.run_messages(
            b'{', b'X'*70000, b'[]', b'{"id":NaN}', b'{"id":"\\ud800"}', unsupported,
            request(2, 'tools/list', False), request(3, 'does/not/exist'),
            tool(4, 'wf_edit'), request(None, 'notifications/cancelled', False, requestId=999),
            request(5, 'ping'))
        self.assertEqual([r['error']['code'] for r in rows[:-1]],
                         [-32700, -32600, -32600, -32700, -32700, -32022, -32602, -32601, -32602])
        self.assertIn(CURRENT, rows[5]['error']['data']['supported'])
        self.assertEqual(rows[-1]['id'], 5)

    def test_bad_inputs_do_not_leak(self):
        before = self.snapshot()
        for group in [
            [tool(1, 'wf_search', query=' '), tool(2, 'wf_search', query='a', limit=200),
             tool(3, 'wf_context', ref=REF, around=True), tool(4, 'wf_context', ref=REF, around=4),
             tool(5, 'wf_context', ref='m000000000000'), tool(6, 'wf_topic', id='../private')],
            [tool(1, 'wf_status', root='../'), tool(2, 'wf_search', query='会议', since='2026-02-29'),
             tool(3, 'wf_context', ref='m000000000000.a000000000abc'),
             tool(4, 'wf_task', id='missing'), tool(5, 'wf_topic', id='review', section=9)]
        ]:
            rows = self.run_messages(*group)
            self.assertEqual(len(rows), len(group))
            self.assertTrue(all(r['result']['isError'] for r in rows))
        self.assertEqual(self.snapshot(), before)

    def test_missing_index_does_not_trigger_rebuild(self):
        (self.private/'current.json').unlink()
        before = self.snapshot()
        row, = self.run_messages(tool(1, 'wf_status'))
        self.assertTrue(row['result']['isError'])
        self.assertNotIn(str(self.root), str(row))
        self.assertEqual(self.snapshot(), before)

    def test_long_lived_host_reads_current_pointer_on_each_call(self):
        with subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, cwd=self.root.parent) as proc:
            try:
                for number, version in enumerate(('v1', 'v2'), 1):
                    if number == 2:
                        fake_store(self.private, version)
                    proc.stdin.write(encode(tool(number, 'wf_status'))+b'\n')
                    proc.stdin.flush()
                    row = json.loads(proc.stdout.readline())
                    self.assertEqual(row['result']['structuredContent']['version'], version)
            finally:
                proc.stdin.close()
                proc.wait(timeout=5)
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stderr.read(), b'')


if __name__ == '__main__':
    unittest.main()
