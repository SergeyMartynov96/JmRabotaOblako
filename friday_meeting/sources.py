"""Read existing daily workbooks and the approved BI chart; never edit SU."""
import datetime as dt
from decimal import Decimal
from daily_metrics.config import BRANCHES
from daily_metrics.core import StructureError, number, value, target_candidates, a1
from daily_metrics.extended_core import extra_targets, bi_rows
from daily_metrics.io import csv_sheet, native_cell
from xk_metrics.config import STORES as XK
from xk_metrics.layout import candidates, targets
from .core import STORES

BRANCHES_BY_NAME = {b.name:b for b in BRANCHES} | {k:v.branch for k,v in XK.items()}
PROC = {'АВ12':(1,2,20,22,29), 'М42':(0,2,21,23,29),
        'Г34':(0,2,18,21,26), 'Х76':(2,2,18,19,24), 'К44':(2,2,20,None,None)}


def procurement_layout(rows,name):
    layout=PROC[name]
    if name not in ('М42','АВ12'):return layout
    header,start,_,_,_=layout
    def unique(label):
        found=[c for c,raw in enumerate(rows[header]) if raw.strip().casefold()==label]
        if len(found)!=1:raise StructureError(name+': procurement category total missing or ambiguous')
        return found[0]
    food_end=unique('итого готовая еда')
    dessert_end=unique('десерты · день')
    dessert_start=food_end+2
    if (food_end<=start or dessert_end<=dessert_start or
        value(rows,header,food_end+1).strip().casefold() not in ('','план закупа, ₽') or
        any(not value(rows,header,c).strip() for c in range(start,food_end)) or
        any(not value(rows,header,c).strip() for c in range(dessert_start,dessert_end))):
        raise StructureError(name+': procurement supplier boundaries changed')
    return header,start,food_end,dessert_start,dessert_end


def optional_top(raw):
    raw=raw.strip()
    if raw.casefold() in ('','—','–','-','нет данных'):return None
    n=number(raw.rstrip('%'))
    if not 0<=n<=100:raise StructureError('Invalid source top percentage')
    return n


def fraction(raw):
    n = number(raw.rstrip('%'))
    return n / 100 if '%' in raw else n


def date_native(book,gid,cell,day):
    kind,raw=native_cell(book,gid,cell)
    expected=f'Date({day.year},{day.month-1},{day.day})'
    return kind in ('date','datetime') and str(raw)==expected


def daily_layout(rows,branch,day):
    for attempt in range(2):
        choices=candidates(rows,XK[branch.name],day) if branch.name in XK else target_candidates(rows,day,branch.newest_first)
        good=[(r,h) for r,h in choices if date_native(branch.book,branch.revenue_gid,a1(r,XK[branch.name].offset+1 if branch.name in XK else 0),day)]
        if len(good)==1:break
        if attempt:raise StructureError(branch.name+': full-year source date missing or ambiguous')
        # CSV and native dates can briefly refer to different revisions during row insertion.
        rows[:]=csv_sheet(branch.book,branch.revenue_gid)
        print(branch.name+': refreshing source snapshot after date revision mismatch',flush=True)
    r,h=good[0]
    if branch.name in XK:
        fields,reasons,_=targets(rows,XK[branch.name],r,h,day)
        reasons=[reasons['срокгодностизакуп']]
    else:
        extra=extra_targets(rows,h,r,day)
        fields={'revenue':(r,2),'writeoff':(r,3),'food':(r,6),'dessert':(r,7),'japan':(r,8),
                'osa20':extra['osa'],'invoices':extra['invoices']}
        reasons=extra['reasons']['sg_purchase']
    return fields,reasons


def procurement_rows(rows,days):
    found={}
    for r,row in enumerate(rows):
        raw=value(rows,r,1).strip()
        for day in days:
            if raw in (day.strftime('%d.%m.%Y'),day.strftime('%d.%m.%y')):
                if day in found:raise StructureError('Duplicate procurement date')
                found[day]=r
    if set(found)!=set(days):raise StructureError('Full procurement dates unavailable')
    return found


def optional_amount(raw):
    if not raw.strip() or raw.strip() in ('—','–','-'):return None
    n=number(raw)
    if n<0:raise StructureError('Negative procurement amount')
    return n


def actual_total(cells):
    """The caller supplies verified native formula-bar values, not effective plans."""
    total=Decimal(0)
    for raw in cells:
        if raw.startswith('='):continue
        amount=optional_amount(raw)
        if amount is not None:total+=amount
    return total


def food_totals(records):
    if len(records)!=7:raise StructureError('Seven complete daily records required')
    sums={k:sum((record[k] for record in records),Decimal(0)) for k in ('revenue','writeoff','procurement','invoices')}
    if sums['revenue']<=0:raise StructureError('Positive completed revenue required')
    return dict(revenue=sums['revenue'],procurement=sums['procurement'],invoices=sums['invoices'],
                writeoff=sums['writeoff']/sums['revenue'],
                osa=sum((r['osa'] for r in records),Decimal(0))/7,
                sg=sum((r['sg'] for r in records),Decimal(0))/7)


def dessert_metrics(payload):
    rows=[r for r in bi_rows(payload) if str(r.get('second_product_category','')).strip()=='Торты, десерты']
    if len(rows)!=1:raise StructureError('BI exact dessert category missing or ambiguous')
    row=rows[0]
    revenue=number(str(row['Продажи руб']))
    rate=number(str(row['Списания, %']))
    if revenue<=0 or rate<0:raise StructureError('Invalid dessert BI totals')
    return {'revenue':revenue,'writeoff':rate*100}


