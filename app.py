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
def icon():
    size=192
    raw=b''.join(b'\0'+b''.join(bytes((220,246,228)) if abs(((x-96)**2+(y-96)**2)**.5-64)<4 or abs(((x-96)**2+(y-96)**2)**.5-39)<4 or (abs(x-96)<3 and y<96 and y>32) or (x-96)**2+(y-96)**2<100 else bytes((20,61,54)) for x in range(size)) for y in range(size))
    def chunk(t,d):return struct.pack('!I',len(d))+t+d+struct.pack('!I',zlib.crc32(t+d)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',size,size,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')
HEAD='''<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#143d36"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="UR Watch"><link rel="apple-touch-icon" href="/icon.png"><link rel="manifest" href="/manifest.webmanifest"><title>UR Watch</title><style>*{box-sizing:border-box}body{margin:0;background:#f4f6f8;color:#19332f;font:16px/1.6 -apple-system,BlinkMacSystemFont,sans-serif}main{max-width:600px;margin:auto;padding:24px 18px}h1{font-size:30px;margin:0}small,.note{color:#536762}.hero{background:#143d36;color:white;padding:20px;border-radius:20px;margin:18px 0}.hero small{color:#d5e9df}button,input{width:100%;border:0;padding:16px;border-radius:12px;font:700 17px -apple-system,sans-serif;margin-top:12px}button{background:#d8f4df;color:#143d36}button:disabled{opacity:.55}.card{background:white;border:1px solid #dfe7e4;padding:17px;margin:12px 0;border-radius:15px}h2{font-size:19px;margin:0}a{display:block;color:#155d50;padding:10px 0}p{margin:6px 0}.good{color:#137348;font-weight:bold}.bad{color:#934521}.note{font-size:13px}</style></head><body><main><small>PRIVATE VACANCY MONITOR · v1.2</small><h1>戸塚 UR Watch</h1>'''
LOGIN=HEAD+'''<section class="hero"><p>初回のみアクセスコードを入力してください。</p><form method="post" action="/login"><input name="key" type="password" placeholder="アクセスコード" required><button>開く</button></form></section></main></body></html>'''
HTML=HEAD+'''<section class="hero"><small>公式ページ直接確認モード</small><p>サーバーからの自動取得は停止中です。</p><p>下のボタンでUR公式ページを開き、空室情報欄をご確認ください。</p><a href="https://www.ur-net.go.jp/chintai/sp/kanto/kanagawa/eki/2619.html" style="color:#d8f4df" target="_blank" rel="noopener noreferrer">戸塚駅の公式空室検索を開く →</a></section><div id="list"></div><section class="card"><h2>公式の空室通知</h2><a href="https://www.ur-net.go.jp/chintai/sp/akishitsu/" target="_blank" rel="noopener noreferrer">UR空室情報お届けサービス →</a><p class="note">対象団地・利用資格は公式窓口に確認してください。</p></section><section class="card"><h2>お問い合わせ</h2><p>UR賃貸ショップ戸塚モディ</p><a href="tel:0454355885">045-435-5885</a><p class="note">10:00〜18:00、水曜・年末年始休業</p></section><p class="note">非公式・個人用。記録はこの端末に保存されます。自動検知・プッシュ通知は未接続です。表示された記録は、ご自身の目視確認結果であり、最新の空室状況を保証するものではありません。</p></main><script>
const targets=__TARGETS__,list=document.querySelector('#list');
function add(parent,tag,text,cls){const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;parent.append(e);return e}
function read(id){try{return JSON.parse(localStorage.getItem('ur-manual-v1:'+id)||'null')}catch(e){return null}}
function save(id,status){try{localStorage.setItem('ur-manual-v1:'+id,JSON.stringify({status,time:new Date().toISOString()}));return true}catch(e){return false}}
function show(){list.replaceChildren();for(const t of targets){const c=add(list,'section','','card');add(c,'h2',t.name);const rec=read(t.id);add(c,'p',rec?'目視記録：'+rec.status:'目視記録：未確認',rec&&rec.status==='空室あり'?'good':'');if(rec)add(c,'small',new Date(rec.time).toLocaleString('ja-JP',{timeZone:'Asia/Tokyo'})+' (日本時間)');const a=add(c,'a','UR公式の空室情報を開く →');a.href=t.url;a.target='_blank';a.rel='noopener noreferrer';a.style.cssText='display:block;background:#143d36;color:white;text-align:center;border-radius:12px;padding:14px;margin:12px 0;text-decoration:none;font-weight:bold';add(c,'p','公式ページを確認した後に記録：','note');for(const s of ['空室あり','空室表示なし','判定できず']){const b=add(c,'button',s);b.style.cssText='width:auto;font-size:14px;padding:10px;margin:4px 6px 0 0';b.onclick=()=>{if(save(t.id,s))show();else alert('端末に記録できませんでした')}}}}
show();
</script></body></html>'''.replace('__TARGETS__',json.dumps(TARGETS,ensure_ascii=False).replace('<','\\u003c'))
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
        return self.j({'message':'自動取得は停止中です。公式ページをご確認ください。'},503)
if __name__=='__main__':ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','10000'))),H).serve_forever()
