"""Loopback console tests. No account, network service or source material needed."""
import http.client
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

if (Path(__file__).resolve().parents[1]/'app'/'console_app.py').is_file():
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import console_app as app


class LocalConsole(unittest.TestCase):
    def setUp(self):
        server=app.new_server()
        self.server=server
        self.addCleanup(server.server_close)
        t=threading.Thread(target=server.serve_forever,args=(.01,),daemon=True)
        t.start()
        self.addCleanup(t.join,2)
        self.addCleanup(server.shutdown)
        self.headers={'X-WikiFruit':server.secret,'Origin':server.origin,
                      'Content-Type':'application/json','Host':server.host}
        self.mock=self.enterContext(patch.object(app,'read',return_value={'test':'ok'}))
        self.submit=self.enterContext(patch.object(app,'submit',return_value={'test':'ok'}))

    def req(self,path='/api',content=None,method='POST',**kw):
        c=http.client.HTTPConnection(*self.server.server_address,timeout=3)
        try:
            c.request(method,path,body=json.dumps({'action':'home'}) if content is None else content,
                      headers={**self.headers,**kw})
            r=c.getresponse()
            return r.status,dict(r.getheaders()),r.read()
        finally:
            c.close()

    def test_console(self):
        self.assertEqual(self.server.server_address[0],'127.0.0.1')
        for path in ('/','/console.css','/console.js'):
            code,headers,body=self.req(path,method='GET')
            self.assertEqual(code,200)
            self.assertEqual(headers['Cache-Control'],'no-store')
            self.assertIn("frame-ancestors 'none'",headers['Content-Security-Policy'])
            self.assertNotIn(self.server.secret.encode(),body)
        code,_,body=self.req()
        self.assertEqual(code,200)
        self.assertEqual(json.loads(body)['data'],{'test':'ok'})
        self.mock.assert_called_once()

    def test_no_file_or_private_get(self):
        for path in ('/api','/settings.json','/private','/../memory/context.json','/console.js?x=1'):
            self.assertEqual(self.req(path,method='GET')[0],404)
        self.assertEqual(self.req('/',method='GET',Host='other.invalid')[0],404)
        self.mock.assert_not_called()

    def test_reject_other_callers(self):
        for headers in ({'Host':'other.invalid'}, {'Origin':'https://other.invalid'},
                        {'Origin':'null'},{'Content-Type':'text/plain'},{'X-WikiFruit':''},
                        {'X-WikiFruit':self.server.secret+'x'}):
            self.assertEqual(self.req(content='{"action":"sync"}',**headers)[0],403)
        self.submit.assert_not_called()

    def test_bad_payload(self):
        for body in ('null','[]','{}','{"action":2}','{','x'*66000):
            self.assertEqual(self.req(content=body)[0],400)
        self.mock.assert_not_called()
        self.submit.assert_not_called()

    def test_action_validation(self):
        with self.assertRaises(ValueError):app.field({'k':'invalid\0input'},'k')
        with self.assertRaises(ValueError):app.field({'k':'  '},'k',required=True)
        with self.assertRaises(ValueError):app.field({'k':'abc'},'k',2)
        self.assertEqual(app.field({'k':'  hi '},'k'),'hi')
