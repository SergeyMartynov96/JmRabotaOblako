"""Owner-only single-photo delivery, with no ambiguous-send retries."""
import base64,html,json,urllib.request,urllib.error,uuid
from pathlib import Path
from .transport import BotError,telegram_photo

def send_photo(bot,owner,path,caption):
    boundary='historical-'+uuid.uuid4().hex
    image=telegram_photo(Path(path).read_bytes())
    parts=[]
    for key,value in [('chat_id',str(owner)),('caption',caption)]:
        parts.append(('--'+boundary+'\r\nContent-Disposition: form-data; name="'+key+'"\r\n\r\n'+value+'\r\n').encode())
    parts.append(('--'+boundary+'\r\nContent-Disposition: form-data; name="photo"; filename="report.jpg"\r\nContent-Type: image/jpeg\r\n\r\n').encode()+image+b'\r\n')
    parts.append(('--'+boundary+'--\r\n').encode())
    request=urllib.request.Request('https://api.telegram.org/bot'+bot._token+'/sendPhoto',data=b''.join(parts),headers={'Content-Type':'multipart/form-data; boundary='+boundary})
    try:
        with urllib.request.urlopen(request,timeout=120) as response:payload=json.load(response)
    except Exception:raise BotError('Historical photo delivery unconfirmed; do not retry automatically') from None
    message=payload.get('result',{})
    if not payload.get('ok') or message.get('chat',{}).get('id')!=owner or not message.get('message_id'):
        raise BotError('Historical photo receipt mismatch; do not retry automatically')
    return True

def compose_three(browser,paths,dest,caption):
    context=browser.new_context(viewport={'width':2200,'height':1200});page=context.new_page()
    imgs=['data:image/png;base64,'+base64.b64encode(Path(p).read_bytes()).decode() for p in paths]
    document='<html><meta charset="utf-8"><style>body{margin:0;background:white;font:24px Arial}main{padding:18px}h2{font-size:26px;margin:0 0 12px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px}img{width:100%;display:block}h3{font-size:20px;margin:4px}</style><main><h2>'+html.escape(caption)+'</h2><div class="grid">'
    for title,src in zip(['Списания %','Упущенная выручка %','Продажа блюд'],imgs):
        if title=='Упущенная выручка %':document+='<div></div>'
        document+='<section><h3>'+title+'</h3><img src="'+src+'"></section>'
    try:
        page.set_content(document+'</div></main>')
        page.wait_for_function('() => [...document.images].every(i=>i.complete && i.naturalWidth>0)')
        page.locator('main').screenshot(path=str(dest))
    finally:context.close()
