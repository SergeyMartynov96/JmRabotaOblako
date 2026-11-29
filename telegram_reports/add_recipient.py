"""Resolve only the explicitly authorized private Telegram account."""
import json,os
from .transport import BotClient,BotError,encrypt_recipient


def main():
    if os.getenv('GITHUB_ACTIONS')!='true':raise BotError('Actions only')
    client=BotClient(os.environ['TELEGRAM_BOT_TOKEN']);me=client.identity()
    if client.api('getWebhookInfo').get('url'):raise BotError('Existing webhook requires its own recipient registration')
    updates=client.api('getUpdates',{'timeout':0,'limit':100,'allowed_updates':['message']})
    found=set()
    for entry in updates:
        msg=entry.get('message',{});sender=msg.get('from',{});chat=msg.get('chat',{})
        if (chat.get('type')=='private' and type(chat.get('id')) is int and chat['id']>0
            and sender.get('id')==chat['id'] and not sender.get('is_bot')
            and sender.get('username','').casefold()=='ok_lesya'
            and chat.get('username','').casefold()=='ok_lesya'
            and msg.get('text','').split() and msg['text'].split()[0].split('@')[0]=='/start'):found.add(chat['id'])
    if len(found)!=1:raise BotError('No unique pending private Start from the authorized username; send Start again')
    recipient=found.pop()
    message=client.api('sendMessage',{'chat_id':recipient,'text':'Подключаю вам отчёты LifeMart от этого бота. Это проверка доставки.'})
    if message.get('chat',{}).get('id')!=recipient or message.get('chat',{}).get('type')!='private' or not message.get('message_id'):raise BotError('Private connection test not confirmed')
    print(json.dumps({'secondary_test_accepted':True,'encrypted_binding':encrypt_recipient(client._token,me['id'],recipient)}),flush=True)

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print(json.dumps({'secondary_connected':False,'error':str(exc) if isinstance(exc,BotError) else type(exc).__name__}),flush=True)
        raise SystemExit(1) from None
