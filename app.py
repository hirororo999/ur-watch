import os,json,time,threading,hmac,hashlib,secrets,re,urllib.parse,urllib.request,urllib.error,urllib.robotparser,struct,zlib
from datetime import datetime,timezone,timedelta
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
BASE='https://www.ur-net.go.jp'
AGENT='Personal-UR-Watch/1.0'
KEY=os.environ['WATCH_KEY']
TARGETS=[dict(id=i,name=n,url=BASE+'/chintai/sp/kanto/kanagawa/'+i+'.html') for i,n in json.loads(os.environ['UR_TARGETS']) if re.fullmatch(r'\d{2}_\d{4}',i)]
AUTH=hmac.new(KEY.encode(),b'private-dashboard-v1',hashlib.sha256).hexdigest()
LOCK=threading.Lock()
state=dict(busy=False,checked=None,next_allowed=0,items=[dict(t,status='未確認',rooms=[]) for t in TARGETS])
def now(): return datetime.now(timezone(timedelta(hours=9))).strftime('%Y/%m/%d %H:%M:%S')
API_HOST='chintai.r6.ur-net.go.jp'
def get_rules(host):
    origin='https://'+host
    rp=urllib.robotparser.RobotFileParser()
    try:
        with urllib.request.urlopen(urllib.request.Request(origin+'/robots.txt',headers={'User-Agent':AGENT}),timeout=8) as f:
            if urllib.parse.urlsplit(f.geturl()).hostname!=host: raise RuntimeError('robots.txtの転送先が不明')
            rp.parse(f.read(500000).decode('utf-8','replace').splitlines())
    except urllib.error.HTTPError as e:
        if e.code in (404,410): rp.parse([])
        else: raise RuntimeError('巡回可否の確認不可: '+host+' HTTP '+str(e.code))
    delay=rp.crawl_delay(AGENT) or rp.crawl_delay('*') or 0
    if delay>30: raise RuntimeError('指定アクセス間隔により停止')
    return rp,max(2,delay)
JS="""id=>{
const norm=x=>x.replace(/\\s+/g,'').trim();
const hs=[...document.querySelectorAll('h1,h2,h3,h4')],h=hs.find(x=>norm(x.innerText)==='空室情報');
if(!h)return {error:true};
const end=hs.find(x=>(h.compareDocumentPosition(x)&4)&&+x.tagName.slice(1)<=+h.tagName.slice(1));
const inside=x=>(h.compareDocumentPosition(x)&4)&&(!end||(x.compareDocumentPosition(end)&4));
const visible=x=>x.getClientRects().length>0&&getComputedStyle(x).visibility!=='hidden';
const rooms=[...document.querySelectorAll('a[href]')].filter(x=>inside(x)&&visible(x)).map(x=>{const u=new URL(x.href);return {id:u.searchParams.get('JKSS')||u.searchParams.get('jkss'),url:u.href,ok:u.hostname==='www.ur-net.go.jp'&&u.pathname.endsWith(id+'_room.html')}}).filter(x=>x.ok&&/^[0-9A-Za-z_-]+$/.test(x.id||''));
const empty=[...document.querySelectorAll('p,div,li,span')].some(x=>inside(x)&&visible(x)&&norm(x.innerText||'').length<350&&norm(x.innerText||'').includes('当サイトからすぐにご案内できるお部屋がございません'));
return {rooms,empty};
}"""
def scan():
    try:
        from playwright.sync_api import sync_playwright
        rp,delay=get_rules('www.ur-net.go.jp')
        if any(not rp.can_fetch(AGENT,t['url']) for t in TARGETS): raise RuntimeError('サイトの巡回制限により停止')
        policies={'www.ur-net.go.jp':rp}
        api_error=None
        try:
            api_rules,api_delay=get_rules(API_HOST)
            policies[API_HOST]=api_rules
            delay=max(delay,api_delay)
        except Exception as e: api_error=str(e)[:130]
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True,args=['--disable-dev-shm-usage'])
            try:
                for idx,t in enumerate(TARGETS):
                    if idx:time.sleep(delay)
                    result=dict(t,status='取得失敗',rooms=[],checked=now())
                    page=None
                    try:
                        page=browser.new_page(user_agent=AGENT,viewport={'width':390,'height':844})
                        errors=[]
                        room_responses=[]
                        seen=[]
                        def relevant(q):
                            u=urllib.parse.urlsplit(q.url)
                            return u.hostname in ('www.ur-net.go.jp',API_HOST) and '/chintai/api/' in u.path and ('bukken' in u.path or 'room' in u.path)
                        def route(r):
                            q=r.request;u=urllib.parse.urlsplit(q.url)
                            policy=policies.get(u.hostname)
                            allowed=bool(policy and u.scheme=='https' and policy.can_fetch(AGENT,q.url) and (u.hostname!='chintai.r6.ur-net.go.jp' or (u.path.startswith('/chintai/api/') and q.resource_type in ('xhr','fetch','preflight'))))
                            if q.resource_type in ('image','font','media') or not allowed:
                                if relevant(q):errors.append('巡回制限: '+u.hostname+u.path)
                                r.abort()
                            else:
                                if relevant(q):seen.append(u.path)
                                r.continue_()
                        def response(r):
                            if relevant(r.request):
                                path=urllib.parse.urlsplit(r.url).path
                                if r.status>=400:errors.append('HTTP '+str(r.status)+' '+path)
                                elif 'detail_bukken_room' in path and 200<=r.status<300:room_responses.append(r.status)
                        page.route('**/*',route)
                        page.on('response',response)
                        resp=page.goto(t['url'],wait_until='domcontentloaded',timeout=25000)
                        if not resp or resp.status>=400 or urllib.parse.urlsplit(page.url).hostname!='www.ur-net.go.jp':raise RuntimeError('公式サイトに接続できません')
                        try:page.wait_for_load_state('networkidle',timeout=15000)
                        except Exception:pass
                        page.wait_for_timeout(1500)
                        data=page.evaluate(JS,t['id'])
                        print('UR_SCAN',t['id'], 'api_policy',API_HOST in policies,'api_error',api_error,'requests',seen[:12],'responses',room_responses,'errors',errors[:8],'dom',{'heading':not data.get('error'),'rooms':len(data.get('rooms',[])),'empty':data.get('empty')},flush=True)
                        if errors:raise RuntimeError(errors[0]+(' / '+api_error if api_error else ''))
                        if data.get('error'):raise RuntimeError('空室情報の見出しを確認できません')
                        rooms=list({x['id']:dict(id=x['id'],url=x['url']) for x in data['rooms']}.values())
                        if rooms:result.update(status='空室掲載あり',rooms=rooms)
                        elif data.get('empty') and room_responses:result.update(status='公式サイトに空室表示なし')
                        elif data.get('empty'):raise RuntimeError('空室なし表示は確認したが、最新データの応答を確認できません')
                        else:raise RuntimeError('空室欄の判定不可')
                    except Exception as e:result['error']=str(e)[:180];print('UR_SCAN_ERROR',t['id'],str(e)[:180],flush=True)
                    finally:
                        if page:page.close()
                    with LOCK:state['items'][idx]=result
            finally:browser.close()
    except Exception as e:
        print('UR_SCAN_ERROR',str(e)[:180],flush=True)
        with LOCK:state['items']=[dict(t,status='取得失敗',rooms=[],checked=now(),error=str(e)[:180]) for t in TARGETS]
    finally:
        with LOCK:state.update(busy=False,checked=now(),next_allowed=time.time()+300)
