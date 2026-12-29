"""Weekly Friday meeting: automatic sources, native Sheets and private result."""
import argparse
import datetime as dt
import json
import os
import shutil
import time
from pathlib import Path
from zoneinfo import ZoneInfo
from daily_metrics.core import StructureError,value
from daily_metrics.io import csv_sheet
from .core import Periods,blocks,week_label
from .writer import BOOK,SHEETS,active_rows,top_blocks,apply
from .sources import collect,collect_dessert


def preview_structure(periods,reader=csv_sheet,*,kinds=None):
    counts={}
    for kind,(gid,title) in SHEETS.items():
        if kinds is not None and kind not in kinds:continue
        rows=reader(BOOK,gid);counts[kind]=len(rows)
        if kind!='tops':
            for name,(h,c) in blocks(rows).items():active_rows(rows,h,c,periods)
        else:
            weeks=[w[0] for w in top_blocks(rows)]
            if weeks.count(periods.previous)!=1 or weeks.count(periods.current)>1:
                raise StructureError('TOP active week missing or ambiguous')
    return counts


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--operation',choices=['preview','apply'],default='preview')
    parser.add_argument('--section',choices=['all','dessert'],default='all')
    args=parser.parse_args()
    now=dt.datetime.now(ZoneInfo('Asia/Yekaterinburg'))
    periods=Periods.for_day(now.date());started=time.monotonic();phase='структура трёх вкладок'
    result={'operation':args.operation,'section':args.section,'previous_week':periods.previous.isoformat(),
            'current_week':periods.current.isoformat(),'following_week':periods.following.isoformat(),
            'verified':False,'writes':0}
    try:
        if os.getenv('GITHUB_EVENT_NAME')=='schedule' and (now.weekday()!=3 or now.hour<17):
            raise StructureError('Scheduled business window is Thursday after 17:00 Yekaterinburg')
        preview_structure(periods,kinds=('dessert',) if args.section=='dessert' else None)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=not bool(os.getenv('DISPLAY')),executable_path=shutil.which('google-chrome'))
            try:
                phase='источники пяти магазинов и BI десертов'
                def progress(stage):
                    nonlocal phase
                    phase=stage
                written_counts={}
                def save_stage(kinds,food,dessert,tops):
                    nonlocal phase
                    phase='запись и проверка '+', '.join(kinds)
                    result['writes']=None
                    counts=apply(browser,periods,food,dessert,tops,kinds=kinds)
                    for key,count in counts.items():written_counts[key]=written_counts.get(key,0)+count
                    result.update(written_counts)
                    result['writes']=written_counts['summary_cells']+written_counts['top_cells']
                    result.setdefault('verified_tabs',[]).extend(kinds)
                    Path('friday-result.json').write_text(json.dumps(result,ensure_ascii=False))
                def daily_ready(food,tops):
                    if args.operation=='apply':save_stage(('food','tops'),food,{},tops)
                if args.section=='dessert':
                    food,tops={},{}
                    dessert=collect_dessert(browser,periods,progress=progress)
                else:
                    food,dessert,tops=collect(browser,periods,progress=progress,daily_ready=daily_ready)
                result['stores_validated']=len(dessert) if args.section=='dessert' else len(food)
                result['top_observations']=len(tops)
                if args.operation=='apply':
                    save_stage(('dessert',),food,dessert,tops)
                result['verified']=True
            finally:browser.close()
        if args.operation=='apply':
            phase='итог в Telegram'
            from daily_cycle.run import notify
            notify(('✅ Пятничное собрание: десерты заполнены и проверены.\n' if args.section=='dessert' else '✅ Пятничное собрание: таблица заполнена и проверена.\n')+
                   ('М42, АВ12, Г34, К44, Х76 — десерты.\n' if args.section=='dessert' else 'М42, АВ12, Г34, К44, Х76 — все три вкладки.\n')+
                   f'Прошлая неделя: {periods.previous:%d.%m}–{(periods.current-dt.timedelta(days=1)):%d.%m}.\n'
                   f'Следующая неделя №{week_label(periods.following)}: планы и формулы продлены.\n'
                   f'Проверено записей: {result["writes"]}. '
                   f'Готовых ячеек сохранено: {result["preserved_summary_cells"]}.\n'+
                   (f'Без данных ТОП оставлено пустыми: {result["missing_top_observations"]}.\n'
                    'Закуп десертов К44 пропущен по договорённости.\n' if args.section=='all' else '')+
                   f'https://docs.google.com/spreadsheets/d/{BOOK}/edit', 'friday',now.date())
    except Exception as exc:
        result['error_type']=type(exc).__name__
        import traceback
        result['error_frames']=[f'{Path(f.filename).name}:{f.lineno}:{f.name}' for f in traceback.extract_tb(exc.__traceback__)[-5:]]
        result['phase']=phase
        # Never publish exception text, financial values, cookies or source rows.
        if args.operation=='apply':
            try:
                from daily_cycle.run import notify
                receipt=Path('cycle-receipt.json')
                if not receipt.exists():
                    notify('⚠️ Пятничное собрание: заполнение не завершено.\n'
                           'Пять магазинов, этап: '+phase+'.\n'
                           'Возможны частичные записи; успешное завершение не подтверждено.\n'
                           'Требуется проверить этот запуск: '+os.getenv('GITHUB_SERVER_URL','https://github.com')+'/'+
                           os.getenv('GITHUB_REPOSITORY','SergeyMartynov96/JmRabotaOblako')+'/actions/runs/'+os.getenv('GITHUB_RUN_ID',''),
                           'friday',now.date())
            except Exception as alert:
                result['notification_error_type']=type(alert).__name__
        result['seconds']=round(time.monotonic()-started)
        Path('friday-result.json').write_text(json.dumps(result,ensure_ascii=False))
        print(json.dumps(result,ensure_ascii=False),flush=True)
        return 1
    result['seconds']=round(time.monotonic()-started)
    Path('friday-result.json').write_text(json.dumps(result,ensure_ascii=False))
    print(json.dumps(result,ensure_ascii=False),flush=True)
    return 0


if __name__=='__main__':raise SystemExit(main())
