import os, unittest, threading, time
from unittest.mock import patch
import app

class Tests(unittest.TestCase):
    def setUp(self):
        app.cache.clear()
        self.env=patch.dict(os.environ,dict(VIEW_TOKEN='secret',ICLOUD_EMAIL='a',ICLOUD_APP_PASSWORD='b',ICLOUD_EMAIL_2='c',ICLOUD_APP_PASSWORD_2='d'),clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client=app.app.test_client()
        mock=patch('app.imaplib.IMAP4_SSL')
        self.c=mock.start().return_value
        self.addCleanup(mock.stop)
        self.c.login.return_value=('OK',[])
        self.c.select.return_value=('OK',[b'1200'])
        self.c.response.return_value=('UIDVALIDITY',[b'12'])
        self.c.uid.side_effect=lambda op,*args: ('OK',[b'91 92']) if op=='SEARCH' else self.c.fetch.return_value
        self.c.fetch.return_value=('OK',[(b'1 (UID 91 BODY',b'Delivered-To: Test@example.org\r\nSubject: Hello\r\n\r\n'),(b'2 (UID 92 BODY',b'To: other@example.org\r\n\r\n')])

    def post(self,i=1,**kw):
        return self.client.post('/api/'+str(i),headers={'Authorization':'Bearer secret'},json=kw or {'targets':['test@example.org']})

    def test_pages(self):
        for path in ['/','/healthz','/static/app.js','/static/style.css']:
            with self.client.get(path) as r:
                self.assertEqual(r.status_code,200)

    def test_unauthorized(self):
        self.assertEqual(self.client.post('/api/1',json={}).status_code,401)
        self.c.login.assert_not_called()

    def test_batch_and_cache(self):
        r=self.post().json
        self.assertEqual([x['uid'] for x in r['rows']],['91'])
        self.assertEqual(self.post(targets=['other@example.org']).json['rows'][0]['uid'],'92')
        self.assertEqual(r['scanned'],1200)
        self.assertEqual(self.c.uid.call_args.args[1],'91,92')
        self.post(targets=['other@example.org'])
        self.assertEqual(self.c.uid.call_count,16)
        self.assertEqual(self.c.uid.call_args_list[2].args[2:],('HEADER Delivered-To','"test@example.org"'))
        self.c.select.assert_called_with('INBOX',readonly=True)

    def test_html(self):
        self.c.uid.side_effect=None
        self.c.uid.return_value=('OK',[(b'1',b'Content-Type: text/html\r\n\r\n<script>alert(1)</script><b>Hello</b>')])
        self.assertEqual(self.post(uid='91',version='12').json['text'],'Hello')

    def test_invalid(self):
        self.assertEqual(self.post(uid='1:*').status_code,400)
        self.assertEqual(self.post(targets=[]).status_code,400)

    def test_empty(self):
        self.c.select.return_value=('OK',[b'0'])
        self.assertEqual(self.post().json['rows'],[])
        self.c.fetch.assert_not_called()

    def test_timeout_isolated(self):
        release=threading.Event()
        def slow(i,*args):
            if i==1: release.wait(2)
            return dict(rows=[],version='12',total=0)
        with patch.object(app,'LIMIT',0.1),patch.object(app,'read_box',slow):
            try:
                self.assertEqual(self.post().status_code,504)
                self.assertEqual(self.post().status_code,429)
                self.assertEqual(self.post(2).status_code,200)
            finally:
                release.set()
                self.assertTrue(app.locks[0].acquire(timeout=1))
                app.locks[0].release()

    def test_login_error(self):
        self.c.login.side_effect=ValueError('private')
        r=self.post()
        self.assertEqual(r.status_code,502)
        self.assertNotIn(b'private',r.data)
        self.c.shutdown.assert_called_once()

    def test_optional_second(self):
        del os.environ['ICLOUD_EMAIL_2'],os.environ['ICLOUD_APP_PASSWORD_2']
        self.assertEqual(self.post(2).status_code,503)

    def test_no_hits(self):
        self.c.uid.side_effect=lambda *a: ('OK',[b''])
        self.assertEqual(self.post().json['rows'],[])
        self.assertEqual(self.c.uid.call_count,7)

    def test_invalid_search(self):
        self.assertEqual(self.post(targets=['a"b@example.org']).status_code,400)
        self.c.uid.assert_not_called()

    def test_limit_per_target(self):
        self.c.uid.side_effect=lambda op,*a: ('OK',[b' '.join(str(i).encode() for i in range(1,101))]) if op=='SEARCH' else ('OK',[])
        self.post()
        self.assertEqual(self.c.uid.call_args.args[1],','.join(map(str,range(51,101))))

    def test_partial_support(self):
        def server(op,*args):
            if op=='FETCH':
                return self.c.fetch.return_value
            if args[1]=='TO':
                return ('OK',[b'91'])
            return ('NO',[b'unsupported'])
        self.c.uid.side_effect=server
        self.assertEqual(self.post().json['rows'][0]['uid'],'91')

    def test_search_refused(self):
        self.c.uid.side_effect=lambda *a: ('NO',[b'unsupported'])
        self.assertEqual(self.post().status_code,502)
