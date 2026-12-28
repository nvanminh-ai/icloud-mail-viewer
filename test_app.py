import os, unittest, threading, time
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

    def test_batch(self):
        r=self.post().json
        self.assertEqual(self.c.fetch.call_args.args[0],'701:1200')
        self.assertEqual(r['cursor'],700)
        self.assertEqual([x['uid'] for x in r['rows']],['91'])
        self.assertIn('BODY.PEEK', self.c.fetch.call_args.args[1])
        self.c.uid.assert_not_called()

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

    def test_old_mail(self):
        self.c.select.return_value=('OK',[b'34952'])
        self.c.fetch.return_value=('OK',[(b'1 (UID 23 BODY',b'X-Original-Recipient: rfc822; TEST@example.org\r\n\r\n')])
        r=self.post(targets=['test@example.org'],cursor=452,version='12').json
        self.assertEqual(r['cursor'],0)
        self.assertEqual(self.c.fetch.call_args.args[0],'1:452')
        self.assertEqual(r['rows'][0]['uid'],'23')

    def test_cursor(self):
        for bad in (-1,True,'1:*',0):
            self.assertEqual(self.post(targets=['test@example.org'],cursor=bad,version='12').status_code,400)

    def test_stale(self):
        self.assertEqual(self.post(targets=['test@example.org'],cursor=123,version='13').status_code,502)
        self.c.fetch.assert_not_called()

    def test_no_substring(self):
        self.assertEqual(self.post(targets=['est@example.org']).json['rows'],[])

    def test_pages_cover_mailbox(self):
        self.c.select.return_value=('OK',[b'34952'])
        with patch('app.ssl.create_default_context'):
            end=None
            high=34952
            for _ in range(70):
                r=self.post(targets=['test@example.org'],cursor=end,version='12').json
                low=max(1,high-499)
                self.assertEqual(self.c.fetch.call_args.args[0],f'{low}:{high}')
                end=r['cursor']
                high=low-1
            self.assertEqual(end,0)
