import os, unittest, threading
from unittest.mock import patch
import app

class Tests(unittest.TestCase):
    def setUp(self):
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
        def uid_side_effect(op,*args):
            if op=='SEARCH':
                return ('OK',[b'91 92'])
            return ('OK',[(b'1 (UID 91 BODY',b'To: Test@example.org\r\nSubject: Hello\r\n\r\n'),(b'2 (UID 92 BODY',b'To: other@example.org\r\n\r\n')])
        self.c.uid.side_effect=uid_side_effect

    def post(self,i=1,**kw):
        return self.client.post('/api/'+str(i),headers={'Authorization':'Bearer secret'},json=kw or {'targets':['test@example.org']})

    def test_pages(self):
        for path in ['/','/healthz','/static/app.js','/static/style.css']:
            with self.client.get(path) as r:
                self.assertEqual(r.status_code,200)

    def test_unauthorized(self):
        self.assertEqual(self.client.post('/api/1',json={}).status_code,401)
        self.c.login.assert_not_called()

    def test_uid_search_and_fetch_only_matches(self):
        r=self.post().json
        self.c.fetch.assert_not_called()
        search_call, fetch_call=self.c.uid.call_args_list
        self.assertEqual(search_call.args[0],'SEARCH')
        self.assertEqual(fetch_call.args[0],'FETCH')
        self.assertEqual(fetch_call.args[1],'92,91')
        self.assertIn('BODY.PEEK',fetch_call.args[2])
        self.assertEqual([x['uid'] for x in r['rows']],['91'])

    def test_empty_search_skips_fetch(self):
        self.c.uid.side_effect=lambda op,*args: ('OK',[None])
        r=self.post().json
        self.assertEqual(r['rows'],[])
        self.assertEqual(self.c.uid.call_count,1)
        self.c.fetch.assert_not_called()

    def test_html(self):
        self.c.uid.side_effect=None
        self.c.uid.return_value=('OK',[(b'1',b'Content-Type: text/html\r\n\r\n<script>alert(1)</script><b>Hello</b>')])
        self.assertEqual(self.post(uid='91',version='12').json['text'],'Hello')

    def test_invalid(self):
        self.assertEqual(self.post(uid='1:*').status_code,400)
        self.assertEqual(self.post(targets=[]).status_code,400)

    def test_empty_mailbox(self):
        self.c.select.return_value=('OK',[b'0'])
        self.assertEqual(self.post().json['rows'],[])
        self.c.uid.assert_not_called()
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

    def test_stale(self):
        self.assertEqual(self.post(targets=['test@example.org'],version='13').status_code,502)
        self.c.uid.assert_not_called()

    def test_no_substring(self):
        self.assertEqual(self.post(targets=['est@example.org']).json['rows'],[])
