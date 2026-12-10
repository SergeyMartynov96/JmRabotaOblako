"""Prepare weekly rows and TOP blocks using native copies and guarded scalar writes."""
import datetime as dt
import re
from decimal import Decimal
from daily_metrics.core import StructureError,a1,number,value
from .core import STORES,blocks,weekly_row,store_name
from .native import NativeSheet,literal

BOOK='1oUojcIXk2GbQfAR20nYpEk6YNx8_Z7999UfZnx7ApPg'
SHEETS={'food':(1994733271,'Пятница (готовая, япония)'),
        'dessert':(221971002,'Пятница (десерты)'), 'tops':(1074869270,'ТОП')}


def shift_formula(formula,old_row,new_row,*,plan=False):
    def replace(m):
        col,absolute,row=m.groups()
        if absolute or (plan and int(row)!=old_row+1):return m.group(0)
        return col+str(int(row)+new_row-old_row)
    return re.sub(r'(\$?[A-Z]{1,3})(\$?)(\d+)\b',replace,formula)


def active_rows(rows,h,c,periods):
    previous=weekly_row(rows,h,c,periods.previous.isocalendar().week)
    current=weekly_row(rows,h,c,periods.current.isocalendar().week)
    end=next((r for r in range(h+2,len(rows)) if value(rows,r,c).strip().casefold()=='неделя'),len(rows))
    numeric=[r for r in range(h+2,end) if value(rows,r,c).strip().isdigit()]
    tail=numeric[-1] if numeric else -1
    if previous>=current or current not in (tail,tail-1):
        raise StructureError('Weekly row is historical/ambiguous; extend current year first')
    if tail!=current and value(rows,tail,c).strip()!=str(periods.following.isocalendar().week):
        raise StructureError('Unexpected week after current week')
    return previous,current


def native_formulas(editor,r,c,width,formula_columns=None):
    cells=editor.copy_matrix(r,c,1,width)[0]
    # Clipboard formulas are R1C1. Read only their formula-bar A1 equivalents.
    indexes=formula_columns if formula_columns is not None else [i for i,cell in enumerate(cells) if cell.formula]
    formulas={i:editor.stable_formula(a1(r,c+i)) for i in indexes}
    return cells,{i:f for i,f in formulas.items() if f.startswith('=')}


def extend_summary(editor,kind,periods):
    dessert=kind=='dessert';width=9 if dessert else 13
    extended=0
    for name in STORES:
        rows=editor.refresh();h,c=blocks(rows)[name]
        _,current=active_rows(rows,h,c,periods)
        target=current+1
        following=str(periods.following.isocalendar().week)
        if value(rows,target,c).strip()==following:
            # A user-prepared following week is already present. Preserve it.
            continue
        if any(value(rows,target,x).strip() for x in range(c,c+width)):
            raise StructureError(name+': extension row occupied')
        cells,formulas=native_formulas(editor,current,c,width,(1,5,3,7,8) if dessert else (1,7,3,9,11,12))
        # Keep a whole blank separator before the next vertically stacked store.
        occupied=any(value(rows,target+1,x).strip() for x in range(c,c+width))
        if occupied:
            before=value(rows,target+1,c)
            editor.insert_row(target+1)
            after=editor.refresh()
            if value(after,target+2,c)!=before or any(value(after,target+1,x).strip() for x in range(c,c+width)):
                raise StructureError('Native separator insertion not verified')
        source=a1(current,c)+':'+a1(current,c+width-1)
        editor.copy_to(source,a1(target,c),format_only=True)
        revenue_offset=5 if dessert else 7
        facts={2,4,6} if dessert else {2,4,5,6,8,10}
        record=['']*width
        record[0]=following
        for i in (1,revenue_offset):
            record[i]=shift_formula(formulas[i],current,target,plan=True) if i in formulas else literal(cells[i])
            if not record[i]:raise StructureError('Missing prior weekly plan')
        calculated=(3,7,8) if dessert else (3,9,11,12)
        for i in calculated:
            if i not in formulas:raise StructureError('Calculated weekly template formula missing')
            record[i]=shift_formula(formulas[i],current,target)
        if not dessert:
            record[11]='='+a1(target,c+10)+'*100/'+a1(target,c+8)
        editor.paste_text(a1(target,c),'\t'.join(record))
        editor.await_cells({(target,c):following,**{(target,c+i):'' for i in facts}})
        for i in calculated+(1,):
            if record[i].startswith('=') and editor.stable_formula(a1(target,c+i)).replace(' ','')!=record[i].replace(' ',''):
                raise StructureError('Extended weekly formula not persisted')
        extended+=1
    return extended


