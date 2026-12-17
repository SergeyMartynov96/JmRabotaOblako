"""Read agreed arrival dates; output only an encrypted review bundle."""
import sys,os,datetime as dt,json,tempfile
from pathlib import Path
from decimal import Decimal,ROUND_HALF_UP
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import cloud_readonly_test as ro
from cloud_production import report,card,total
from daily_metrics.io import csv_sheet
from telegram_reports.security import seal_images
from playwright.sync_api import sync_playwright
BOOK='17RaOtwXEzD6X6nhHgRRlCj1xKaasKqZA7V22R-V8WC0'
STORES=[('Х76',401,580030514,18),('К44',140,293705136,20)]
def match(name,headers):
    if 'мамадалиев' in ro.normalize(name):
        found=[c for c,h in enumerate(headers) if 'абзалов' in ro.normalize(h)]
        if len(found)==1:return found[0]
    return ro.supplier_column(name,headers)
def main():
    dates=[dt.date.fromisoformat(x) for x in os.environ['REVIEW_DATES'].split(',')]
    if len(dates)!=4 or len(set(dates))!=4:raise ValueError('Exactly four unique dates required')
    if max(dates)-min(dates)>dt.timedelta(days=14):raise ValueError('Review period exceeds two weeks')
    if not os.environ.get('REVIEW_PUBLIC_KEY'):raise ValueError('Encrypted output key required')
    out=[]
    with sync_playwright() as pw:
        import shutil
        browser=pw.chromium.launch(headless=True,executable_path=shutil.which('google-chrome'))
        context=browser.new_context()
        try:
            client=ro.ReadOnlySU(context);client.login();seen=set()
            for name,dep,gid,foodend in STORES:
                rows=csv_sheet(BOOK,gid);headers=rows[2]
                info=json.loads(client.request('/dashboad/api/header?departmentId='+str(dep)))
                assert info.get('success') and info['department_info']['id']==dep
                title=info['department_info']['title']
                for day in dates:
                    groups={};skipped=0
                    for x in report(client,dep,title,day.strftime('%d.%m.%Y'),arrival=True):
                        if any(w in x['status'].casefold() for w in ('отмен','отказ','удален')):continue
                        c=match(x['supplier'],headers)
                        if c is None or c in (0,1,foodend) or c==len(headers)-1:skipped+=1;continue
                        if x['id'] in seen:raise ValueError('Duplicate ID across arrival dates')
                        seen.add(x['id'])
                        doc=card(client,x['id'],title,x['supplier'],day.strftime('%d.%m.%Y'))
                        g=groups.setdefault(str(c),{'supplier':headers[c],'amount':Decimal(0),'cards':[]})
                        g['amount']+=total(doc.items)
                        g['cards'].append({'id':x['id'],'supplier':x['supplier'],'status':x['status'],'amount':str(total(doc.items))})
                    for g in groups.values():
                        g['rounded']=int(g['amount'].quantize(Decimal(1),rounding=ROUND_HALF_UP));g['amount']=str(g['amount'])
                    out.append({'store':name,'day':day.isoformat(),'groups':groups,'skipped':skipped,'foodend':foodend})
                    print(name+': verified arrival date '+day.isoformat()+', suppliers='+str(len(groups)),flush=True)
        finally:context.close();browser.close()
    with tempfile.TemporaryDirectory() as temp:
        Path(temp,'review.json').write_text(json.dumps(out,ensure_ascii=False))
        seal_images(temp,os.environ['REVIEW_PUBLIC_KEY'],'review.enc.json')
    print('Encrypted review complete; application writes=0, sheet writes=0',flush=True)
if __name__=='__main__':main()
