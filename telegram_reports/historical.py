"""Manual historical BI chart export; no sheet or order writes."""
import json,shutil
from playwright.sync_api import sync_playwright
from .session import ReportSUReports,report_bi

def main():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,executable_path=shutil.which('google-chrome'))
        bi=report_bi(browser,ReportSUReports())
        try:
            from daily_metrics.extended_io import SU,BI_INDEX
            import re,html
            bi.authenticate()
            response=bi.context.request.get(SU+BI_INDEX,timeout=180000)
            document=response.text()
            print(json.dumps({'su_bi_links':re.findall(r'.{0,80}(?:dashboard/|Списания|списания).{0,160}',html.unescape(document))[:35]},ensure_ascii=False),flush=True)
            selected={37,241}
            selected.update(int(x) for x in re.findall(r'dashboard/(\d+)',document))
            for ident in sorted(selected):
                for c in bi.api(f'/api/v1/dashboard/{ident}/charts')['result']:
                    print(json.dumps({'dashboard':ident,'chart':c.get('id'),'title':c.get('slice_name')},ensure_ascii=False),flush=True)
        finally:bi.close();browser.close()
if __name__=='__main__':main()
