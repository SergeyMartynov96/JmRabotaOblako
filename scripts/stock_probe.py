"""Manual read-only discovery of the stock movement report; no data writes."""
import sys,json,urllib.parse,re
from html.parser import HTMLParser
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from daily_metrics.session import ReportSUReports
from daily_metrics.io import SU
class Form(HTMLParser):
 def __init__(self):super().__init__();self.links=[];self.controls=[];self.text=[];self.anchor=None;self.label=None;self.labels=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag=='a':self.anchor=[a.get('href',''),'']
  if tag in ('label','option'):self.label=[tag,a.get('for',a.get('value','')),'']
  if tag in ('iframe','frame'):self.controls.append([tag,{'src':a.get('src','')}])
  if tag in ('input','select','form','option','button','label'):
   safe={k:v for k,v in a.items() if k in ('name','id','type','action','method','multiple','for','placeholder')}
   if tag=='option':safe['value']=a.get('value','')
   if a.get('type') not in ('hidden','password'):self.controls.append([tag,safe])
   elif a.get('type')=='hidden' and a.get('name','').startswith('MovementProducts['):self.controls.append([tag,{'name':a['name'],'value':a.get('value','')}])
 def handle_data(self,data):
  if self.anchor:self.anchor[1]+=data.strip()+' '
  if self.label:self.label[2]+=data.strip()+' '
 def handle_endtag(self,tag):
  if tag=='a' and self.anchor:self.links.append(self.anchor);self.anchor=None
  if tag in ('label','option') and self.label:self.labels.append(self.label);self.label=None

def main():
 c=ReportSUReports();c.ensure_authenticated();root=c.request('/');p=Form();p.feed(root)
 turnover=[url for url,title in p.links if title.strip()=='Товарооборот']
 if len(turnover)!=1:raise ValueError('Turnover navigation missing')
 with c.opener.open(urllib.parse.urljoin(SU,turnover[0]),timeout=60) as response:menu=response.read().decode()
 p=Form();p.feed(menu)
 links=[(url,title.strip()) for url,title in p.links if re.search('движ|остат|stock|movement',url+' '+title,re.I)]
 print(json.dumps({'report_links':links},ensure_ascii=False),flush=True)
 for href,title in links[:8]:
  url=urllib.parse.urljoin(SU,href);u=urllib.parse.urlsplit(url)
  if u.netloc!=urllib.parse.urlsplit(SU).netloc or u.path!='/turnover/movementProducts/report':continue
  with c.opener.open(url,timeout=60) as r:
   if urllib.parse.urlsplit(r.url).netloc!=u.netloc:raise ValueError('Unexpected redirect')
   html=r.read().decode()
  form=Form();form.feed(html)
  print(json.dumps({'report':title,'path':u.path,'controls':form.controls,'labels':form.labels,'widget_config':[line.strip()[:3000] for line in html.splitlines() if any(x in line for x in ('nomenclature_id','menu_product_id','search_department_ids','export','Export','url:','url :','source:'))][:50]},ensure_ascii=False),flush=True)
  # Follow only autocomplete URLs present in this exact report document.
  paths=sorted(set(re.findall(r'''["'](/[^"'<>\s]+)["']''',html.replace('\\/','/'))))
  source_literals=re.findall(r"['\"]source['\"]\s*:\s*['\"]([^'\"]+)['\"]",html)
  decoded=[re.sub(r'\\x([0-9a-fA-F]{2})',lambda m:chr(int(m[1],16)),x).replace('\\/','/') for x in source_literals]
  lookup=[x for x in decoded if urllib.parse.urlsplit(x).path=='/turnover/movementProducts/nomAC']
  print(json.dumps({'nomenclature_lookup_found':len(lookup)==1}),flush=True)
  if len(lookup)!=1:continue
  with c.opener.open(SU+lookup[0]+('&' if '?' in lookup[0] else '?')+urllib.parse.urlencode({'term':'сыр'}),timeout=60) as response:items=json.loads(response.read())
  if not isinstance(items,list):raise ValueError('Autocomplete schema changed')
  chosen=[item for item in items if isinstance(item,dict) and str(item.get('id','')).isdigit()][:3]
  if len(chosen)!=3:raise ValueError('Three products not found')
  import datetime as dt,os,tempfile
  from zoneinfo import ZoneInfo
  from telegram_reports.security import seal_images
  day=dt.datetime.now(ZoneInfo('Asia/Yekaterinburg')).date().strftime('%d.%m.%Y')
  query={'MovementProducts[dateFrom]':day,'MovementProducts[dateTo]':day,'MovementProducts[type]':'3','MovementProducts[search_department_ids][]':['153'],'MovementProducts[nomenclature_id][]':[str(item['id']) for item in chosen]}
  with c.opener.open(SU+u.path+'?'+urllib.parse.urlencode(query,doseq=True),timeout=180) as response:result=response.read().decode()
  from cloud_readonly_test import Document
  doc=Document();doc.feed(result)
  data={'date':day,'department':153,'products':chosen,'rows':doc.rows,'export_paths':sorted(set(re.findall(r'''["']([^"'<>\s]*(?:export|Export)[^"'<>\s]*)["']''',result)))}
  with tempfile.TemporaryDirectory() as temp:
   Path(temp,'stock.json').write_text(json.dumps(data,ensure_ascii=False));seal_images(temp,os.environ['REVIEW_PUBLIC_KEY'],'stock.enc.json')
  print(json.dumps({'selected_products':3,'report_rows':len(doc.rows),'writes':0}),flush=True)

if __name__=='__main__':
 try:main()
 except Exception as e:print(json.dumps({'error_type':type(e).__name__}));raise SystemExit(1) from None
