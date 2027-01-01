"""Read formed requests and verify their complete arrival-day sums; no SU or Sheet writes."""
import datetime as dt,json,os,tempfile,traceback
from pathlib import Path
from decimal import Decimal,ROUND_HALF_UP
from zoneinfo import ZoneInfo
import manual_order_reader as ro
try:
 from daily_metrics.session import ReportSUReports
 from daily_metrics.config import BRANCHES
 from xk_metrics.config import STORES
 TARGETS=[(b.name,b.department,b.book,b.procurement_gid) for b in BRANCHES]+[(s.branch.name,s.branch.department,s.branch.book,s.branch.procurement_gid) for s in STORES.values()]
except ModuleNotFoundError:
 from metrics_lib.session import ReportSUReports
 from lifemart.config import BRANCHES
 TARGETS=[(b.name,b.department,b.book,b.procurement_gid) for b in BRANCHES]
def active(x):return not any(w in x['status'].casefold() for w in ('отмен','отказ','удален'))
def column(supplier,headers):
 s=ro.normalize(supplier)
 if 'мамадалиев' in s:supplier='Абзалов'
 if s in ('иванча','иван про','иванпро'):supplier='ИванПро'
 return ro.supplier_column(supplier,headers)
def main():
 day=dt.datetime.now(ZoneInfo('Asia/Yekaterinburg')).date()
 result={'created_day':day.isoformat(),'branches':[]}
 try:
  session=ReportSUReports();session.ensure_authenticated()
  client=ro.ReadOnlySU();client.opener=session.opener
  for name,dep,book,gid in TARGETS:
   entry={'name':name,'book':book,'gid':int(gid),'groups':[]};result['branches'].append(entry)
   try:
    headers,rows=ro.spreadsheet(book,gid)
    title=json.loads(client.request('/dashboad/api/header?departmentId='+str(dep)))['department_info']['title']
    targets={};created=[]
    for x in ro.report(client,dep,title,day.strftime('%d.%m.%Y')):
     if not active(x):continue
     col=column(x['supplier'],headers)
     if col is None:continue
     doc=ro.card(client,x['id'],title,x['supplier']);arrival=doc.field('Дата привоза заявки')
     targets[col,arrival]=x['supplier'];created.append(dict(x,arrival=arrival))
    entry['created']=created;cache={}
    for (col,arrival),supplier in targets.items():
     if arrival not in cache:cache[arrival]=ro.report(client,dep,title,arrival,arrival=True)
     matched=[x for x in cache[arrival] if active(x) and column(x['supplier'],headers)==col]
     if not matched:raise ValueError('Arrival requests missing')
     amount=Decimal(0);cards=[]
     for x in matched:
      doc=ro.card(client,x['id'],title,x['supplier'],arrival);n=ro.total(doc.items);amount+=n;cards.append(dict(x,amount=str(n)))
     rr=[i for i,row in enumerate(rows) if len(row)>1 and row[1]==arrival]
     if len(rr)>1:raise ValueError('Arrival destination ambiguous')
     r=rr[0] if rr else None
     old=rows[r][col] if r is not None and col<len(rows[r]) else ''
     entry['groups'].append({'row':r,'col':col,'supplier':headers[col],'arrival':arrival,'old':old,'rounded':int(amount.quantize(Decimal(1),rounding=ROUND_HALF_UP)),'cards':cards})
    print(name+': verified groups='+str(len(entry['groups'])),flush=True)
   except Exception as exc:
    entry['error']=type(exc).__name__;print(name+': '+type(exc).__name__,flush=True)
 except Exception as exc:result['error']=type(exc).__name__;print('Session: '+type(exc).__name__,flush=True)
 finally:
  with tempfile.TemporaryDirectory() as temp:
   Path(temp,'supplier-review.json').write_text(json.dumps(result,ensure_ascii=False))
   ro.seal_images(temp,os.environ['REVIEW_PUBLIC_KEY'],'supplier-review.enc.json')
if __name__=='__main__':main()
