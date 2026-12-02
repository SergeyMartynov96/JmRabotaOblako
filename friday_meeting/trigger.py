"""Reuse the existing external 16:00 signal; Thursday work starts from 17:00."""
import datetime as dt
import json
import os
import time
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

TZ=ZoneInfo('Asia/Yekaterinburg')


def eligible(event,repo,now):
    run=event.get('workflow_run',{})
    try:created=dt.datetime.fromisoformat(run['created_at'].replace('Z','+00:00')).astimezone(TZ)
    except (KeyError,ValueError,TypeError):return False
    return (now.astimezone(TZ).weekday()==3 and created.date()==now.astimezone(TZ).date()
            and run.get('repository',{}).get('full_name')==repo
            and run.get('head_branch')=='main'
            and run.get('path')=='.github/workflows/daily-cycle.yml'
            and run.get('name')=='LifeMart three daily cycles'
            and run.get('display_title')=='LifeMart cycle suppliers'
            and run.get('event')=='workflow_dispatch'
            and run.get('status')=='completed'
            and run.get('conclusion') in ('success','failure','timed_out'))


def ready_at(now):
    return now.astimezone(TZ).replace(hour=17,minute=0,second=0,microsecond=0)


def completed_today(day,repo,token):
    request=urllib.request.Request('https://api.github.com/repos/'+repo+'/actions/artifacts?per_page=100',
        headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'})
    with urllib.request.urlopen(request,timeout=30) as response:data=json.load(response)
    return any(a['name']=='friday-meeting-complete-'+str(day) and not a.get('expired') for a in data['artifacts'])


def main():
    name=os.getenv('GITHUB_EVENT_NAME','')
    now=dt.datetime.now(TZ);run=True;operation=os.getenv('REQUESTED_OPERATION','preview')
    if name=='workflow_run':
        event=json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
        run=eligible(event,os.environ['GITHUB_REPOSITORY'],now);operation='apply'
        if run:
            if completed_today(now.date(),os.environ['GITHUB_REPOSITORY'],os.environ['GH_TOKEN']):run=False
            elif now<ready_at(now):
                print('Thursday weekly report is armed; waiting until 17:00 Yekaterinburg.',flush=True)
                deadline=ready_at(now)
                while dt.datetime.now(TZ)<deadline:time.sleep(min(30,(deadline-dt.datetime.now(TZ)).total_seconds()))
                if dt.datetime.now(TZ).date()!=now.date():raise RuntimeError('Weekly business date changed')
    elif name not in ('workflow_dispatch','pull_request'):
        run=False
    elif name=='pull_request':operation='preview'
    with open(os.environ['GITHUB_OUTPUT'],'a') as output:
        output.write('run='+str(run).lower()+'\noperation='+operation+'\nday='+str(now.date())+'\n')
    print(json.dumps({'weekly_gate':run,'operation':operation}),flush=True)


if __name__=='__main__':main()
