"""Vercel WSGI entrypoint; shares all business logic with the local server."""
import io, os, threading
from pathlib import Path
from flask import Flask, request, Response, send_from_directory
import server

app=Flask(__name__,static_folder=None)
app.config['MAX_CONTENT_LENGTH']=4*1024*1024 if server.CLOUD else 12*1024*1024
ROOT=Path(__file__).resolve().parent
_init_lock=threading.Lock()
_initialized=False
def ready():
    global _initialized
    if not _initialized:
        with _init_lock:
            if not _initialized: server.init();_initialized=True

class RequestAdapter(server.Handler):
    # Avoid BaseHTTPRequestHandler socket lifecycle; Flask handles HTTP transport.
    def __init__(self):
        self.path=request.path+('?' + request.query_string.decode('ascii','ignore') if request.query_string else '')
        self.headers=request.headers
        self.client_address=(request.headers.get('x-vercel-forwarded-for',request.remote_addr or 'unknown').split(',')[0].strip(),0)
        self.rfile=io.BytesIO(request.get_data())
        self.wfile=io.BytesIO()
        self.out=[];self.code=500
    def send_response(self,status,message=None): self.code=status
    def send_header(self,k,v): self.out.append((k,v))
    def end_headers(self):
        self.out += [('X-Content-Type-Options','nosniff'),('Referrer-Policy','same-origin'),('X-Frame-Options','DENY')]
    def response(self):
        res=Response(self.wfile.getvalue(),status=self.code)
        res.headers.clear()
        for k,v in self.out: res.headers.add(k,v)
        return res

@app.get('/api/health')
def health():
    try:
        if server.CLOUD and not server.PG_URL: return {'status':'database_not_connected'},503
        ready()
        with server.db() as c: c.execute('SELECT 1').fetchone()
        return {'status':'ok','storage':'postgres' if server.PG_URL else 'sqlite'}
    except Exception as e:
        print('Health check error:',type(e).__name__)
        return {'status':'database_unavailable'},503

@app.route('/api/<path:path>',methods=['GET','POST','PATCH','DELETE'])
def api(path):
    adapter=RequestAdapter()
    try:
        ready()
    except Exception as e:
        print('Database unavailable:',type(e).__name__)
        adapter.json(503,{'error':'Hosted database is not connected or temporarily unavailable'});return adapter.response()
    adapter.api(request.method)
    return adapter.response()

@app.get('/')
def home(): return send_from_directory(ROOT/'static','index.html')

@app.get('/<path:name>')
def assets(name):
    if name not in ('index.html','app.js','style.css','favicon.svg'): return 'Not found',404
    return send_from_directory(ROOT/'static',name)

@app.after_request
def add_headers(r):
    r.headers['X-Content-Type-Options']='nosniff'
    r.headers['Referrer-Policy']='same-origin'
    r.headers['X-Frame-Options']='DENY'
    r.headers['Content-Security-Policy']="default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
    if request.path.startswith('/api/'):r.headers['Cache-Control']='no-store'
    return r
