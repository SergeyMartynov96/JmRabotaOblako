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

DASHBOARD=241
CHART_IDS=[]
EXPECTED=('Списания %','Упущенная выручка %','Продажа блюд')

def templates(bi):
    layout=bi.api('/api/v1/dashboard/241')['result'].get('position_json')
    if isinstance(layout,str):layout=json.loads(layout)
    groups=[n for n in layout.values() if isinstance(n,dict) and n.get('type')=='TABS' and n.get('parents')==['ROOT_ID','GRID_ID']]
    if len(groups)!=1:raise StructureError('Old dashboard top-level tabs ambiguous')
    first=groups[0]['children'][0]
    result=[]
    for title in EXPECTED:
        found=[n for n in layout.values() if isinstance(n,dict) and n.get('type')=='CHART' and first in n.get('parents',[]) and n.get('meta',{}).get('sliceName','').strip()==title]
        if len(found)!=1:raise StructureError('First-tab historical chart ambiguous: '+title)
        ident=found[0]['meta']['chartId'];CHART_IDS.append(ident)
        detail=bi.api(f'/api/v1/chart/{ident}')['result'];detail['id']=ident
        if detail.get('slice_name','').strip()!=title:raise StructureError('Historical chart title changed')
        if not detail.get('query_context'):
            form=detail.get('form_data') or detail.get('params') or {}
            if isinstance(form,str):form=json.loads(form)
            detail['query_context']=query_from_renderer(bi,form)
        result.append(saved_chart(detail))
        form,query=result[-1]
        print(json.dumps({'historical_template':ident,'title':title,'viz':form.get('viz_type'),'columns':query['queries'][0].get('columns'),'filters':query['queries'][0].get('filters'),'extras':query['queries'][0].get('extras')},ensure_ascii=False),flush=True)
    return result

def stores(bi,template):
    form,saved=template;query=copy.deepcopy(saved)
    if len(query['queries'])!=1:raise StructureError('Expected one title query')
    q=query['queries'][0]
    q.update({'time_range':f'{START} : {END}','columns':['title'],
        'metrics':[{'expressionType':'SQL','sqlExpression':'COUNT(*)','label':'rows','optionName':'metric_historical_rows'}],
        'filters':[],'post_processing':[],'orderby':[],'row_limit':10000,'is_timeseries':False})
    q['extras']={**q.get('extras',{}),'time_grain_sqla':None}
    query.update({'force':True,'result_format':'json','result_type':'full','form_data':form})
    rows=validate_data(bi.api('/api/v1/chart/data',query))
    return resolve_titles(sorted({r['title'] for r in rows if isinstance(r.get('title'),str)}))

def main():
    if os.getenv('GITHUB_ACTIONS')!='true' or os.getenv('GITHUB_RUN_ATTEMPT','1')!='1':raise StructureError('Use one explicit manual export run')
    bot=BotClient(os.environ.get('TELEGRAM_BOT_TOKEN',''));me=bot.identity()
    owner=decrypt_recipient(bot._token,me['id'],json.loads(BINDING.read_text()))
    receipt={'period':['2025-12-30','2026-01-13'],'accepted':[],'errors':[]}
    receipt_path=Path('historical-receipt.json')
    with sync_playwright() as pw,tempfile.TemporaryDirectory(prefix='historical-') as root:
        browser=pw.chromium.launch(headless=True,executable_path=shutil.which('google-chrome'))
        bi=report_bi(browser,ReportSUReports())
        try:
            sources=templates(bi)
            if os.getenv('HISTORICAL_MODE','inspect')=='inspect':return
            branches=stores(bi,sources[0])
            for branch in branches:
                caption=branch.name+' • 30.12.2025–13.01.2026 • по дням'
                try:
                    folder=Path(root)/branch.name.replace('/','_');folder.mkdir()
                    paths=[]
                    for i,(form,saved) in enumerate(sources):
                        print(json.dumps({'branch':branch.name,'stage':'query','chart':CHART_IDS[i]},ensure_ascii=False),flush=True)
                        query=constrained_query(form,saved,branch,START,END,DASHBOARD)
                        payload=bi.api('/api/v1/chart/data',query)
                        validate_data(payload);validate_scope(payload['result'][0],START,END)
                        path=folder/f'{i}.png'
                        capture_chart(bi,query['form_data'],payload,path,1060,440)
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
