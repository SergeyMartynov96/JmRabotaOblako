"""Manual historical BI chart export; no sheet or order writes."""
import json,shutil
from playwright.sync_api import sync_playwright
from .session import ReportSUReports,report_bi

def main():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,executable_path=shutil.which('google-chrome'))
        bi=report_bi(browser,ReportSUReports())
        try:
            dashboards=bi.api('/api/v1/dashboard/?q=(page_size:100)')['result']
            selected=[]
            for d in dashboards:
                title=d.get('dashboard_title','')
                if 'списан' in title.casefold():
                    selected.append(d['id']);print(json.dumps({'dashboard':d['id'],'title':title},ensure_ascii=False),flush=True)
            for ident in selected:
                for c in bi.api(f'/api/v1/dashboard/{ident}/charts')['result']:
                    print(json.dumps({'dashboard':ident,'chart':c.get('id'),'title':c.get('slice_name'),'form':c.get('form_data')},ensure_ascii=False),flush=True)
        finally:bi.close();browser.close()
if __name__=='__main__':main()
