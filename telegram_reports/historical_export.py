"""Read and deliver the three historical native BI charts to the owner only."""
import copy,json,os,shutil,tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright
from daily_metrics.core import StructureError
from daily_metrics.extended_core import bi_rows
from .connect import BINDING
from .core import constrained_query,saved_chart,validate_data,validate_scope
from .render import capture_chart,query_from_renderer
from .session import ReportSUReports,report_bi
from .transport import BotClient,decrypt_recipient,BotError
from .historical_core import START,END,resolve_titles
from .historical_delivery import compose_three,send_photo
from .security import bounded_bi_operation
from daily_metrics.extended_io import BIReports
from .render import prepare_native_page

DASHBOARD=241
CHART_IDS=[]
EXPECTED=('Списания %','Упущенная выручка %','Продажа блюд')

@bounded_bi_operation
def templates(bi):
    result=[]
    for title,ident in zip(EXPECTED,(4405,4404,4406)):
        CHART_IDS.append(ident)
        detail=bi.api(f'/api/v1/chart/{ident}')['result'];detail['id']=ident
        if detail.get('slice_name','').strip()!=title:raise StructureError('Historical chart title changed')
        if os.getenv('HISTORICAL_MODE','inspect')=='inspect':
            print(json.dumps({'historical_detail':ident,'title':title,'params':detail.get('params'),'context':detail.get('query_context')},ensure_ascii=False),flush=True)
            continue
        form=detail.get('form_data') or detail.get('params') or {}
        if isinstance(form,str):form=json.loads(form)
        form.update({'slice_id':ident,'time_grain_sqla':'P1D'})
        if form.get('viz_type')!='echarts_timeseries_bar':raise StructureError('Historical panel is not a bar chart')
        result.append((form,None))
        print(json.dumps({'historical_template':ident,'title':title},ensure_ascii=False),flush=True)
    return result

def resolve_one(bi,code,needle):
    from daily_metrics.config import BRANCHES
    from xk_metrics.config import STORES as XK
    from types import SimpleNamespace
    from .historical_core import address
    known={b.name:b.title for b in BRANCHES}
    known['К44']=XK['К44'].branch.title
    if code in known:return SimpleNamespace(name=code,title=known[code])
    q={'datasource':{'id':4073,'type':'table'},'force':True,'result_format':'json','result_type':'full',
       'queries':[{'time_range':f'{START} : {END}','granularity':'date','columns':['title'],
       'metrics':[{'expressionType':'SQL','sqlExpression':'COUNT(*)','label':'rows','optionName':'metric_hist_rows'}],
       'filters':[],'extras':{},'orderby':[],'row_limit':10000,'post_processing':[]}],
       'form_data':{'datasource':'4073__table'}}
    rows=validate_data(bi.api('/api/v1/chart/data',q))
    found=sorted({r['title'] for r in rows if isinstance(r.get('title'),str) and needle in address(r['title'])})
    if len(found)!=1:raise StructureError('Historical address missing or ambiguous: '+code)
    return SimpleNamespace(name=code,title=found[0])

def read_legacy(bi,form,branch):
    import urllib.parse
    from daily_metrics.extended_io import BI
    from .http import report_get
    form=copy.deepcopy(form)
    form.update({'time_range':f'{START} : {END}','time_grain_sqla':'P1D','extra_form_data':{}})
    form['adhoc_filters']=[f for f in form.get('adhoc_filters',[]) if f.get('subject')!='title']+[{'expressionType':'SIMPLE','subject':'title','operator':'IN','comparator':[branch.title],'clause':'WHERE','isExtra':True,'isNew':False}]
    response=report_get(bi.context,BI+'/superset/explore_json/?'+urllib.parse.urlencode({'form_data':json.dumps(form,ensure_ascii=False),'force':'true'}))
    if response.status!=200:raise StructureError('Historical BI HTTP '+str(response.status))
    payload=response.json();validate_scope(payload,START,END)
    if not payload.get('data'):raise StructureError('Historical BI has no rows')
    return form,{'legacy_payload':payload}

def main():
    if os.getenv('GITHUB_ACTIONS')!='true' or os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':raise StructureError('Use one explicit manual export run')
    bot=BotClient(os.environ.get('TELEGRAM_BOT_TOKEN',''));me=bot.identity()
    owner=decrypt_recipient(bot._token,me['id'],json.loads(BINDING.read_text()))
    receipt={'period':['2025-12-30','2026-01-13'],'accepted':[],'errors':[]}
    receipt_path=Path('historical-receipt.json')
    receipt_path.write_text(json.dumps(receipt))
    with sync_playwright() as pw,tempfile.TemporaryDirectory(prefix='historical-') as root:
        browser=pw.chromium.launch(headless=True,executable_path=shutil.which('google-chrome'))
        bi=BIReports(browser,ReportSUReports())
        bi.prepare_authenticated_page=lambda page,deadline:prepare_native_page(bi,page,deadline)
        try:
            sources=templates(bi)
            if os.getenv('HISTORICAL_MODE','inspect')=='inspect':return
            from .historical_core import STORES
            branches=STORES
            for code,needle in branches:
                from types import SimpleNamespace
                branch=SimpleNamespace(name=code)
                caption=branch.name+' • 30.12.2025–13.01.2026 • по дням'
                try:
                    branch=resolve_one(bi,code,needle)
                    folder=Path(root)/branch.name.replace('/','_');folder.mkdir()
                    paths=[]
                    for i,(form,saved) in enumerate(sources):
                        print(json.dumps({'branch':branch.name,'stage':'query','chart':CHART_IDS[i]},ensure_ascii=False),flush=True)
                        display,payload=read_legacy(bi,form,branch)
                        path=folder/f'{i}.png'
                        capture_chart(bi,display,payload,path,1060,440)
                        paths.append(path)
                    photo=folder/'report.png';compose_three(browser,paths,photo,caption)
                    receipt['pending']=branch.name;receipt_path.write_text(json.dumps(receipt))
                    send_photo(bot,owner,photo,caption)
                    receipt['accepted'].append(branch.name);receipt.pop('pending',None)
                    receipt_path.write_text(json.dumps(receipt))
                    print(json.dumps({'branch':branch.name,'photo_accepted':True},ensure_ascii=False),flush=True)
                except BotError:raise
                except Exception as exc:
                    receipt['errors'].append({'branch':branch.name,'type':type(exc).__name__})
                    receipt_path.write_text(json.dumps(receipt))
                    print(json.dumps({'branch':branch.name,'export_failed':type(exc).__name__},ensure_ascii=False),flush=True)
        finally:bi.close();browser.close()
    bot.api('sendMessage',{'chat_id':owner,'text':'Исторический BI: отправлено '+str(len(receipt['accepted']))+'/10. '+('Все скриншоты отправлены.' if not receipt['errors'] else 'Не завершены: '+', '.join(e['branch'] for e in receipt['errors']))})
    if receipt['errors']:raise StructureError('Historical export incomplete; see technical receipt')
if __name__=='__main__':main()
