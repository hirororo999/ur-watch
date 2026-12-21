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
PROPERTIES={'40_3610':1904,'40_3120':1903}
JST=timezone(timedelta(hours=9))
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None
def scan():
    cooldown=300
    try:
        for t in TARGETS:
            result=dict(t,status='取得失敗',rooms=[],checked=now(),source_checked=None,count=None)
            pid=PROPERTIES.get(t['id'])
            try:
                if not pid:raise ValueError('物件ID未設定')
                req=urllib.request.Request('https://urvacant.com/api/v1/properties/ur/'+str(pid),headers={'User-Agent':AGENT,'Accept':'application/json'})
                with urllib.request.build_opener(NoRedirect()).open(req,timeout=15) as f:
                    raw=f.read(1000001)
                    if len(raw)>1000000:raise ValueError('応答が大きすぎます')
                    data=json.loads(raw)
                if data.get('source')!='ur' or data.get('property_id')!=pid or t['name'] not in data.get('property_name',''):raise ValueError('物件の照合に失敗')
                count=data.get('vacant_rooms')
                rows=data.get('rooms')
                if type(count)!=int or count<0 or not isinstance(rows,list):raise ValueError('空室データ形式が不正')
                if not all(isinstance(row,dict) and type(row.get('rooms'))==int and row['rooms']>0 and row.get('property_id')==pid for row in rows):raise ValueError('住戸の照合に失敗')
                if sum(row['rooms'] for row in rows)!=count:raise ValueError('空室数と明細が一致しません')
                result.update(count=count,rooms=[{k:str(row.get(k) or '不明')[:120] for k in ('floor_plan','floor_area','rent','common_fee','floor_band','vacant_since','rooms')} for row in rows])
                dt=datetime.fromisoformat(data['checked_at'].replace('Z','+00:00'))
                if dt.tzinfo is None:raise ValueError('確認時刻のタイムゾーン不明')
                age=(datetime.now(timezone.utc)-dt).total_seconds()
                result['source_checked']=dt.astimezone(JST).strftime('%Y/%m/%d %H:%M:%S')
                if age< -300:raise ValueError('確認時刻が未来です')
                if age>2700:result.update(status='情報が古いため現在は判定不可',stale=True)
                else:result.update(status='空室掲載あり（参考）' if count else '空室掲載なし（参考）',stale=False)
                print('VACANCY_API_OK',pid,'count',count,'source_checked',result['source_checked'],'stale',result['stale'],flush=True)
            except urllib.error.HTTPError as e:
                result['error']='データ提供元 HTTP '+str(e.code)
                if e.code in (403,429):
                    try:cooldown=max(3600,int(e.headers.get('Retry-After','0')))
                    except ValueError:cooldown=3600
                    print('VACANCY_API_STOP',pid,e.code,flush=True)
                    with LOCK:
                        state['items']=[dict(x,status='取得停止（提供元のアクセス制限）',rooms=[],checked=now(),error=result['error']) for x in TARGETS]
                    return
            except Exception as e:result['error']=str(e)[:160]
            if result.get('error'):print('VACANCY_API_ERROR',pid,result['error'],flush=True)
            with LOCK:
                for idx,x in enumerate(TARGETS):
                    if x['id']==t['id']:state['items'][idx]=result
            time.sleep(1)
    finally:
        with LOCK:state.update(busy=False,checked=now(),next_allowed=time.time()+cooldown)
def start_scan():
    with LOCK:
        if state['busy'] or time.time()<state['next_allowed']:return False
        state['busy']=True
    threading.Thread(target=scan,daemon=True).start()
    return True
def icon():
    size=192
    raw=b''.join(b'\0'+b''.join(bytes((220,246,228)) if abs(((x-96)**2+(y-96)**2)**.5-64)<4 or abs(((x-96)**2+(y-96)**2)**.5-39)<4 or (abs(x-96)<3 and y<96 and y>32) or (x-96)**2+(y-96)**2<100 else bytes((20,61,54)) for x in range(size)) for y in range(size))
    def chunk(t,d):return struct.pack('!I',len(d))+t+d+struct.pack('!I',zlib.crc32(t+d)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',size,size,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')
