"""Read yesterday's M42/G34 requests and verify complete supplier-arrival sums."""
import sys,os,json,datetime as dt,tempfile,shutil
from pathlib import Path
from decimal import Decimal,ROUND_HALF_UP
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import cloud_readonly_test as ro
from cloud_production import report,card,total
from telegram_reports.security import seal_images
from playwright.sync_api import sync_playwright

def active(x):return not any(w in x['status'].casefold() for w in ('отмен','отказ','удален'))
def main():
 day=dt.datetime.now(ZoneInfo('Asia/Yekaterinburg')).date()-dt.timedelta(days=1)
 result={'created_day':day.isoformat(),'branches':[]}
 with sync_playwright() as pw:
  browser=pw.chromium.launch(headless=True,executable_path=shutil.which('google-chrome'))
  context=browser.new_context()
  try:
   from telegram_reports.session import report_bi,ReportSUReports
   transport=ReportSUReports();bi=report_bi(browser,transport);bi.authenticate()
   client=ro.ReadOnlySU(bi.context);client.opener=transport.opener;client.browser_transport=True
   for name,dep,book,gid in ro.BRANCHES:
    if name not in ('М42','Г34'):continue
    headers,rows=ro.spreadsheet(book,gid)
    title=json.loads(client.request('/dashboad/api/header?departmentId='+str(dep)))['department_info']['title']
    targets={};created=[]
    for x in report(client,dep,title,day.strftime('%d.%m.%Y')):
     if not active(x):continue
     col=ro.supplier_column(x['supplier'],headers)
     if col is None:continue
     if name=='М42' and not any(k in ro.normalize(x['supplier']) for k in ('веселов','парамон','сираз','мазров')):continue
     doc=card(client,x['id'],title,x['supplier']);arrival=doc.field('Дата привоза заявки')
     targets[col,arrival]=x['supplier'];created.append(dict(x,arrival=arrival))
    groups=[];cache={}
    if name=='Г34':
     for arrival in sorted({arrival for col,arrival in targets}):
      cache[arrival]=report(client,dep,title,arrival,arrival=True)
      for x in cache[arrival]:
       col=ro.supplier_column(x['supplier'],headers)
       if active(x) and col is not None:targets[col,arrival]=x['supplier']
    for (col,arrival),supplier in targets.items():
     if arrival not in cache:cache[arrival]=report(client,dep,title,arrival,arrival=True)
     matched=[x for x in cache[arrival] if active(x) and ro.supplier_column(x['supplier'],headers)==col]
     if not matched:raise ValueError('Arrival requests missing')
     amount=Decimal(0);cards=[]
     for x in matched:
      doc=card(client,x['id'],title,x['supplier'],arrival);n=total(doc.items);amount+=n;cards.append(dict(x,amount=str(n)))
     rr=[i for i,row in enumerate(rows) if len(row)>1 and row[1]==arrival]
     if len(rr)!=1:raise ValueError('Arrival destination missing or ambiguous')
     r=rr[0];old=rows[r][col] if col<len(rows[r]) else ''
     groups.append({'row':r,'col':col,'supplier':headers[col],'arrival':arrival,'old':old,'amount':str(amount),'rounded':int(amount.quantize(Decimal(1),rounding=ROUND_HALF_UP)),'cards':cards})
    result['branches'].append({'name':name,'book':book,'gid':int(gid),'groups':groups,'created':created})
    print(name+': verified supplier/date groups='+str(len(groups)),flush=True)
  finally:context.close();browser.close()
 with tempfile.TemporaryDirectory() as temp:
  Path(temp,'supplier-review.json').write_text(json.dumps(result,ensure_ascii=False));seal_images(temp,os.environ['REVIEW_PUBLIC_KEY'],'supplier-review.enc.json')
 print('SU writes=0; Sheets writes=0',flush=True)
if __name__=='__main__':
 try:main()
 except Exception as e:print(json.dumps({'error_type':type(e).__name__}));raise SystemExit(1) from None
