"""Manual historical BI chart export; no sheet or order writes."""
import json,shutil
from playwright.sync_api import sync_playwright
from .session import ReportSUReports,report_bi

def main():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,executable_path=shutil.which('google-chrome'))
        bi=report_bi(browser,ReportSUReports())
        try:
            bi.authenticate()
            detail=bi.api('/api/v1/dashboard/241')['result']
            print(json.dumps({'layout':detail.get('position_json')},ensure_ascii=False),flush=True)
            for c in bi.api('/api/v1/dashboard/241/charts')['result']:
                if c.get('slice_name') in ('Списания %','Упущенная выручка %','Продажа блюд'):
                    print(json.dumps({'selected_chart':c},ensure_ascii=False),flush=True)
        finally:bi.close();browser.close()
if __name__=='__main__':main()
