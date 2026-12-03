"""Independent delivery receipts for the explicitly approved second account."""
import hashlib,json,os,re,subprocess,tempfile,urllib.request
from pathlib import Path
from .transport import BotError,decrypt_recipient,send_album
BINDING=Path(__file__).with_name('secondary.enc.json')


def enabled(day):
    return BINDING.exists() and str(day)>=json.loads(BINDING.read_text()).get('first_report_day','0001-01-01')


def api(path):
    req=urllib.request.Request('https://api.github.com/repos/'+os.environ['GITHUB_REPOSITORY']+path,headers={'Authorization':'Bearer '+os.environ['GH_TOKEN'],'Accept':'application/vnd.github+json'})
    with urllib.request.urlopen(req,timeout=30) as response:return json.load(response)


def receipt_name(day,department):
    ident=hashlib.sha256(BINDING.read_bytes()).hexdigest()[:12]
    repeat=os.getenv('REPORT_REPEAT_KEY','')
    if repeat and not re.fullmatch(r'\d+',repeat):raise BotError('Invalid explicit report repeat key')
    return f'secondary-{ident}-attempt-{day}-{department}'+('-repeat-'+repeat if repeat else '')


def accepted(day,department,images):
    name=receipt_name(day,department)
    items=[a for a in api('/actions/artifacts?per_page=100&name='+name)['artifacts'] if a['name']==name and not a.get('expired') and a.get('workflow_run',{}).get('head_branch')=='main']
    if not items:return False
    latest=max(items,key=lambda a:a['id'])
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(['gh','run','download',str(latest['workflow_run']['id']),'--repo',os.environ['GITHUB_REPOSITORY'],'--name',name,'--dir',folder],check=True,capture_output=True,timeout=60)
        data=json.loads((Path(folder)/(str(department)+'.json')).read_text())
    if data.get('status')!='accepted' or data.get('images')!=images or data.get('day')!=str(day):raise BotError('Secondary report attempt requires review; automatic resend disabled')
    return True


def deliver(branch,paths,text,bot,owner,day):
    if not enabled(day):return
    if accepted(day,branch.department,len(paths)):return
    envelope=json.loads(BINDING.read_text());recipient=decrypt_recipient(bot._token,envelope['bot_id'],envelope)
    if recipient==owner:raise BotError('Secondary recipient must differ from owner')
    folder=Path('secondary-receipts');folder.mkdir(exist_ok=True)
    path=folder/(str(branch.department)+'.json')
    data={'day':str(day),'branch':branch.name,'status':'attempted'};path.write_text(json.dumps(data))
    try:
        count=send_album(bot,recipient,paths,text)
    except BotError as exc:
        data['status']=exc.delivery_state;path.write_text(json.dumps(data));raise
    data.update(status='accepted',images=count);path.write_text(json.dumps(data))
    print(json.dumps({'secondary_album_accepted':True,'branch':branch.name,'images':count}),flush=True)


def confirm_all(day,groups):
    if not enabled(day):return
    for branch,count in groups:
        if not accepted(day,branch.department,count):raise BotError('Secondary report delivery is not confirmed: '+branch.name)
