"""Workflow, authorization and booking conflict checks. Uses a disposable database."""
import os,tempfile,unittest
_temp=tempfile.TemporaryDirectory();os.environ['AGRISHARE_DB']=os.path.join(_temp.name,'test.db')
from app import app
class Workflow(unittest.TestCase):
 def client(self,mobile,role):
  c=app.test_client();token=c.get('/api/session').json['csrf'];r=c.post('/api/auth',json=dict(mobile=mobile,password='AgriShare@123',role=role),headers={'X-CSRF-Token':token});self.assertEqual(r.status_code,200);return c,{'X-CSRF-Token':r.json['csrf']}
 def test_workflow(self):
  f,fh=self.client('9000000001','Farmer');o,oh=self.client('9000000002','Owner');a,ah=self.client('9000000003','Admin')
  self.assertEqual(len(f.get('/api/equipment').json),14)
  self.assertEqual(len({e['village'] for e in f.get('/api/equipment').json}),7)
  self.assertEqual(f.get('/api/users').status_code,403)
  self.assertEqual(f.post('/api/owner-equipment',json={},headers=fh).status_code,403)
  self.assertEqual(f.post('/api/predict',json=dict(crop='Paddy',soil='Clay',task='Harvesting',area=2),headers=fh).json['recommended'],'Combine Harvester')
  self.assertEqual(f.post('/api/predict',json=dict(crop='Paddy',soil='Clay',task='Harvesting',area=-1),headers=fh).status_code,400)
  from datetime import date,timedelta
  d=(date.today()+timedelta(days=1)).isoformat();data=dict(equipment_id=1,start=d,end=d,area=3)
  self.assertEqual(f.post('/api/bookings',json=data).status_code,403)
  r=f.post('/api/bookings',json=data,headers=fh);self.assertEqual(r.status_code,200);bid=r.json[0]['id']
  self.assertEqual(f.post('/api/bookings/'+str(bid),json={'status':'Approved'},headers=fh).status_code,403)
  r=f.post('/api/bookings',json=data,headers=fh);bid2=r.json[0]['id']
  self.assertEqual(o.post('/api/bookings/'+str(bid),json={'status':'Approved'},headers=oh).status_code,200)
  self.assertEqual(o.post('/api/bookings/'+str(bid2),json={'status':'Approved'},headers=oh).status_code,409)
  self.assertEqual(f.post('/api/bookings',json=data,headers=fh).status_code,409)
  self.assertGreater(len(o.get('/api/notifications').json),0)
  self.assertEqual(len(f.get('/api/availability/1').json),1)
  self.assertEqual(f.post('/api/reviews',json=dict(booking_id=bid,rating=5,comment='Good equipment'),headers=fh).status_code,403)
  self.assertEqual(o.post('/api/bookings/'+str(bid),json={'status':'Completed'},headers=oh).status_code,200)
  self.assertEqual(f.post('/api/reviews',json=dict(booking_id=bid,rating=5,comment='Good equipment'),headers=fh).status_code,200)
  self.assertEqual(f.post('/api/reviews',json=dict(booking_id=bid,rating=5,comment='Duplicate'),headers=fh).status_code,409)
  self.assertEqual(f.get('/api/reviews/1').json[0]['rating'],5)
  self.assertEqual(o.post('/api/equipment/1',json=dict(rate=1300,capacity=1.2,description='Operator included',village='Belakavadi'),headers=oh).status_code,200)
  self.assertEqual(next(e for e in o.get('/api/owner-equipment').json if e['id']==1)['village'],'Belakavadi')
  self.assertEqual(len(f.get('/api/equipment').json),13)
  a.post('/api/equipment/1',json={'approved':1},headers=ah)
  self.assertEqual(o.post('/api/equipment/1',json={'image':'data:image/png;base64,bad'},headers=oh).status_code,400)
  self.assertEqual(o.post('/api/owner-equipment',json=dict(name='Test Tractor',task='Land preparation',rate=1000,capacity=1,village='Mysuru'),headers=oh).status_code,200)
  eq=a.get('/api/owner-equipment').json[-1];self.assertEqual(eq['approved'],0)
  self.assertEqual(len(f.get('/api/equipment').json),14)
  a.post('/api/equipment/'+str(eq['id']),json={'approved':1},headers=ah)
  self.assertEqual(len(f.get('/api/equipment').json),15)
  a.post('/api/users/1',json={'active':0},headers=ah)
  self.assertEqual(f.get('/api/bookings').status_code,401)
  self.assertEqual(a.post('/api/auth',json=dict(mobile='9888888888',password='newpass123',role='Admin',name='Bad',village='X',register=True),headers=ah).status_code,400)
 def test_registration(self):
  c=app.test_client();h={'X-CSRF-Token':c.get('/api/session').json['csrf']};data=dict(register=True,name='Test Farmer',village='Bannur',mobile='9888888888',password='strongpass123',role='Farmer')
  r=c.post('/api/auth',json=data,headers=h);self.assertEqual(r.status_code,200);h={'X-CSRF-Token':r.json['csrf']}
  self.assertEqual(c.get('/api/bookings').json,[])
  self.assertEqual(c.post('/api/auth',json=data,headers=h).status_code,409)
if __name__=='__main__':unittest.main()