def icon():
    size=192
    raw=b''.join(b'\0'+b''.join(bytes((220,246,228)) if abs(((x-96)**2+(y-96)**2)**.5-64)<4 or abs(((x-96)**2+(y-96)**2)**.5-39)<4 or (abs(x-96)<3 and y<96 and y>32) or (x-96)**2+(y-96)**2<100 else bytes((20,61,54)) for x in range(size)) for y in range(size))
    def chunk(t,d):return struct.pack('!I',len(d))+t+d+struct.pack('!I',zlib.crc32(t+d)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',size,size,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')
HEAD='''<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#143d36"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="UR Watch"><link rel="apple-touch-icon" href="/icon.png"><link rel="manifest" href="/manifest.webmanifest"><title>UR Watch</title><style>*{box-sizing:border-box}body{margin:0;background:#f4f6f8;color:#19332f;font:16px/1.6 -apple-system,BlinkMacSystemFont,sans-serif}main{max-width:600px;margin:auto;padding:24px 18px}h1{font-size:30px;margin:0}small,.note{color:#536762}.hero{background:#143d36;color:white;padding:20px;border-radius:20px;margin:18px 0}.hero small{color:#d5e9df}button,input{width:100%;border:0;padding:16px;border-radius:12px;font:700 17px -apple-system,sans-serif;margin-top:12px}button{background:#d8f4df;color:#143d36}button:disabled{opacity:.55}.card{background:white;border:1px solid #dfe7e4;padding:17px;margin:12px 0;border-radius:15px}h2{font-size:19px;margin:0}a{display:block;color:#155d50;padding:10px 0}p{margin:6px 0}.good{color:#137348;font-weight:bold}.bad{color:#934521}.note{font-size:13px}</style></head><body><main><small>PRIVATE VACANCY MONITOR · v1.1</small><h1>戸塚 UR Watch</h1>'''
LOGIN=HEAD+'''<section class="hero"><p>初回のみアクセスコードを入力してください。</p><form method="post" action="/login"><input name="key" type="password" placeholder="アクセスコード" required><button>開く</button></form></section></main></body></html>'''
HTML=HEAD+'''<section class="hero"><small>手動空室確認</small><p id="last">最終確認：未確認</p><button id="go">今すぐ空室確認</button><p id="msg"></p></section><div id="list"></div><p class="note">非公式・個人用。UR公式サイトの掲載情報を確認します。取得失敗は空室なしを意味しません。実際の空室・先着順の状況は公式窓口へ。再確認は巡回完了から5分後。無料サーバーのため、初回起動が遅れる場合があります。自動監視・プッシュ通知は未接続。</p></main><script>
const go=document.querySelector('#go'),msg=document.querySelector('#msg'),last=document.querySelector('#last'),list=document.querySelector('#list');
function add(parent,tag,text,cls){const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;parent.append(e);return e}
async function update(){try{const r=await fetch('/api/status',{cache:'no-store'});if(r.status===401){location.reload();return}if(!r.ok)throw Error();const s=await r.json();last.textContent='最終確認：'+(s.checked||'未確認');const wait=Math.max(0,Math.ceil(s.next_allowed-Date.now()/1000));go.disabled=s.busy||wait>0;go.textContent=s.busy?'確認中…':wait>0?'再確認まで '+wait+'秒':'今すぐ空室確認';if(!s.busy&&s.checked)msg.textContent=s.items.some(t=>t.status==='取得失敗')?'確認終了（一部または全部の取得失敗）':'確認終了';list.replaceChildren();for(const t of s.items){const c=add(list,'section','','card');add(c,'h2',t.name);add(c,'p',t.status,t.status==='空室掲載あり'?'good':t.status==='取得失敗'?'bad':'');if(t.checked)add(c,'small',t.checked);if(t.error)add(c,'p',t.error,'note');for(const room of t.rooms){const a=add(c,'a','掲載住戸 '+room.id+' →');a.href=room.url;a.rel='noopener noreferrer'}const a=add(c,'a','UR公式ページを開く →');a.href=t.url;a.rel='noopener noreferrer'}}catch(e){msg.textContent='サーバーに接続できません。再読み込みしてください。';go.disabled=true}}
go.onclick=async()=>{go.disabled=true;msg.textContent='確認を依頼しています…';try{const r=await fetch('/api/check',{method:'POST',headers:{'X-UR-Watch':'manual'}});if(r.status===401){location.reload();return}msg.textContent=(await r.json()).message;await update()}catch(e){msg.textContent='接続失敗';await update()}};update();setInterval(update,3000);
</script></body></html>'''
ICON=icon()
MANIFEST=json.dumps(dict(name='戸塚 UR Watch',short_name='UR Watch',start_url='/',display='standalone',background_color='#f4f6f8',theme_color='#143d36',icons=[dict(src='/icon.png',sizes='192x192',type='image/png')]),ensure_ascii=False)
class H(BaseHTTPRequestHandler):
    def auth(self):
        for part in self.headers.get('Cookie','').split(';'):
            k,_,v=part.strip().partition('=')
            if k=='ur_session' and hmac.compare_digest(v,AUTH):return True
        return False
    def reply(self,body,typ='text/html; charset=utf-8',status=200,headers=None):
        if isinstance(body,str):body=body.encode()
        self.send_response(status)
        self.send_header('Content-Type',typ);self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('X-Frame-Options','DENY');self.send_header('Content-Length',str(len(body)))
        for k,v in (headers or {}).items():self.send_header(k,v)
        self.end_headers();self.wfile.write(body)
    def j(self,obj,status=200):self.reply(json.dumps(obj,ensure_ascii=False),'application/json; charset=utf-8',status)
    def do_GET(self):
        path=urllib.parse.urlsplit(self.path).path
        if path=='/health':return self.reply('ok','text/plain')
        if path=='/icon.png':return self.reply(ICON,'image/png')
        if path=='/manifest.webmanifest':return self.reply(MANIFEST,'application/manifest+json')
        if path=='/':return self.reply(HTML if self.auth() else LOGIN)
        if not self.auth():return self.j({'message':'ログインが必要です'},401)
        if path=='/api/status':
            with LOCK:return self.j(state)
        self.send_error(404)
    def do_POST(self):
        path=urllib.parse.urlsplit(self.path).path
        if path=='/login':
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<2048:return self.send_error(400)
            key=urllib.parse.parse_qs(self.rfile.read(n).decode('utf-8','replace')).get('key',[''])[0]
            if not hmac.compare_digest(key,KEY):
                time.sleep(1);return self.reply(LOGIN,status=403)
            return self.reply('',status=303,headers={'Location':'/','Set-Cookie':'ur_session='+AUTH+'; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=2592000'})
        if not self.auth():return self.j({'message':'ログインが必要です'},401)
        if path!='/api/check' or self.headers.get('X-UR-Watch')!='manual':return self.send_error(403)
        with LOCK:
            if state['busy']:return self.j({'message':'確認中です'},202)
            if time.time()<state['next_allowed']:return self.j({'message':'アクセス間隔を守るため、少し時間を空けてください'},429)
            state['busy']=True
        threading.Thread(target=scan,daemon=True).start()
        self.j({'message':'2団地の空室情報を確認中です'},202)
if __name__=='__main__':ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','10000'))),H).serve_forever()
