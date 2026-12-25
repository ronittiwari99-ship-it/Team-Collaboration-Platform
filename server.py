"""Team Sync AI: dependency-free, multi-user workspace, Python 3.10+."""
import os, json, sqlite3, secrets, hashlib, hmac, re, datetime as dt, base64, mimetypes, urllib.request, urllib.parse, urllib.error, time, threading
from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from http.cookies import SimpleCookie
from contextlib import contextmanager

ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get('TEAMSYNC_DB', ROOT/'data'/'teamsync.sqlite'))
CLOUD=bool(os.environ.get('VERCEL'))
MAX_FILE=(3 if CLOUD else 8)*1024*1024
PG_URL=os.environ.get('DATABASE_URL') or os.environ.get('POSTGRES_URL')
class PGCompat:
    def __init__(self,conn): self.conn=conn
    def execute(self,sql,params=()):
        if sql.startswith('INSERT OR IGNORE INTO'):
            sql=sql.replace('INSERT OR IGNORE INTO','INSERT INTO',1)+' ON CONFLICT DO NOTHING'
        return self.conn.execute(sql.replace('?', '%s'),params)
    def executescript(self,sql):
        for stmt in sql.split(';'):
            stmt=stmt.strip()
            if stmt and not stmt.startswith('PRAGMA'): self.conn.execute(stmt.replace(' BLOB',' BYTEA'))
    def commit(self): self.conn.commit()
    def rollback(self): self.conn.rollback()
    def close(self): self.conn.close()
