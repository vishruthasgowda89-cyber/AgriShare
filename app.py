import os,sqlite3,secrets,time,math,re,json
from pathlib import Path
from functools import wraps
from flask import Flask,request,jsonify,session,send_from_directory
from werkzeug.security import generate_password_hash,check_password_hash
from ml import train,CATALOG,CROPS,SOILS,TASKS,features
ROOT=Path(__file__).parent
VILLAGES=json.loads((ROOT/'static/villages.json').read_text())
app=Flask(__name__,static_folder='static');app.secret_key=os.environ.get('AGRISHARE_SECRET') or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax',MAX_CONTENT_LENGTH=1024*1024)
DB=os.environ.get('AGRISHARE_DB',str(ROOT/'data/agrishare.db'))
clf,reg,metrics=train()
def db():
 c=sqlite3.connect(DB);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c

def initialize():
 with db() as c:
  c.executescript('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,name TEXT NOT NULL,mobile TEXT UNIQUE NOT NULL,password TEXT NOT NULL,role TEXT NOT NULL,village TEXT NOT NULL,active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS equipment(id INTEGER PRIMARY KEY,owner_id INTEGER REFERENCES users(id),name TEXT NOT NULL,task TEXT NOT NULL,rate REAL NOT NULL,capacity REAL NOT NULL,village TEXT NOT NULL,kind TEXT NOT NULL,approved INTEGER DEFAULT 1,available INTEGER DEFAULT 1,description TEXT DEFAULT '',image TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS bookings(id INTEGER PRIMARY KEY,equipment_id INTEGER REFERENCES equipment(id),farmer_id INTEGER REFERENCES users(id),start TEXT NOT NULL,end TEXT NOT NULL,area REAL NOT NULL,quoted REAL NOT NULL,status TEXT DEFAULT 'Pending',created TEXT DEFAULT CURRENT_TIMESTAMP);
''')
  if not c.execute('SELECT 1 FROM users').fetchone():
   for name,mobile,role in [('Demo Farmer','9000000001','Farmer'),('Demo Owner','9000000002','Owner'),('Administrator','9000000003','Admin')]:
    c.execute('INSERT INTO users(name,mobile,password,role,village) VALUES(?,?,?,?,?)',(name,mobile,generate_password_hash('AgriShare@123'),role,'Bannur'))
   for index,(name,task,rate,capacity,kind) in enumerate(CATALOG):c.execute('INSERT INTO equipment(owner_id,name,task,rate,capacity,village,kind) VALUES(2,?,?,?,?,?,?)',(name,task,rate,capacity,VILLAGES[index%len(VILLAGES)],kind))
initialize()
with db() as c:
 c.executescript("""CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY,user_id INTEGER REFERENCES users(id),message TEXT NOT NULL,seen INTEGER DEFAULT 0,created TEXT DEFAULT CURRENT_TIMESTAMP);
 CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY,booking_id INTEGER UNIQUE REFERENCES bookings(id),farmer_id INTEGER REFERENCES users(id),equipment_id INTEGER REFERENCES equipment(id),rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),comment TEXT NOT NULL,created TEXT DEFAULT CURRENT_TIMESTAMP);""")
def notify(c,uid,message):c.execute('INSERT INTO notifications(user_id,message) VALUES(?,?)',(uid,message))
def guard(*roles):
 def deco(fn):
  @wraps(fn)
  def inner(*a,**kw):
   with db() as c:u=c.execute('SELECT * FROM users WHERE id=?',(session.get('uid',-1),)).fetchone()
   if not u or not u['active']:return jsonify(error='Please sign in.'),401
   if roles and u['role'] not in roles:return jsonify(error='Permission denied.'),403
   if request.method!='GET' and request.headers.get('X-CSRF-Token')!=session.get('csrf'):return jsonify(error='Session expired. Reload and sign in.'),403
   request.user=dict(u);return fn(*a,**kw)
  return inner
 return deco
@app.errorhandler(ValueError)
@app.errorhandler(KeyError)
@app.errorhandler(TypeError)
def bad(e):return jsonify(error='Check your entries and try again.'),400
@app.get('/')
def home():return send_from_directory(app.static_folder,'index.html')
@app.get('/api/session')
def current():
 session.setdefault('csrf',secrets.token_hex(24))
 with db() as c:u=c.execute('SELECT id,name,mobile,role,village FROM users WHERE id=? AND active=1',(session.get('uid',-1),)).fetchone()
 return jsonify(user=dict(u) if u else None,csrf=session['csrf'])
ATTEMPTS={}
@app.post('/api/auth')
def auth():
 d=request.get_json();mobile=d.get('mobile','');pw=d.get('password','');role=d.get('role');now=time.time();key=(request.remote_addr,mobile)
 recent=[x for x in ATTEMPTS.get(key,[]) if now-x<300];ATTEMPTS[key]=recent
 if len(recent)>=10:return jsonify(error='Too many attempts. Try again in five minutes.'),429
 if not re.fullmatch(r'[6-9]\d{9}',mobile):raise ValueError()
 if request.headers.get('X-CSRF-Token')!=session.get('csrf'):return jsonify(error='Reload the page and try again.'),403
 with db() as c:
  if d.get('register'):
   if role not in ['Farmer','Owner'] or len(pw)<8 or not d.get('name','').strip() or not d.get('village','').strip():raise ValueError()
   try:c.execute('INSERT INTO users(name,mobile,password,role,village) VALUES(?,?,?,?,?)',(d['name'].strip()[:80],mobile,generate_password_hash(pw),role,d['village'].strip()[:80]))
   except sqlite3.IntegrityError:return jsonify(error='This mobile number is already registered.'),409
  u=c.execute('SELECT * FROM users WHERE mobile=?',(mobile,)).fetchone()
  if not u or not check_password_hash(u['password'],pw) or u['role']!=role or not u['active']:
   recent.append(now);return jsonify(error='Invalid mobile number, password, role, or inactive account.'),401
  session.clear();session['uid']=u['id'];session['csrf']=secrets.token_hex(24)
 return current()
@app.post('/api/logout')
@guard()
def logout():session.clear();return jsonify(ok=True)
@app.get('/api/equipment')
def equipment():
 with db() as c:rows=c.execute('SELECT e.*,u.name owner,(SELECT ROUND(AVG(rating),1) FROM reviews r WHERE r.equipment_id=e.id) rating FROM equipment e JOIN users u ON e.owner_id=u.id WHERE e.approved=1 AND u.active=1').fetchall()
 return jsonify([dict(r) for r in rows])
@app.get('/api/meta')
def meta():return jsonify(crops=CROPS,soils=SOILS,tasks=TASKS,metrics=metrics)
@app.post('/api/predict')
@guard('Farmer','Owner','Admin')
def predict():
 d=request.get_json();area=float(d['area']);x=features(d['crop'],d['soil'],d['task'],area)
 if not .25<=area<=30:raise ValueError()
 idx=int(clf.predict([x])[0]);equipment_id=d.get('equipment_id')
 with db() as c:
  if equipment_id:
   e=c.execute('SELECT * FROM equipment WHERE id=? AND approved=1',(equipment_id,)).fetchone()
   if not e:raise ValueError()
   idx=next((i for i,row in enumerate(CATALOG) if row[0]==e['name']),-1)
   if idx<0:return jsonify(error='ML cost estimates currently support the 14 catalogue types. Use the listed rate and capacity for custom equipment.'),400
   x=features(d['crop'],d['soil'],e['task'],area)
  else:e=c.execute('SELECT * FROM equipment WHERE name=? AND approved=1 AND available=1',(CATALOG[idx][0],)).fetchone()
 estimate=float(reg.predict([x+[idx]])[0]);hours=max(1,area/(e['capacity'] if e else CATALOG[idx][3]));quote=math.ceil(hours)*(e['rate'] if e else CATALOG[idx][2])
 return jsonify(recommended=CATALOG[idx][0],equipment=dict(e) if e else None,ml_cost=round(estimate),hours=round(hours,1),quote=round(quote),note='Synthetic-data RF estimate. Owner quote uses rounded-up hours × listed hourly rate; transport, fuel and operator charges must be confirmed.')
@app.route('/api/bookings',methods=['GET','POST'])
@guard('Farmer','Owner','Admin')
def bookings():
 u=request.user
 with db() as c:
  if request.method=='POST':
   if u['role']!='Farmer':return jsonify(error='Only farmers can book.'),403
   from datetime import date
   d=request.get_json();start=date.fromisoformat(d['start']);end=date.fromisoformat(d['end']);area=float(d['area'])
   if start<date.today() or end<start or (end-start).days>90 or not .25<=area<=30:raise ValueError()
   e=c.execute('SELECT * FROM equipment WHERE id=? AND approved=1 AND available=1 AND owner_id IN (SELECT id FROM users WHERE active=1)',(d['equipment_id'],)).fetchone()
   if not e:raise ValueError()
   conflict=c.execute("SELECT 1 FROM bookings WHERE equipment_id=? AND status='Approved' AND start<=? AND end>=?",(e['id'],end.isoformat(),start.isoformat())).fetchone()
   if conflict:return jsonify(error='Equipment is already booked for these dates.'),409
   quote=math.ceil(max(1,area/e['capacity']))*e['rate']
   c.execute('INSERT INTO bookings(equipment_id,farmer_id,start,end,area,quoted) VALUES(?,?,?,?,?,?)',(e['id'],u['id'],start.isoformat(),end.isoformat(),area,quote))
   notify(c,e['owner_id'],u['name']+' requested '+e['name']+' for '+start.isoformat())
  query='SELECT b.*,e.name,e.owner_id,e.village,f.name farmer,f.mobile farmer_mobile,o.name owner,o.mobile owner_mobile,(SELECT rating FROM reviews r WHERE r.booking_id=b.id) reviewed FROM bookings b JOIN equipment e ON b.equipment_id=e.id JOIN users f ON b.farmer_id=f.id JOIN users o ON e.owner_id=o.id'
  args=[]
  if u['role']=='Farmer':query+=' WHERE b.farmer_id=?';args=[u['id']]
  if u['role']=='Owner':query+=' WHERE e.owner_id=?';args=[u['id']]
  return jsonify([dict(r) for r in c.execute(query+' ORDER BY b.id DESC',args)])
@app.post('/api/bookings/<int:bid>')
@guard('Farmer','Owner','Admin')
def change_booking(bid):
 status=request.get_json()['status'];u=request.user
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  b=c.execute('SELECT b.*,e.owner_id FROM bookings b JOIN equipment e ON e.id=b.equipment_id WHERE b.id=?',(bid,)).fetchone()
  if not b:return jsonify(error='Booking not found.'),404
  allowed=(u['role']=='Admin' or u['role']=='Owner' and b['owner_id']==u['id'])
  if u['role']=='Farmer':allowed=b['farmer_id']==u['id'] and status=='Cancelled'
  if not allowed or b['status'] not in ['Pending','Approved']:return jsonify(error='This action is not allowed.'),403
  if status not in ['Approved','Rejected','Cancelled','Completed'] or (b['status']=='Pending' and status=='Completed') or (b['status']=='Approved' and status in ['Approved','Rejected']):raise ValueError()
  if status=='Approved' and c.execute("SELECT 1 FROM bookings WHERE equipment_id=? AND id!=? AND status='Approved' AND start<=? AND end>=?",(b['equipment_id'],bid,b['end'],b['start'])).fetchone():return jsonify(error='Another approved booking overlaps these dates.'),409
  c.execute('UPDATE bookings SET status=? WHERE id=?',(status,bid))
  notify(c,b['farmer_id'],'Booking #'+str(bid)+' is now '+status)
  notify(c,b['owner_id'],'Booking #'+str(bid)+' is now '+status)
 return jsonify(ok=True)
@app.route('/api/owner-equipment',methods=['GET','POST'])
@guard('Owner','Admin')
def owner_equipment():
 u=request.user
 with db() as c:
  if request.method=='POST':
   d=request.get_json();rate=float(d['rate']);capacity=float(d['capacity'])
   if not 1<=rate<=50000 or not .1<=capacity<=20 or d['task'] not in TASKS or not d['name'].strip() or not d['village'].strip():raise ValueError()
   c.execute('INSERT INTO equipment(owner_id,name,task,rate,capacity,village,kind,approved,description,image) VALUES(?,?,?,?,?,?,?,0,?,?)',(u['id'],d['name'].strip()[:80],d['task'],rate,capacity,d['village'].strip()[:80],d.get('kind','tractor'),d.get('description','')[:1000],save_image(d.get('image',''))))
   for adm in c.execute("SELECT id FROM users WHERE role='Admin' AND active=1").fetchall():notify(c,adm['id'],'New equipment listing awaiting review: '+d['name'])
  q='SELECT e.*,u.name owner,(SELECT ROUND(AVG(rating),1) FROM reviews r WHERE r.equipment_id=e.id) rating FROM equipment e JOIN users u ON u.id=e.owner_id';args=[]
  if u['role']=='Owner':q+=' WHERE owner_id=?';args=[u['id']]
  return jsonify([dict(r) for r in c.execute(q,args)])
@app.post('/api/equipment/<int:eid>')
@guard('Owner','Admin')
def update_equipment(eid):
 d=request.get_json();u=request.user
 with db() as c:
  e=c.execute('SELECT * FROM equipment WHERE id=?',(eid,)).fetchone()
  if not e or u['role']!='Admin' and e['owner_id']!=u['id']:return jsonify(error='Permission denied.'),403
  if 'approved' in d and u['role']=='Admin':
   c.execute('UPDATE equipment SET approved=? WHERE id=?',(int(bool(d['approved'])),eid))
   notify(c,e['owner_id'],e['name']+(' is published.' if d['approved'] else ' has been unpublished.'))
  if 'rate' in d and 'capacity' in d:
   rate=float(d['rate']);capacity=float(d['capacity'])
   if not 1<=rate<=50000 or not .1<=capacity<=20:raise ValueError()
   c.execute('UPDATE equipment SET rate=?,capacity=?,description=?,approved=0 WHERE id=?',(rate,capacity,d.get('description',e['description'])[:1000],eid))
  if 'village' in d:
   village=str(d['village']).strip()
   if not village or len(village)>80:raise ValueError()
   c.execute('UPDATE equipment SET village=?,approved=0 WHERE id=?',(village,eid))
  if 'image' in d:c.execute('UPDATE equipment SET image=?,approved=0 WHERE id=?',(save_image(d['image']),eid))
  if 'available' in d:c.execute('UPDATE equipment SET available=? WHERE id=?',(int(bool(d['available'])),eid))
 return jsonify(ok=True)
@app.get('/api/users')
@guard('Admin')
def users():
 with db() as c:return jsonify([dict(r) for r in c.execute('SELECT id,name,mobile,role,village,active FROM users')])
@app.post('/api/users/<int:uid>')
@guard('Admin')
def update_user(uid):
 if uid==request.user['id']:return jsonify(error='You cannot disable your own admin account.'),400
 with db() as c:c.execute("UPDATE users SET active=? WHERE id=? AND role!='Admin'",(int(bool(request.get_json()['active'])),uid))
 return jsonify(ok=True)
def save_image(data):
 if not data:return ''
 import base64,io
 from PIL import Image,ImageOps,UnidentifiedImageError
 try:
  raw=base64.b64decode(data.split(',',1)[1],validate=True)
  if len(raw)>600000:raise ValueError()
  im=Image.open(io.BytesIO(raw))
  if im.format not in ['JPEG','PNG','WEBP'] or im.width*im.height>16000000:raise ValueError()
  im=ImageOps.exif_transpose(im).convert('RGB');im.thumbnail((1000,800))
  dest=ROOT/'static/uploads';dest.mkdir(exist_ok=True);name=secrets.token_hex(16)+'.webp';im.save(dest/name,'WEBP',quality=85)
  return '/static/uploads/'+name
 except (ValueError,IndexError,UnidentifiedImageError,OSError):raise ValueError('Invalid image')
@app.route('/api/notifications',methods=['GET','POST'])
@guard()
def notifications():
 with db() as c:
  if request.method=='POST':c.execute('UPDATE notifications SET seen=1 WHERE user_id=?',(request.user['id'],))
  return jsonify([dict(r) for r in c.execute('SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100',(request.user['id'],))])
@app.get('/api/availability/<int:eid>')
def availability(eid):
 with db() as c:return jsonify([dict(r) for r in c.execute("SELECT start,end FROM bookings WHERE equipment_id=? AND status='Approved' ORDER BY start",(eid,))])
@app.get('/api/reviews/<int:eid>')
def reviews(eid):
 with db() as c:return jsonify([dict(r) for r in c.execute('SELECT r.rating,r.comment,r.created,u.name FROM reviews r JOIN users u ON u.id=r.farmer_id WHERE equipment_id=? ORDER BY r.id DESC',(eid,))])
@app.post('/api/reviews')
@guard('Farmer')
def write_review():
 d=request.get_json();rating=int(d['rating']);comment=d.get('comment','').strip()
 if rating<1 or rating>5 or not comment or len(comment)>500:raise ValueError()
 with db() as c:
  b=c.execute("SELECT * FROM bookings WHERE id=? AND farmer_id=? AND status='Completed'",(d['booking_id'],request.user['id'])).fetchone()
  if not b:return jsonify(error='Reviews are available after your rental is completed.'),403
  try:c.execute('INSERT INTO reviews(booking_id,farmer_id,equipment_id,rating,comment) VALUES(?,?,?,?,?)',(b['id'],request.user['id'],b['equipment_id'],rating,comment))
  except sqlite3.IntegrityError:return jsonify(error='You have already reviewed this booking.'),409
 return jsonify(ok=True)
if __name__=='__main__':app.run(host='127.0.0.1',port=5000,debug=False)
