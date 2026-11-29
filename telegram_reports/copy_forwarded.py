"""Copy owner-selected report albums entirely inside Telegram; no BI/Sheets reads."""
import datetime as dt,hashlib,json,os
from pathlib import Path
from zoneinfo import ZoneInfo
from .transport import BotClient,BotError,decrypt_recipient
from .connect import BINDING as OWNER
from .secondary import BINDING as SECONDARY,api
EXPECTED={'ав12':8,'м42':8,'г34':8,'х76':4,'к44':4}


def albums(updates,owner,day):
    groups={}
    for item in updates:
        m=item.get('message',{});chat=m.get('chat',{});sender=m.get('from',{})
        if chat.get('type')!='private' or chat.get('id')!=owner or sender.get('id')!=owner or sender.get('is_bot'):continue
        if not m.get('photo') or not m.get('media_group_id') or type(m.get('message_id')) is not int:continue
        when=dt.datetime.fromtimestamp(m.get('date',0),ZoneInfo('Asia/Yekaterinburg')).date()
        if when!=day:continue
        groups.setdefault(m['media_group_id'],[]).append(m)
    selected={}
    for messages in groups.values():
        labels={m.get('caption','').split('\n')[0].strip().casefold() for m in messages if m.get('caption')}
        if len(labels)!=1:continue
        label=next(iter(labels))
        if label not in EXPECTED:continue
        ids=sorted({m['message_id'] for m in messages})
        if len(ids)!=EXPECTED[label]:raise BotError('Forwarded report album is incomplete: '+label)
        if label not in selected or max(ids)>max(selected[label]):selected[label]=ids
    missing=set(EXPECTED)-selected.keys()
    if missing:raise BotError('Missing complete forwarded report albums: '+', '.join(sorted(missing)))
    return selected


def main():
    if os.getenv('GITHUB_ACTIONS')!='true':raise BotError('Actions only')
    bot=BotClient(os.environ['TELEGRAM_BOT_TOKEN']);me=bot.identity()
    owner=decrypt_recipient(bot._token,me['id'],json.loads(OWNER.read_text()))
    recipient=decrypt_recipient(bot._token,me['id'],json.loads(SECONDARY.read_text()))
    if owner==recipient:raise BotError('Additional recipient must differ from owner')
    if bot.api('getWebhookInfo').get('url'):raise BotError('Webhook registration requires its own update reader')
    updates=bot.api('getUpdates',{'timeout':0,'limit':100,'allowed_updates':['message']})
    selected=albums(updates,owner,dt.datetime.now(ZoneInfo('Asia/Yekaterinburg')).date())
    fingerprint=hashlib.sha256(SECONDARY.read_bytes()+json.dumps(selected,sort_keys=True).encode()).hexdigest()[:32]
    name='telegram-report-copy-'+fingerprint
    if any(not a.get('expired') for a in api('/actions/artifacts?per_page=100&name='+name)['artifacts']):raise BotError('This copy batch was already attempted; do not blindly resend')
    with open(os.environ['GITHUB_OUTPUT'],'a') as out:out.write('receipt='+name+'\n')
    receipt=Path('telegram-copy-receipt.json');state={}
    print(json.dumps({'forwarded_albums_validated':5,'photos':sum(map(len,selected.values()))}),flush=True)
    for label in EXPECTED:
        ids=selected[label];state[label]={'status':'attempted','photos':len(ids)};receipt.write_text(json.dumps(state))
        result=bot.api('copyMessages',{'chat_id':recipient,'from_chat_id':owner,'message_ids':ids})
        if len(result)!=len(ids) or any(type(m.get('message_id')) is not int or m['message_id']<=0 for m in result):raise BotError('Telegram did not confirm the complete copied album')
        state[label]['status']='accepted';receipt.write_text(json.dumps(state))
        print(json.dumps({'copied_album_accepted':True,'branch':label,'photos':len(result)}),flush=True)

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print(json.dumps({'report_copy_failed':True,'error':str(exc) if isinstance(exc,BotError) else type(exc).__name__}),flush=True)
        raise SystemExit(1) from None