def collect(browser,periods,*,reader=csv_sheet,progress=lambda phase:None,daily_ready=lambda food,tops:None):
    """Cache each source once; perform all store operations sequentially."""
    from .native import NativeSheet,literal
    from telegram_reports.session import report_bi,ReportSUReports
    from telegram_reports.catalog import ReportCharts
    cached={}
    def read(b,g):
        if (b,g) not in cached:cached[b,g]=reader(b,g)
        return cached[b,g]
    food,dessert,tops={},{},{}
    previous=periods.days(periods.previous)
    all_days=previous+periods.days(periods.current)
    for name in STORES:
        progress('источники '+name)
        branch=BRANCHES_BY_NAME[name]
        rows=read(branch.book,branch.revenue_gid)
        proc=read(branch.book,branch.procurement_gid)
        positions=procurement_rows(proc,all_days)
        header,food_start,food_end,dessert_start,dessert_end=procurement_layout(proc,name)
        # Do not silently trust old coordinates when supplier/category boundaries change.
        expected_total=food_end
        if not any(w in value(proc,header,expected_total).casefold() for w in ('сумма','итог')):
            raise StructureError(name+': procurement total header changed')
        records=[]
        for day in all_days:
            fields,reasons=daily_layout(rows,branch,day)
            for category in ('food','dessert','japan'):
                n=optional_top(value(rows,*fields[category]))
                if n is not None:tops[name,day,category]=n
            if day not in previous:continue
            rec={k:number(value(rows,*fields[k])) for k in ('revenue','writeoff','invoices')}
            osa=value(rows,*fields['osa20'])
            rec['osa']=fraction(osa) if '%' in osa else number(osa)/100
            sg_raw=[value(rows,*p).strip() for p in reasons if value(rows,*p).strip()]
            sg=[fraction(raw) if '%' in raw else number(raw)/100 for raw in sg_raw]
            if not sg or len(set(sg))!=1:raise StructureError(name+': repeated SG totals disagree')
            rec['sg']=sg[0]
            rec['procurement']=number(value(proc,positions[day],food_end))
            records.append(rec)
        food[name]=food_totals(records)
        if dessert_start is not None:
            if not any(w in value(proc,header,dessert_end).casefold() for w in ('сумма','итог','день')):
                raise StructureError(name+': dessert supplier boundary changed')
            source=NativeSheet(browser,branch.book,branch.procurement_gid)
            try:
                # A single bounded clipboard snapshot keeps formulas distinct from facts.
                first=min(positions[d] for d in periods.days(periods.current))
                last=max(positions[d] for d in periods.days(periods.current))
                if last-first!=6:raise StructureError('Current procurement week is not contiguous')
                copied=source.copy_matrix(first,dessert_start,7,dessert_end-dessert_start)
                for day in periods.days(periods.current):
                    if not date_native(branch.book,branch.procurement_gid,a1(positions[day],1),day):
                        raise StructureError('Procurement full-year date changed')
                for i,row in enumerate(copied):
                    for j,cell in enumerate(row):
                        raw=value(proc,first+i,dessert_start+j).strip()
                        if raw and raw not in ('—','–','-'):
                            if abs(number(cell.text)-number(raw))>Decimal('0.01'):
                                raise StructureError('Procurement clipboard values disagree')
                actuals=[]
                for i,row in enumerate(copied):
                    for j,cell in enumerate(row):
                        if optional_amount(cell.text) is not None:
                            actuals.append(source.stable_formula(a1(first+i,dessert_start+j)))
                dessert[name]={'current_procurement':actual_total(actuals)}
            finally:source.page.close()
        else:dessert[name]={}  # K44 procurement deliberately skipped.
        print(name+': daily sources validated',flush=True)
    daily_ready(food,tops)
    client=ReportSUReports()
    bi=report_bi(browser,client)
    charts=ReportCharts(bi)
    for name in STORES:
        progress('BI десертов '+name+' за полную неделю')
        _,payload=charts.read('ui2',BRANCHES_BY_NAME[name],periods.previous,periods.current)
        dessert[name].update(dessert_metrics(payload))
        print(name+': full seven-day dessert BI validated',flush=True)
    return food,dessert,tops


def collect_dessert(browser, periods, *, progress=lambda phase:None):
    """Recover completed-week BI facts without rereading daily workbooks."""
    from telegram_reports.session import ReportSUReports
    from telegram_reports.catalog import ReportCharts
    from telegram_reports.render import prepare_native_page
    from daily_metrics.extended_io import BIReports
    from xk_metrics.sources import transient_browser_error
    result={}
    for attempt in range(2):
        bi=BIReports(browser,ReportSUReports(),browser_login=True)
        bi.prepare_authenticated_page=lambda page,deadline:prepare_native_page(bi,page,deadline)
        try:
            charts=ReportCharts(bi)
            for name in STORES:
                if name in result:continue
                progress('BI десертов '+name+' за полную неделю')
                _,payload=charts.read('ui2',BRANCHES_BY_NAME[name],periods.previous,periods.current)
                result[name]=dessert_metrics(payload)
                print(name+': full seven-day dessert BI validated',flush=True)
            return result
        except Exception as exc:
            if attempt or not transient_browser_error(exc):raise
            print('Dessert recovery: one fresh session after transport failure',flush=True)
        finally:bi.close()
