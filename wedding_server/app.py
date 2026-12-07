import os, sqlite3, csv, io, secrets, hmac
from contextlib import closing
from dotenv import load_dotenv
from flask import Flask, request, session, jsonify, send_from_directory, render_template_string, Response, redirect

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
for env_path in (os.path.join(BASE_DIR, '.env'), os.path.join(os.path.dirname(BASE_DIR), '.env')):
    if os.path.isfile(env_path):
        load_dotenv(env_path)
        break
else:
    load_dotenv()

app=Flask(__name__); app.secret_key=os.environ['SECRET_KEY']; password=os.environ['OWNER_PASSWORD']; app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Strict',SESSION_COOKIE_SECURE=os.getenv('HTTPS','1')=='1',MAX_CONTENT_LENGTH=16384)
DB=os.getenv('DB_PATH') or os.path.join(app.root_path,'wedding.sqlite3')
DB_URL=(os.getenv('DATABASE_URL') or os.getenv('POSTGRES_URL') or os.getenv('STORAGE_DATABASE_URL') or os.getenv('STORAGE_POSTGRES_URL') or os.getenv('STORAGE_URL') or next((v for k,v in os.environ.items() if k.endswith(('_DATABASE_URL','_POSTGRES_URL')) and v.strip()),'')).strip()
if DB_URL.startswith('postgres://'): DB_URL=DB_URL.replace('postgres://','postgresql://',1)
_schema_ready=False
def find_song():
 p=os.path.join(app.root_path,'song.mp3')
 if os.path.isfile(p): return 'song.mp3'
 for name in sorted(os.listdir(app.root_path)):
  if name.lower().endswith(('.mp3','.mpeg')) and os.path.isfile(os.path.join(app.root_path,name)): return name
 return None
def db():
 global _schema_ready
 if DB_URL:
  import psycopg
  from psycopg.rows import dict_row
  c=psycopg.connect(DB_URL,row_factory=dict_row)
  if not _schema_ready:
   c.execute('CREATE TABLE IF NOT EXISTS responses(id SERIAL PRIMARY KEY, kind TEXT, name TEXT, attendance TEXT, guests INTEGER, message TEXT, created TIMESTAMP DEFAULT CURRENT_TIMESTAMP)')
   c.commit()
   _schema_ready=True
  return c
 c=sqlite3.connect(DB); c.row_factory=sqlite3.Row
 c.execute('CREATE TABLE IF NOT EXISTS responses(id INTEGER PRIMARY KEY, kind TEXT, name TEXT, attendance TEXT, guests INTEGER, message TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)')
 return c
def q(sql): return sql.replace('?','%s') if DB_URL else sql
def fetch_rows():
 sel="SELECT id,kind,name,attendance,guests,message,TO_CHAR(created,'YYYY-MM-DD HH24:MI:SS') AS created FROM responses ORDER BY id DESC" if DB_URL else "SELECT id,kind,name,attendance,guests,message,created FROM responses ORDER BY id DESC"
 with closing(db()) as c: return c.execute(sel).fetchall()
@app.get('/')
def guest(): return send_from_directory(app.root_path,'index.html')
@app.get('/song.mp3')
def song():
 name=find_song()
 if not name: return 'No song uploaded',404
 return send_from_directory(app.root_path,name,mimetype='audio/mpeg',conditional=True)
@app.post('/api/response')
def submit():
 v=request.get_json(silent=True)
 if not isinstance(v,dict): v={}
 kind=v.get('kind'); name=str(v.get('name') or '').strip(); msg=str(v.get('message') or '').strip(); att=v.get('attendance') or ''; n=v.get('guests',0)
 if kind not in ('rsvp','wish') or not name or len(name)>100 or len(msg)>1500: return jsonify(error='Invalid response'),400
 if kind=='rsvp':
  if att not in ('Joyfully accepts','Regretfully declines') or type(n)!=int or not 0<=n<=20 or (att=='Joyfully accepts' and n<1): return jsonify(error='Invalid attendance'),400
  if att=='Regretfully declines': n=0
 else:
  if not msg:return jsonify(error='Please enter a wish'),400
  att='';n=0
 with closing(db()) as c, c:
  c.execute(q('INSERT INTO responses(kind,name,attendance,guests,message) VALUES(?,?,?,?,?)'),(kind,name,att,n,msg))
 return jsonify(ok=True)
@app.route('/owner',methods=['GET','POST'])
def owner():
 if request.method=='POST':
  if hmac.compare_digest(request.form.get('password','').encode(),password.encode()):session.clear();session['owner']=True;session['csrf']=secrets.token_urlsafe(24);return redirect('/owner')
  return render_template_string(LOGIN,error='Incorrect password'),401
 if not session.get('owner'):return render_template_string(LOGIN,error='')
 csrf=session.setdefault('csrf',secrets.token_urlsafe(24))
 rows=fetch_rows()
 return render_template_string(DASH,rows=rows,yes=sum(r['guests'] for r in rows if r['attendance']=='Joyfully accepts'),no=sum(r['attendance']=='Regretfully declines' for r in rows),wishes=sum(r['kind']=='wish' for r in rows),csrf=csrf)