def fill_summary(editor,kind,periods,metrics,audit=None):
    rows=editor.refresh();expected={};count=0
    dessert=kind=='dessert'
    for name,(h,c) in blocks(rows).items():
        prior,current=active_rows(rows,h,c,periods)
        data=metrics[name]
        mapping=((4,'writeoff'),(6,'revenue')) if dessert else ((2,'procurement'),(4,'writeoff'),(5,'sg'),(6,'osa'),(8,'revenue'),(10,'invoices'))
        # Verify the week anchor immediately before writing each store.
        if editor.stable_formula(a1(prior,c))!=str(periods.previous.isocalendar().week):
            raise StructureError('Weekly anchor changed')
        for offset,key in mapping:
            cell=a1(prior,c+offset)
            # CSV catches completed cells without moving the editor selection.
            # The native formula read also protects formulas evaluating to empty.
            if value(rows,prior,c+offset).strip() or editor.stable_formula(cell):
                if audit is not None:audit['preserved_summary_cells']+=1
                continue
            n=data[key]
            percent=not dessert and key in ('writeoff','sg','osa')
            if not editor.put_number(prior,c+offset,n*100 if percent else n,percent=percent):
                if audit is not None:audit['preserved_summary_cells']+=1
                continue
            # CSV expected uses display percentage points.
            expected[prior,c+offset]=n*100 if percent else n;count+=1
        if dessert and name!='К44':
            n=data['current_procurement']
            if value(rows,current,c+2).strip() or editor.stable_formula(a1(current,c+2)):
                if audit is not None:audit['preserved_summary_cells']+=1
                continue
            if editor.put_number(current,c+2,n):expected[current,c+2]=n;count+=1
            elif audit is not None:audit['preserved_summary_cells']+=1
    editor.await_cells(expected)
    return count


TOP_LABELS={'топ30':'food','топ10десерты':'dessert','топ15япония':'japan'}
def compact(s):return re.sub(r'\s+','',s).casefold()


def top_blocks(rows):
    result=[]
    for r,row in enumerate(rows):
        for c,raw in enumerate(row):
            if compact(raw)=='топ30':
                try:start=dt.datetime.strptime(value(rows,r,c+1),'%d.%m.%Y').date()
                except ValueError:continue
                if start.weekday()!=0:continue
                if any(value(rows,r,c+1+i)!=(start+dt.timedelta(days=i)).strftime('%d.%m.%Y') for i in range(7)):
                    continue  # Historical partial blocks are not active weekly templates.
                result.append((start,r,c))
    return result


def extend_top(editor,periods):
    rows=editor.refresh();blocks_=top_blocks(rows)
    current=[b for b in blocks_ if b[0]==periods.current]
    if len(current)==1:return False
    if current:raise StructureError('Duplicate current TOP block')
    previous=[b for b in blocks_ if b[0]==periods.previous]
    if len(previous)!=1 or max(b[0] for b in blocks_)!=periods.previous:
        raise StructureError('Previous TOP block missing or not last')
    _,top,c=previous[0];target=c+10
    # Copy all category blocks, including the existing fourth structural block.
    end=next((r for r in range(top+45,len(rows)) if compact(value(rows,r,c))=='срзнач'),None)
    if end is None:raise StructureError('Last TOP structural summary missing')
    if any(value(rows,r,x).strip() for r in range(top,end+1) for x in range(target,target+10)):
        raise StructureError('TOP destination occupied')
    editor.append_week_columns(c)
    editor.copy_to(a1(top,c)+':'+a1(end,c+9),a1(top,target))
    headers=[r for r in range(top,end) if compact(value(rows,r,c)).startswith('топ')]
    expected={}
    for r in headers:
        stop=next((rr for rr in range(r+1,end+1) if compact(value(rows,rr,c))=='срзнач'),None)
        if stop is None:raise StructureError('TOP category summary missing')
        editor.clear(a1(r+1,target+1)+':'+a1(stop-1,target+7))
        dates=[(periods.current+dt.timedelta(days=i)).strftime('%d.%m.%Y') for i in range(7)]
        editor.paste_text(a1(r,target+1),'\t'.join(dates))
        for i,date in enumerate(dates):expected[r,target+1+i]=date
        for rr in range(r+1,stop):
            for cc in range(target+1,target+8):expected[rr,cc]=''
    editor.await_cells(expected)
    return True


def fill_tops(editor,periods,observations):
    rows=editor.refresh();expected={};missing=0
    dates=set(periods.days(periods.previous)+periods.days(periods.current))
    for r,row in enumerate(rows):
        for c,raw in enumerate(row):
            category=TOP_LABELS.get(compact(raw))
            if category is None:continue
            for dc in range(c+1,c+8):
                try:day=dt.datetime.strptime(value(rows,r,dc),'%d.%m.%Y').date()
                except ValueError:continue
                if day not in dates:continue
                for sr in range(r+1,min(r+14,len(rows))):
                    name=store_name(value(rows,sr,c))
                    if not name or value(rows,sr,dc).strip():continue
                    n=observations.get((name,day,category))
                    if n is None:
                        missing+=1;continue
                    if editor.put_number(sr,dc,n,percent=True):expected[sr,dc]=n
    editor.await_cells(expected)
    return len(expected),missing


def apply(browser,periods,food,dessert,tops,*,kinds=('food','dessert','tops')):
    result={'summary_cells':0,'top_cells':0,'extended_rows':0,'extended_top_blocks':0,'missing_top_observations':0,'preserved_summary_cells':0}
    if not kinds or len(set(kinds))!=len(kinds) or any(k not in ('food','dessert','tops') for k in kinds):
        raise StructureError('Invalid weekly write stages')
    for kind in kinds:
        editor=NativeSheet(browser,BOOK,SHEETS[kind][0])
        try:
            if kind=='tops':
                result['extended_top_blocks']+=int(extend_top(editor,periods))
                result['top_cells'],result['missing_top_observations']=fill_tops(editor,periods,tops)
            else:
                result['extended_rows']+=extend_summary(editor,kind,periods)
                result['summary_cells']+=fill_summary(editor,kind,periods,food if kind=='food' else dessert,result)
        finally:editor.page.close()
        print(kind+': persisted result verified',flush=True)
    return result