HEAD='''<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#143d36"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="UR Watch"><link rel="apple-touch-icon" href="/icon.png"><link rel="manifest" href="/manifest.webmanifest"><title>UR Watch</title><style>*{box-sizing:border-box}body{margin:0;background:#f4f6f8;color:#19332f;font:16px/1.6 -apple-system,BlinkMacSystemFont,sans-serif}main{max-width:600px;margin:auto;padding:24px 18px}h1{font-size:30px;margin:0}small,.note{color:#536762}.hero{background:#143d36;color:white;padding:20px;border-radius:20px;margin:18px 0}.hero small{color:#d5e9df}button,input{width:100%;border:0;padding:16px;border-radius:12px;font:700 17px -apple-system,sans-serif;margin-top:12px}button{background:#d8f4df;color:#143d36}button:disabled{opacity:.55}.card{background:white;border:1px solid #dfe7e4;padding:17px;margin:12px 0;border-radius:15px}h2{font-size:19px;margin:0}a{display:block;color:#155d50;padding:10px 0}p{margin:6px 0}.good{color:#137348;font-weight:bold}.bad{color:#934521}.note{font-size:13px}</style></head><body><main><small>PRIVATE VACANCY MONITOR · v1.3</small><h1>戸塚 UR Watch</h1>'''
LOGIN=HEAD+'''<section class="hero"><p>初回のみアクセスコードを入力してください。</p><form method="post" action="/login"><input name="key" type="password" placeholder="アクセスコード" required><button>開く</button></form></section></main></body></html>'''
HTML=HEAD+'''<section class="hero"><small>公開API連携モード</small><p id="last">最終取得：未確認</p><button id="go">今すぐ空室確認</button><p id="msg" role="status"></p></section><div id="list"></div><section class="card"><h2>空室メール通知</h2><p>データ提供元のサービスで2団地を登録すると、空室のメール通知を受け取れます（別途登録が必要）。</p><a href="https://urvacant.com/ur/1904" target="_blank" rel="noopener noreferrer">プロムナード矢部の通知登録 →</a><a href="https://urvacant.com/ur/1903" target="_blank" rel="noopener noreferrer">コンフォール上倉田の通知登録 →</a></section><p class="note">データ提供元：<a href="https://urvacant.com/" target="_blank" rel="noopener noreferrer">UR・JKK空室チェック（非公式）</a> 約15分ごとの確認記録。45分を超えたデータは古い情報として表示します。号室は提供されません。申込可否は必ずUR公式でご確認ください。アプリ独自の24時間巡回・プッシュ通知は未設定。再取得間隔は5分以上。無料サーバーは休止する場合があります。</p></main><script>
const go=document.querySelector('#go'),msg=document.querySelector('#msg'),last=document.querySelector('#last'),list=document.querySelector('#list');
function add(p,tag,t,cls){const e=document.createElement(tag);e.textContent=t;if(cls)e.className=cls;p.append(e);return e}
function link(p,t,url){const a=add(p,'a',t);a.href=url;a.target='_blank';a.rel='noopener noreferrer';return a}
async function update(){try{const r=await fetch('/api/status',{cache:'no-store'});if(r.status===401){location.reload();return}if(!r.ok)throw Error();const s=await r.json();last.textContent='最終取得：'+(s.checked||'未確認');const w=Math.max(0,Math.ceil(s.next_allowed-Date.now()/1000));go.disabled=s.busy||w>0;go.textContent=s.busy?'確認中…':w>0?'再確認まで '+w+'秒':'今すぐ空室確認';if(!s.busy&&s.checked)msg.textContent='確認終了。提供元の確認時刻もご確認ください。';list.replaceChildren();for(const t of s.items){const c=add(list,'section','','card');add(c,'h2',t.name);add(c,'p',t.status,t.status.startsWith('空室掲載あり')?'good':t.status.startsWith('空室掲載なし')?'':'bad');if(t.source_checked)add(c,'p','提供元の確認：'+t.source_checked+' JST','note');if(t.count!==null&&t.count!==undefined)add(c,'p',(t.stale?'過去の掲載数：':'掲載数：')+t.count+'室');if(t.error)add(c,'p',t.error,'note');for(const room of t.rooms){const d=add(c,'div','','card');add(d,'p',room.floor_plan+' / '+room.floor_area+' / '+room.rooms+'室');add(d,'p','家賃 '+room.rent+'　共益費 '+room.common_fee);add(d,'small','階：'+room.floor_band)}link(c,'UR公式で確認する →',t.url);link(c,'提供元の詳細ページ →','https://urvacant.com/ur/'+({'40_3610':1904,'40_3120':1903}[t.id]))}}catch(e){msg.textContent='接続できません。再読み込みしてください。';go.disabled=true}}
go.onclick=async()=>{go.disabled=true;try{const r=await fetch('/api/check',{method:'POST',headers:{'X-UR-Watch':'manual'}});if(r.status===401){location.reload();return}msg.textContent=(await r.json()).message;await update()}catch(e){msg.textContent='接続失敗';await update()}};update();setInterval(update,3000);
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
        if not start_scan():return self.j({'message':'確認中、または再取得制限中です'},429)
        return self.j({'message':'2団地を確認しています'},202)
if __name__=='__main__':
    server=ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','10000'))),H)
    start_scan()
    server.serve_forever()
