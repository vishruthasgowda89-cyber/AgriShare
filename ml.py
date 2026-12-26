"""Reproducible Random Forest training on explicitly synthetic demonstration data."""
import csv,json,random
from pathlib import Path
from sklearn.ensemble import RandomForestClassifier,RandomForestRegressor
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score,mean_absolute_error
ROOT=Path(__file__).parent
CATALOG=[
('Tractor 45 HP','Land preparation',1200,1.2,'tractor'),('Mini Tractor','Land preparation',850,.8,'tractor'),('Power Tiller','Land preparation',700,.65,'tiller'),('Rotavator','Land preparation',950,1.5,'tiller'),('MB Plough','Land preparation',750,1.1,'plough'),('Cultivator','Land preparation',650,1.6,'plough'),('Seed Drill','Sowing',600,1.4,'seeder'),('Rice Transplanter','Transplanting',1800,.75,'seeder'),('Power Sprayer','Spraying',350,1.8,'sprayer'),('Water Pump','Irrigation',250,.5,'pump'),('Power Weeder','Weeding',500,.6,'tiller'),('Combine Harvester','Harvesting',2800,1.3,'harvester'),('Multi Crop Thresher','Threshing',1000,.9,'harvester'),('Straw Baler','Baling',1400,1.2,'harvester')]
TASKS=list(dict.fromkeys(c[1] for c in CATALOG)); CROPS=['Paddy','Maize','Wheat','Sugarcane','Pulses']; SOILS=['Loamy','Clay','Sandy']
def features(crop,soil,task,area):return [CROPS.index(crop),SOILS.index(soil),TASKS.index(task),float(area)]
def train():
 r=random.Random(42); rows=[]
 for _ in range(2200):
  crop=r.choice(CROPS);soil=r.choice(SOILS);task=r.choice(TASKS);area=round(r.uniform(.25,30),2)
  options=[i for i,c in enumerate(CATALOG) if c[1]==task]
  if task=='Land preparation': idx=0 if area>6 else (2 if soil=='Clay' else 1)
  else:idx=options[0]
  hourly=CATALOG[idx][2];capacity=CATALOG[idx][3]; hours=max(1,area/capacity)*(1.18 if soil=='Clay' else 1)
  cost=round(hours*hourly*r.uniform(.9,1.1),2)
  rows.append([crop,soil,task,area,idx,cost])
 ROOT.joinpath('data').mkdir(exist_ok=True)
 with open(ROOT/'data/synthetic_training.csv','w',newline='') as f:
  w=csv.writer(f);w.writerow(['crop','soil','task','area_acres','equipment_index','cost_inr']);w.writerows(rows)
 X=[features(*row[:4]) for row in rows];y=[row[4] for row in rows];cost=[row[5] for row in rows]
 ids=list(range(len(rows)));tr,te=train_test_split(ids,test_size=.2,random_state=42)
 clf=RandomForestClassifier(n_estimators=60,max_depth=9,random_state=42).fit([X[i] for i in tr],[y[i] for i in tr])
 cost_rows=[]
 for _ in range(3500):
  idx=r.randrange(len(CATALOG));name,task,rate,cap,kind=CATALOG[idx];crop=r.choice(CROPS);soil=r.choice(SOILS);area=round(r.uniform(.25,30),2)
  amount=round(max(1,area/cap)*rate*(1.18 if soil=='Clay' else 1)*r.uniform(.9,1.1),2)
  cost_rows.append([crop,soil,task,area,idx,amount])
 with open(ROOT/'data/synthetic_cost_training.csv','w',newline='') as f:
  w=csv.writer(f);w.writerow(['crop','soil','task','area_acres','equipment_index','cost_inr']);w.writerows(cost_rows)
 ctrain,ctest=train_test_split(cost_rows,test_size=.2,random_state=42)
 reg=RandomForestRegressor(n_estimators=60,max_depth=12,random_state=42).fit([features(*v[:4])+[v[4]] for v in ctrain],[v[5] for v in ctrain])
 metrics={'data_source':'Synthetic demonstration data; not field-validated','rows':len(rows),'test_rows':len(te),'seed':42,'accuracy':accuracy_score([y[i] for i in te],clf.predict([X[i] for i in te])),'cost_rows':len(cost_rows),'cost_test_rows':len(ctest),'cost_mae_inr':mean_absolute_error([v[5] for v in ctest],reg.predict([features(*v[:4])+[v[4]] for v in ctest]))}
 (ROOT/'data/metrics.json').write_text(json.dumps(metrics,indent=2))
 def export(model,classification=False):
  result=[]
  for estimator in model.estimators_:
   t=estimator.tree_
   result.append({'left':t.children_left.tolist(),'right':t.children_right.tolist(),'feature':t.feature.tolist(),'threshold':t.threshold.tolist(),'value':[(v[0]/v[0].sum()).tolist() if classification else float(v[0][0]) for v in t.value]})
  return result
 (ROOT/'data/forest.json').write_text(json.dumps({'classifier':export(clf,True),'regressor':export(reg),'classes':clf.classes_.tolist()},separators=(',',':')))
 return clf,reg,metrics
if __name__=='__main__':print(json.dumps(train()[2],indent=2))