AUTH_WINDOW=300
AUTH_LIMIT=30
_auth_attempts={}
_auth_lock=threading.Lock()
def throttle(ip,c=None):
    if PG_URL and c is not None:
        bucket=str(int(time.time())//AUTH_WINDOW); key=hashlib.sha256((ip+':'+bucket).encode()).hexdigest()
        n=c.execute('INSERT INTO auth_attempts(id,n) VALUES(?,1) ON CONFLICT(id) DO UPDATE SET n=auth_attempts.n+1 RETURNING n',(bucket+':'+key,)).fetchone()['n']
        c.execute('DELETE FROM auth_attempts WHERE id<?',(str(int(bucket)-2)+':',));c.commit()
        need(n<=AUTH_LIMIT,'Too many sign-in attempts; try in five minutes',429);return
    t=time.monotonic()
    with _auth_lock:
        for k,v in list(_auth_attempts.items()):
            if not v or t-v[-1]>AUTH_WINDOW: _auth_attempts.pop(k,None)
        events=_auth_attempts.setdefault(ip,[])
        events[:]=[x for x in events if t-x<AUTH_WINDOW]
        need(len(events)<AUTH_LIMIT,'Too many sign-in attempts; try in five minutes',429)
        events.append(t)
def now(): return dt.datetime.now(dt.timezone.utc).isoformat()
def today(): return dt.date.today().isoformat()
def uid(): return secrets.token_hex(12)
def password_hash(p,s=None):
    s=s or secrets.token_hex(16)
    return s+':'+hashlib.scrypt(p.encode(),salt=bytes.fromhex(s),n=16384,r=8,p=1).hex()
def check_password(p,h):
    return hmac.compare_digest(password_hash(p,h.split(':')[0]),h)

@contextmanager
def db():
    if PG_URL:
        import psycopg
        from psycopg.rows import dict_row
        c=PGCompat(psycopg.connect(PG_URL,row_factory=dict_row,connect_timeout=8,client_encoding='utf8'))
    else:
        if CLOUD: raise APIError(503,'Hosted database is not connected yet')
        DB.parent.mkdir(parents=True,exist_ok=True)
        c=sqlite3.connect(DB,timeout=20)
        c.row_factory=sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
    try:
        yield c
        c.commit()
    except: c.rollback(); raise
    finally: c.close()

def init():
    with db() as c:
        if PG_URL: c.execute('SELECT pg_advisory_xact_lock(927004533)')
        c.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS auth_attempts(id TEXT PRIMARY KEY,n INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,name TEXT NOT NULL,email TEXT UNIQUE NOT NULL,password TEXT NOT NULL,skills TEXT NOT NULL DEFAULT '',seen TEXT);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id) ON DELETE CASCADE,expires TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,name TEXT NOT NULL,description TEXT,deadline TEXT,owner TEXT REFERENCES users(id),created TEXT,repo TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS members(project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,user_id TEXT REFERENCES users(id) ON DELETE CASCADE,role TEXT NOT NULL,PRIMARY KEY(project_id,user_id));
        CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,title TEXT NOT NULL,description TEXT,assignee TEXT REFERENCES users(id),priority TEXT,status TEXT,deadline TEXT,created TEXT,completed TEXT);
        CREATE TABLE IF NOT EXISTS comments(id TEXT PRIMARY KEY,task_id TEXT REFERENCES tasks(id) ON DELETE CASCADE,user_id TEXT REFERENCES users(id),body TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,user_id TEXT REFERENCES users(id),recipient TEXT REFERENCES users(id),body TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,user_id TEXT REFERENCES users(id),name TEXT,mime TEXT,size INTEGER,content BLOB,created TEXT);
        """)
def rows(c,q,params=()): return [dict(r) for r in c.execute(q,params)]
def one(c,q,params=()):
    r=c.execute(q,params).fetchone()
    return dict(r) if r else None
class APIError(Exception):
    def __init__(self,code,msg): self.code=code;self.msg=msg
def need(ok,msg='Invalid request',code=400):
    if not ok: raise APIError(code,msg)
def field(d,k,n=200,required=True):
    v=d.get(k,'')
    need(isinstance(v,str),f'{k} must be text')
    v=v.strip()
    need(len(v)<=n and (v or not required),f'{k} is required or too long')
    return v
def datefield(d,k):
    v=field(d,k,10,False)
    if v:
        try: dt.date.fromisoformat(v)
        except ValueError: raise APIError(400,'Use a valid date')
    return v
def session(c,person):
    token=secrets.token_urlsafe(32)
    c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),person,(dt.datetime.now(dt.timezone.utc)+dt.timedelta(days=7)).isoformat()))
    return token
def project_access(c,p,u,admin=False):
    m=one(c,'SELECT role FROM members WHERE project_id=? AND user_id=?',(p,u))
    need(m,'Project not found',404);need(not admin or m['role']=='Owner','Only the project owner can do this',403)
    return m
def task_access(c,t,u):
    task=one(c,'SELECT * FROM tasks WHERE id=?',(t,));need(task,'Task not found',404);project_access(c,task['project_id'],u);return task
def member(c,p,u):
    return bool(one(c,'SELECT 1 FROM members WHERE project_id=? AND user_id=?',(p,u)))
def assess(tasks,members,deadline=''):
    t=today(); done=[x for x in tasks if x['status']=='Completed']; outstanding=[x for x in tasks if x['status']!='Completed']; late=[x for x in outstanding if x['deadline'] and x['deadline']<t]
    total=len(tasks); progress=round(len(done)*100/max(total,1))
    counts=[]
    for m in members:
        assigned=[x for x in tasks if x['assignee']==m['id']]
        open_=[x for x in assigned if x['status']!='Completed']
        counts.append({'id':m['id'],'name':m['name'],'skills':m['skills'],'assigned':len(assigned),'open':len(open_),'completed':len(assigned)-len(open_),'weighted':sum(2 if x['priority']=='High' else 1 for x in open_),'overdue':sum(bool(x['deadline'] and x['deadline']<t) for x in open_)})
    mean=sum(x['weighted'] for x in counts)/max(len(counts),1)
    overloaded=[x['name'] for x in counts if x['weighted']>=max(5,mean*1.7)]
    due_soon=sum(bool(x['deadline'] and x['deadline']<=(dt.date.today()+dt.timedelta(days=3)).isoformat()) for x in outstanding)
    risk='Low'
    if late or (deadline and deadline<t and outstanding) or due_soon>=3: risk='High'
    elif due_soon or overloaded: risk='Moderate'
    health=max(0,min(100,100-round(45*len(late)/max(total,1))-min(25,5*due_soon)-min(20,5*len(overloaded))-(15 if deadline and deadline<t and outstanding else 0)))
    return {'total':total,'completed':len(done),'progress':progress,'overdue':len(late),'due_soon':due_soon,'health':health,'risk':risk,'workload':counts,'overloaded':overloaded,'pending':sum(x['status']=='Pending' for x in tasks),'in_progress':sum(x['status']=='In Progress' for x in tasks)}
def recommendations(title,workload):
    words=set(re.findall(r'[a-z0-9]+',title.lower()))
    return sorted([{'id':m['id'],'name':m['name'],'score':len(words & set(re.findall(r'[a-z0-9]+',m['skills'].lower())))*4-m['weighted'],'reason':f"{m['open']} active task(s); skills: {m['skills'] or 'not specified'}"} for m in workload],key=lambda m:(-m['score'],m['name']))
def local_assistant(action,data,ins,tasklist,msglist):
    text=field(data,'text',12000,False)
    if action=='distribute': return {'recommendations':recommendations(text,ins['workload'])}
    if action=='meeting':
        lines=[re.sub(r'^\s*(?:[-*•]|\d+[.)])\s*','',x).strip() for x in re.split(r'[\n;]+',text) if x.strip()]
        drafts=[]
        for line in lines[:15]:
            if re.search(r'\b(action|todo|task|will|needs? to|must|should|assign|finish|create|build|update|review|test|send|prepare|design|fix|complete)\b',line,re.I):
                drafts.append({'title':line[:120],'description':line,'priority':'High' if re.search(r'urgent|asap|critical',line,re.I) else 'Medium'})
        return {'drafts':drafts,'note':'Review suggested tasks before adding them.'}
    if action=='description': return {'text':f'Objective: {text}\n\nAcceptance criteria:\n- Complete the requested deliverable.\n- Verify against project requirements.\n- Document results and share with the team.'}
    if action=='priorities':
        return {'text':'Suggested order (review before changing):\n'+'\n'.join(f"{x['priority']} · {x['title']} · {x['deadline'] or 'No due date'}" for x in sorted([t for t in tasklist if t['status']!='Completed'],key=lambda t:(t['deadline'] or '9999',{'High':0,'Medium':1,'Low':2}.get(t['priority'],1)))[:10])}
    if action=='summary':
        return {'text':'Recent team discussion (extractive summary):\n'+'\n'.join(f"• {m['name']}: {m['body'][:250]}" for m in msglist[-8:]) if msglist else 'No project messages yet.'}
    if action=='report':
        week_start=(dt.datetime.now(dt.timezone.utc)-dt.timedelta(days=7)).isoformat()
        finished_week=[x for x in tasklist if x['completed'] and x['completed']>=week_start]
        return {'text':f"Weekly project report — {today()}\nCompleted in past 7 days: {len(finished_week)}.\nProgress: {ins['progress']}% ({ins['completed']}/{ins['total']} tasks completed).\nHealth: {ins['health']}/100; deadline risk: {ins['risk']}.\nOverdue: {ins['overdue']}; due within 3 days: {ins['due_soon']}.\nOverloaded: {', '.join(ins['overloaded']) or 'none identified'}.\nNext steps:\n"+('\n'.join('• '+x['title'] for x in tasklist if x['status']!='Completed') or '• All tasks completed.')}
    raise APIError(400,'Unknown assistant action')
class Handler(SimpleHTTPRequestHandler):
    server_version='TeamSync/1.0'
    def __init__(self,*a,**kw): super().__init__(*a,directory=str(ROOT/'static'),**kw)
    def end_headers(self):
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','same-origin')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'")
        super().end_headers()
    def json(self,status,data,cookie=None):
        if status<400 and getattr(self,'_conn',None): self._conn.commit()
        b=json.dumps(data,ensure_ascii=False).encode();self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store')
        if cookie is not None:
            self.send_header('Set-Cookie',f'teamsync_session={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age={604800 if cookie else 0}'+('; Secure' if (CLOUD or os.environ.get('TEAMSYNC_HTTPS')=='1') else ''))
        self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def user(self,c):
        token=SimpleCookie(self.headers.get('Cookie','')).get('teamsync_session')
        need(token,'Sign in required',401)
        u=one(c,'SELECT u.id,u.name,u.email,u.skills FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>?',(hashlib.sha256(token.value.encode()).hexdigest(),now()))
        need(u,'Sign in required',401);c.execute('UPDATE users SET seen=? WHERE id=? AND (seen IS NULL OR seen<?)',(now(),u['id'],(dt.datetime.now(dt.timezone.utc)-dt.timedelta(seconds=30)).isoformat()));c.commit();return u
    def do_GET(self):
        if self.path.startswith('/api/'): self.api('GET')
        else:
            self.path=urllib.parse.urlsplit(self.path).path
            if self.path not in ('/','/index.html','/app.js','/style.css','/favicon.svg'): self.send_error(404);return
            super().do_GET()
    def do_POST(self): self.api('POST')
    def do_PATCH(self): self.api('PATCH')
    def do_DELETE(self): self.api('DELETE')
    def api(self,method):
        try:
            path=urllib.parse.urlsplit(self.path).path.split('/')[2:]
            d={}
            if method!='GET':
                # Require JSON and same-origin mutation requests (no cross-site forms).
                need(self.headers.get('Content-Type','').split(';')[0]=='application/json','JSON required',415)
                origin=self.headers.get('Origin');need(not origin or urllib.parse.urlsplit(origin).netloc==self.headers.get('Host'),'Origin mismatch',403)
                size=int(self.headers.get('Content-Length','0'));need(0<=size<=(4 if CLOUD else 12)*1024*1024,'Request too large',413)
                d=json.loads(self.rfile.read(size) or b'{}');need(isinstance(d,dict),'Object required')
            with db() as c:
                self._conn=c
                if path in (['register'],['login']) and method=='POST':
                    throttle(self.client_address[0],c);email=field(d,'email',200).lower();p=field(d,'password',200)
                    if path==['register']:
                        name=field(d,'name',80);need(re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email),'Valid email required');need(len(p)>=8,'Password must have at least 8 characters')
                        need(not one(c,'SELECT id FROM users WHERE email=?',(email,)),'Email already registered',409)
                        u=uid();c.execute('INSERT INTO users VALUES(?,?,?,?,?,?)',(u,name,email,password_hash(p),field(d,'skills',250,False),now()))
                    else:
                        person=one(c,'SELECT id,password FROM users WHERE email=?',(email,));need(person and check_password(p,person['password']),'Invalid email or password',401);u=person['id']
                    token=session(c,u);self.json(200,{'ok':True},token);return
                u=self.user(c);i=u['id']
                if path==['logout'] and method=='POST':
                    tok=SimpleCookie(self.headers.get('Cookie','')).get('teamsync_session');c.execute('DELETE FROM sessions WHERE token=?',(hashlib.sha256(tok.value.encode()).hexdigest(),));self.json(200,{'ok':True},'');return
                if path==['me']:
                    if method=='PATCH':
                        c.execute('UPDATE users SET name=?,skills=? WHERE id=?',(field(d,'name',80),field(d,'skills',250,False),i));u=one(c,'SELECT id,name,email,skills FROM users WHERE id=?',(i,))
                    self.json(200,u);return
                if path==['projects']:
                    if method=='GET': result=rows(c,'SELECT p.*,m.role FROM projects p JOIN members m ON p.id=m.project_id WHERE m.user_id=? ORDER BY p.created DESC',(i,))
                    elif method=='POST':
                        p=uid();c.execute('INSERT INTO projects VALUES(?,?,?,?,?,?,?)',(p,field(d,'name',100),field(d,'description',2000,False),datefield(d,'deadline'),i,now(),''));c.execute('INSERT INTO members VALUES(?,?,?)',(p,i,'Owner'));result={'id':p}
                    else: raise APIError(405,'Method not allowed')
                    self.json(200,result);return
                if len(path)<2 or path[0]!='projects': raise APIError(404,'Not found')
                p=path[1];role=project_access(c,p,i)['role'];sub=path[2:]
                proj=one(c,'SELECT * FROM projects WHERE id=?',(p,))
                members=rows(c,'SELECT u.id,u.name,u.email,u.skills,u.seen,m.role FROM users u JOIN members m ON u.id=m.user_id WHERE m.project_id=? ORDER BY u.name',(p,))
                tasks=rows(c,'SELECT t.*,u.name assignee_name FROM tasks t LEFT JOIN users u ON u.id=t.assignee WHERE t.project_id=? ORDER BY t.created DESC',(p,))
                insights=assess(tasks,members,proj['deadline'])
                if method=='GET' and not sub: result={'project':proj,'role':role,'members':members,'tasks':tasks,'insights':insights}
                elif method=='DELETE' and not sub:
                    project_access(c,p,i,True);c.execute('DELETE FROM projects WHERE id=?',(p,));result={'ok':True}
                elif method=='PATCH' and not sub:
                    project_access(c,p,i,True);repo=field(d,'repo',150,False)
                    need(not repo or re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repo),'Repo should be owner/repository')
                    c.execute('UPDATE projects SET name=?,description=?,deadline=?,repo=? WHERE id=?',(field(d,'name',100),field(d,'description',2000,False),datefield(d,'deadline'),repo,p));result={'ok':True}
                elif sub==['members'] and method=='POST':
                    project_access(c,p,i,True);person=one(c,'SELECT id FROM users WHERE email=?',(field(d,'email',200).lower(),));need(person,'Ask teammate to register first',404)
                    c.execute("INSERT OR IGNORE INTO members VALUES(?,?,?)",(p,person['id'],'Member'));result={'ok':True}
                elif len(sub)==2 and sub[0]=='members' and method=='DELETE':
                    project_access(c,p,i,True);need(sub[1]!=proj['owner'],'Cannot remove the owner');need(member(c,p,sub[1]),'Member not found',404)
                    c.execute("UPDATE tasks SET assignee=NULL WHERE project_id=? AND assignee=? AND status!='Completed'",(p,sub[1]));c.execute('DELETE FROM members WHERE project_id=? AND user_id=?',(p,sub[1]));result={'ok':True}
                elif sub==['tasks'] and method=='POST':
                    task=uid(); title=field(d,'title',160); a=d.get('assignee') or None;need(not a or member(c,p,a),'Invalid assignee')
                    priority=d.get('priority','Medium');need(priority in ('Low','Medium','High'),'Invalid priority')
                    c.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?)",(task,p,title,field(d,'description',4000,False),a,priority,'Pending',datefield(d,'deadline'),now(),None));result={'id':task}
                elif len(sub)==2 and sub[0]=='tasks' and method in ('PATCH','DELETE'):
                    task=task_access(c,sub[1],i);need(task['project_id']==p,'Task not found',404)
                    if method=='DELETE':
                        project_access(c,p,i,True);c.execute('DELETE FROM tasks WHERE id=?',(task['id'],))
                    else:
                        status=d.get('status',task['status']);pri=d.get('priority',task['priority']); a=d.get('assignee',task['assignee']) or None
                        need(status in ('Pending','In Progress','Completed') and pri in ('Low','Medium','High'),'Invalid status/priority');need(not a or member(c,p,a),'Invalid assignee')
                        c.execute('UPDATE tasks SET title=?,description=?,assignee=?,priority=?,status=?,deadline=?,completed=? WHERE id=?',(field({**task,**d},'title',160),field({**task,**d},'description',4000,False),a,pri,status,datefield({**task,**d},'deadline'),(task['completed'] or now()) if status=='Completed' else None,task['id']))
                    result={'ok':True}
                elif len(sub)==3 and sub[0]=='tasks' and sub[2]=='comments':
                    task=task_access(c,sub[1],i);need(task['project_id']==p,'Task not found',404)
                    if method=='POST': c.execute('INSERT INTO comments VALUES(?,?,?,?,?)',(uid(),task['id'],i,field(d,'body',3000),now()))
                    result=rows(c,'SELECT c.*,u.name FROM comments c JOIN users u ON c.user_id=u.id WHERE task_id=? ORDER BY created',(task['id'],))
                elif sub==['messages']:
                    if method=='POST':
                        recipient=d.get('recipient') or None;need(not recipient or member(c,p,recipient),'Invalid recipient')
                        c.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',(uid(),p,i,recipient,field(d,'body',4000),now()))
                    result=rows(c,'SELECT m.*,u.name FROM messages m JOIN users u ON u.id=m.user_id WHERE project_id=? AND (recipient IS NULL OR recipient=? OR user_id=?) ORDER BY created DESC LIMIT 200',(p,i,i))[::-1]
                elif sub==['files']:
                    if method=='POST':
                        name=field(d,'name',160);need('/' not in name and '\\' not in name and '\r' not in name and '\n' not in name,'Invalid file name')
                        try: content=base64.b64decode(d.get('content',''),validate=True)
                        except Exception: raise APIError(400,'Invalid file encoding')
                        need(0<len(content)<=MAX_FILE,f'File must be 1 byte to {MAX_FILE//1024//1024} MB')
                        c.execute('INSERT INTO files VALUES(?,?,?,?,?,?,?,?)',(uid(),p,i,name,'application/octet-stream',len(content),content,now()))
                    result=rows(c,'SELECT f.id,f.name,f.size,f.created,u.name uploader FROM files f JOIN users u ON u.id=f.user_id WHERE project_id=? ORDER BY created DESC',(p,))
                elif len(sub)==2 and sub[0]=='files' and method=='GET':
                    f=one(c,'SELECT * FROM files WHERE id=? AND project_id=?',(sub[1],p));need(f,'File not found',404)
                    self.send_response(200);self.send_header('Content-Type','application/octet-stream');self.send_header('Content-Disposition',"attachment; filename*=UTF-8''"+urllib.parse.quote(f['name']));self.send_header('Content-Length',str(f['size']));self.end_headers();self.wfile.write(bytes(f['content']));return
                elif sub==['assistant'] and method=='POST':
                    msglist=rows(c,'SELECT m.body,u.name FROM messages m JOIN users u ON u.id=m.user_id WHERE project_id=? AND recipient IS NULL ORDER BY created DESC LIMIT 40',(p,))[::-1]
                    action=field(d,'action',40);result=local_assistant(action,d,insights,tasks,msglist);result['mode']='Local intelligence'
                    # External LLM is opt-in per request, only text supplied by user, no auto-send team records.
                    if d.get('external') is True and action in ('description','meeting') and not os.environ.get('OPENAI_API_KEY'):
                        result['note']='No API key configured; using local intelligence.'
                    if d.get('external') is True and action in ('description','meeting') and os.environ.get('OPENAI_API_KEY'):
                        prompt=('Extract concise actionable tasks, return JSON {"drafts":[{"title":"...","description":"...","priority":"Medium"}]}.' if action=='meeting' else 'Write a concise task description and acceptance criteria. Return JSON {"text":"..."} only.')
                        req=urllib.request.Request('https://api.openai.com/v1/chat/completions',data=json.dumps({'model':os.environ.get('TEAMSYNC_AI_MODEL','gpt-4.1-mini'),'messages':[{'role':'system','content':prompt},{'role':'user','content':field(d,'text',12000)}],'response_format':{'type':'json_object'}}).encode(),headers={'Authorization':'Bearer '+os.environ['OPENAI_API_KEY'],'Content-Type':'application/json'})
                        try:
                            with urllib.request.urlopen(req,timeout=25) as res: generated=json.loads(json.load(res)['choices'][0]['message']['content'])
                            need(isinstance(generated,dict),'Invalid AI response',502);result={**generated,'mode':'OpenAI'}
                        except Exception: result['note']='External AI unavailable; using local fallback.'
                elif sub==['github'] and method=='GET':
                    need(proj['repo'],'Set a public GitHub repository in project settings first')
                    req=urllib.request.Request('https://api.github.com/repos/'+proj['repo']+'/commits?per_page=10',headers={'Accept':'application/vnd.github+json','User-Agent':'TeamSyncAI'})
                    try:
                        with urllib.request.urlopen(req,timeout=10) as res: data=json.load(res)
                        result=[{'sha':x['sha'][:7],'message':x['commit']['message'],'author':x['commit']['author']['name'],'date':x['commit']['author']['date'],'url':x['html_url']} for x in data]
                    except Exception: raise APIError(502,'GitHub request failed. Check public repo name and internet connection.')
                else: raise APIError(404,'Not found')
                self.json(200,result)
        except APIError as e: self.json(e.code,{'error':e.msg})
        except (ValueError,TypeError,KeyError): self.json(400,{'error':'Invalid input'})
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception as e:
            if type(e).__name__ in ('UniqueViolation','IntegrityError'):
                self.json(409,{'error':'That record already exists or conflicts with another request'});return
            print('API error:',type(e).__name__);self.json(500,{'error':'Unexpected server error'})
if __name__=='__main__':
    init();host=os.environ.get('TEAMSYNC_HOST','127.0.0.1');port=int(os.environ.get('PORT','8000')); print(f'Team Sync AI running at http://{host}:{port}',flush=True);ThreadingHTTPServer((host,port),Handler).serve_forever()
