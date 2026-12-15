"""Explicit manual, yesterday-only correction of the three approved invoice cells."""
import json,os,shutil
from playwright.sync_api import sync_playwright
from .config import BRANCHES,INVOICE_SUPPLIERS
from .core import StructureError,a1,money,number,same_cell_value,target_candidates,value
from .extended_core import extra_targets,invoice_total
from .io import csv_sheet
from .run import reporting_day
from .session import ReportSUReports
from telegram_reports.session import report_bi
from telegram_reports.invoices import fetch_invoices
from friday_meeting.native import NativeSheet


def main():
    if os.getenv('GITHUB_ACTIONS')!='true' or os.getenv('GITHUB_EVENT_NAME')!='workflow_dispatch':
        raise StructureError('Invoice correction requires manual Actions dispatch')
    day=reporting_day();written=0;preserved=0
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=not bool(os.getenv('DISPLAY')),executable_path=shutil.which('google-chrome'))
        client=ReportSUReports();bi=report_bi(browser,client)
        try:
            bi.authenticate();totals={}
            # Validate every report before opening any editable sheet.
            for branch in BRANCHES:
                html=fetch_invoices(bi.context,branch,day)
                totals[branch.name]=money(invoice_total(html,branch.title,day,INVOICE_SUPPLIERS))
                print(json.dumps({'branch':branch.name,'invoice_source_validated':True}),flush=True)
            for branch in BRANCHES:
                if reporting_day()!=day:raise StructureError('Invoice correction day changed')
                sheet=NativeSheet(browser,branch.book,branch.revenue_gid)
                try:
                    rows=sheet.refresh();found=[]
                    for row,header in target_candidates(rows,day,branch.newest_first):
                        if sheet.is_reporting_date(a1(row,0),day):found.append((row,header))
                    if len(found)!=1:raise StructureError('Invoice correction date missing or ambiguous')
                    row,header=found[0];r,c=extra_targets(rows,header,row,day)['invoices'];cell=a1(r,c)
                    sheet.allowed={cell};sheet.anchors={a1(row,0):sheet.anchor_value(a1(row,0))}
                    old=sheet.stable_formula(cell);new=totals[branch.name]
                    if old.startswith('='):raise StructureError('Invoice correction cannot replace a formula')
                    if same_cell_value(old,new):preserved+=1
                    elif old:
                        number(old)
                        if not sheet.replace_if_unchanged(cell,old,new):raise StructureError('Invoice cell changed concurrently')
                        written+=1
                    else:
                        if not sheet.put_blank(cell,new):raise StructureError('Invoice cell changed concurrently')
                        written+=1
                    sheet._wait_persisted(cell,new)
                    print(json.dumps({'branch':branch.name,'invoice_correction_verified':True}),flush=True)
                finally:sheet.page.close()
        finally:bi.close();browser.close()
    print(json.dumps({'invoice_repair_verified':True,'date':day.isoformat(),'written':written,'preserved':preserved}),flush=True)


if __name__=='__main__':
    try:main()
    except Exception as exc:
        print(json.dumps({'invoice_repair_failed':True,'error_type':type(exc).__name__}),flush=True)
        raise SystemExit(1) from None
