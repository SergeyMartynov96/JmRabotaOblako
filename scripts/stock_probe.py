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
if __name__=='__main__':
 try:main()
 except Exception as e:print(json.dumps({'error_type':type(e).__name__}));raise SystemExit(1) from None