@app.post('/owner/delete/<int:rid>')
def delete_response(rid):
 if not session.get('owner') or not hmac.compare_digest(request.form.get('csrf',''),session.get('csrf','!')):return 'Forbidden',403
 with closing(db()) as c, c: c.execute(q('DELETE FROM responses WHERE id=?'),(rid,))
 return redirect('/owner')
@app.post('/logout')
def logout():
 if not hmac.compare_digest(request.form.get('csrf',''),session.get('csrf','!')):return 'Forbidden',403
 session.clear();return redirect('/owner')
@app.get('/owner/export')
def export():
 if not session.get('owner'):return 'Unauthorized',401
 rows=fetch_rows()
 out=io.StringIO(); w=csv.writer(out);w.writerow(['ID','Type','Name','Attendance','Guests','Message','UTC received']);
 cols=('id','kind','name','attendance','guests','message','created')
 for r in rows:w.writerow(["'"+r[k] if isinstance(r[k],str) and r[k].lstrip().startswith(('=','+','-','@','\t','\r')) else r[k] for k in cols])
 return Response(out.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=wedding-responses.csv','Cache-Control':'no-store'})
@app.after_request
def headers(r):
 if request.path.startswith('/owner'):r.headers['Cache-Control']='no-store'
 r.headers['X-Content-Type-Options']='nosniff';return r
STYLE='''<meta name="viewport" content="width=device-width, initial-scale=1"><style>*{box-sizing:border-box}body{background:#300d09;color:#fff5df;font:16px Georgia;margin:0;padding:24px}main{max-width:1050px;margin:auto}h1{color:#f8df9b;font-weight:normal;font-size:clamp(24px,6vw,34px);margin:10px 0}h2{font-size:clamp(20px,5vw,26px)}a,button{background:#f8df9b;color:#300d09;padding:12px 18px;border:0;border-radius:8px;text-decoration:none;display:inline-flex;align-items:center;justify-content:center;min-height:44px;font:inherit;cursor:pointer}input{padding:14px;width:100%;margin:12px 0;border-radius:8px;font-size:16px}article{background:#4b120e;border:1px solid #a87b45;padding:20px;border-radius:14px;margin:12px 0;overflow-wrap:anywhere}.stats{display:flex;flex-wrap:wrap;gap:12px;margin:12px 0}.stats article{flex:1 1 140px;min-width:120px;margin:0}.actions{display:flex;flex-wrap:wrap;gap:10px;margin:16px 0}.card-head{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}.del-form{width:auto;margin:0}.del-btn{background:transparent;color:#f8df9b;border:1px solid #a87b45;padding:6px 12px;min-height:36px;font-size:14px;width:auto}small{color:#e4bd8c}form{max-width:420px;width:100%}@media(max-width:600px){body{padding:16px}article{padding:16px}.stats article{min-width:110px}.actions a,form button:not(.del-btn){width:100%}}</style>'''
LOGIN=STYLE+'''<main><h1>R ♥ D · Private owner access</h1><article><form method="post"><label>Owner password<input type="password" name="password" required autocomplete="current-password"></label><button>Sign in</button><p>{{error}}</p></form></article><a href="/">Guest invitation</a></main>'''
DASH=STYLE+'''<main><small>PRIVATE WEDDING DASHBOARD</small><h1>Roshan &amp; Deeksha</h1><div class="stats"><article><small>Confirmed people</small><h1>{{yes}}</h1></article><article><small>Declined responses</small><h1>{{no}}</h1></article><article><small>Wedding wishes</small><h1>{{wishes}}</h1></article></div><div class="actions"><a href="/owner/export">Export CSV</a><a href="/owner">Refresh</a><a href="/">Guest view</a></div><h2>Guest responses</h2>{% for r in rows %}<article><div class="card-head"><small>{{r.created}} UTC · {{r.kind|upper}}</small><form class="del-form" action="/owner/delete/{{r.id}}" method="post" onsubmit="return confirm('Delete this response?')"><input type="hidden" name="csrf" value="{{csrf}}"><button class="del-btn">Delete</button></form></div><h2>{{r.name}}</h2>{% if r.kind=='rsvp' %}<p>{{r.attendance}} · {{r.guests}} guests</p>{% endif %}<p>{{r.message}}</p></article>{% else %}<p>No responses yet.</p>{% endfor %}<form action="/logout" method="post"><input type="hidden" name="csrf" value="{{csrf}}"><button>Sign out</button></form></main>'''
if __name__=='__main__':app.run(host='0.0.0.0',port=int(os.getenv('PORT','8000')))
