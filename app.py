from clean import plain
import os, ssl, imaplib, re, time, hmac, threading, logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses
from flask import Flask, request, jsonify, abort

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 4096
logging.basicConfig(level=logging.INFO)
pool = ThreadPoolExecutor(4)
locks = [threading.Lock(), threading.Lock()]
read_locks = [threading.Lock(), threading.Lock()]
LIMIT = 18
FIELDS = 'To Cc Delivered-To X-Original-To Envelope-To X-Envelope-To Resent-To Bcc X-Original-Recipient Original-Recipient X-Forwarded-To X-Delivered-To X-Apple-Original-To From Subject Date'

def credentials(i):
    def get(key):
        return os.getenv(key) if i == 1 else os.getenv(key+'_2') or os.getenv(key+'2')
    return get('ICLOUD_EMAIL'), get('ICLOUD_APP_PASSWORD')

def checked(result):
    status, data = result
    if status != 'OK':
        raise ValueError('IMAP')
    return data

def parse_headers(data):
    rows = []
    for part in data:
        if not isinstance(part, tuple):
            continue
        meta, raw = part
        uid = re.search(rb'UID (\d+)', meta)
        if not uid:
            continue
        try:
            msg = BytesParser(policy=policy.default).parsebytes(raw, headersonly=True)
            values = [str(v) for k in FIELDS.split()[:-3] for v in msg.get_all(k, [])]
            recipients = {a.lower() for _, a in getaddresses(values, strict=False) if a}
            for value in values:
                recipients.update(re.findall(r"[a-z0-9._%+~-]+@[a-z0-9.-]+",value.lower()))
            rows.append(dict(uid=uid[1].decode(), recipients=sorted(recipients),
                             subject=str(msg.get('Subject',''))[:300],
                             sender=str(msg.get('From',''))[:200], date=str(msg.get('Date',''))))
        except (ValueError, UnicodeError, IndexError, TypeError):
            continue
    return sorted(rows,key=lambda r:int(r['uid']),reverse=True)

def read_box(i, uid, version, end=None):
    start = time.monotonic()
    user, password = credentials(i)
    def stage(name):
        elapsed = time.monotonic()-start
        app.logger.info('box=%d stage=%s elapsed=%.2fs', i, name, elapsed)
        if elapsed >= LIMIT:
            raise TimeoutError()
    stage('connect')
    c = imaplib.IMAP4_SSL('imap.mail.me.com',993,ssl_context=ssl.create_default_context(),timeout=8)
    try:
        stage('login')
        checked(c.login(user,password))
        stage('select')
        total = int(checked(c.select(os.getenv('MAILBOX') or 'INBOX', readonly=True))[0])
        current = c.response('UIDVALIDITY')[1][0].decode()
        if uid:
            if version != current:
                raise ValueError('stale')
            stage('body')
            parts = checked(c.uid('fetch',uid,'(BODY.PEEK[]<0.262144>)'))
            raw = next((p[1] for p in parts if isinstance(p,tuple)),None)
            if raw is None:
                raise ValueError('missing')
            msg = BytesParser(policy=policy.default).parsebytes(raw)
            body = msg.get_body(preferencelist=('plain','html'))
            content = body.get_content() if body else ''
            if body and body.get_content_subtype()=='html':
                content = plain(content)
            return dict(text=content, partial=len(raw)>=262144)
        stage('headers')
        if version and version != current:
            raise ValueError('stale')
        high = min(total,end) if end else total
        low = max(1,high-499)
        data = checked(c.fetch(f'{low}:{high}', f'(UID BODY.PEEK[HEADER.FIELDS ({FIELDS})])')) if high else []
        rows = parse_headers(data)
        stage('done')
        return dict(rows=rows,version=current,total=total,cursor=low-1,
                    scanned=len(rows), skipped=high-low+1-len(rows))
    finally:
        try:
            c.shutdown()
        except OSError:
            pass

@app.after_request
def protect(r):
    r.headers['Cache-Control']='no-store'
    r.headers['Content-Security-Policy']="default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    r.headers['X-Content-Type-Options']='nosniff'
    return r

@app.get('/')
def index():
    return app.send_static_file('index.html')

@app.get('/healthz')
def health():
    return {'ok':True}

@app.post('/api/<int:i>')
def api(i):
    token = os.getenv('VIEW_TOKEN','')
    if not token or not hmac.compare_digest(request.headers.get('Authorization','').encode(),('Bearer '+token).encode()):
        return {'error':'Mã truy cập sai hoặc chưa cấu hình.'},401
    if i not in (1,2):
        abort(404)
    creds = credentials(i)
    if not any(creds) and i==2:
        return {'error':'Hộp thư 2 chưa được cấu hình trên Render.'},503
    if not all(creds):
        return {'error':'Thiếu cấu hình tài khoản.'},503
    payload = request.get_json()
    if not isinstance(payload,dict):
        abort(400)
    uid = str(payload.get('uid',''))
    version = str(payload.get('version',''))
    targets = payload.get('targets',[])
    if uid:
        if not re.fullmatch('[1-9][0-9]{0,9}',uid):
            abort(400)
    elif not isinstance(targets,list) or not 1<=len(targets)<=20 or not all(isinstance(t,str) and len(t)<=254 and re.fullmatch(r'[a-zA-Z0-9._%+~-]+@[a-zA-Z0-9.-]+',t) for t in targets):
        abort(400)
    end = payload.get('cursor')
    if end is not None and (type(end) is not int or not 0<end<=4294967295 or not version.isdigit()):
        abort(400)
    lock = (read_locks if uid else locks)[i-1]
    if not lock.acquire(False):
        return {'error':'Hộp thư đang bận. Thử lại sau ít giây.'},429
    def task():
        try:
            if uid:
                return read_box(i,uid,version)
            wanted = frozenset(t.lower() for t in targets)
            result = read_box(i,'',version,end)
            result['rows'] = [dict(row,recipients=sorted(wanted.intersection(row['recipients'])))
                              for row in result['rows'] if wanted.intersection(row['recipients'])]
            return result
        finally:
            lock.release()
    try:
        return jsonify(pool.submit(task).result(timeout=LIMIT))
    except TimeoutError:
        app.logger.warning('box=%d timeout',i)
        return {'error':'iCloud phản hồi chậm. Hãy thử lại.'},504
    except Exception as exc:
        app.logger.warning('box=%d failure=%s',i,type(exc).__name__)
        return {'error':'Không đọc được thư. Kiểm tra cấu hình hoặc làm mới.'},502

if __name__=='__main__':
    app.run(host='127.0.0.1',port=8080)

