import os, json, secrets, subprocess, tempfile, pathlib, hmac, base64, re
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
ROOT=pathlib.Path(__file__).parent
PASSWORD=os.environ.get('REELFACTORY_PASSWORD') or secrets.token_urlsafe(18)
FONT=os.environ.get('REELFACTORY_FONT','/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')
TOKEN=base64.b64encode(('owner:'+PASSWORD).encode()).decode()
def render(text, seconds, theme, output, media=None):
    if not pathlib.Path(FONT).is_file(): raise ValueError('Set REELFACTORY_FONT to a valid TTF font path')
    colors={'midnight':'0x171324','rose':'0x442339','ocean':'0x12364a'}
    with tempfile.TemporaryDirectory() as d:
        d=pathlib.Path(d); (d/'caption.txt').write_text('\n'.join(__import__('textwrap').wrap(text,25)),encoding='utf-8')
        import shutil
        shutil.copyfile(FONT,d/'font.ttf')
        args=['ffmpeg','-hide_banner','-loglevel','error','-y']
        if media:
            args+=['-stream_loop','-1','-i',str(media)]
        else: args+=['-f','lavfi','-i',f'color=c={colors[theme]}:s=1080x1920:r=24']
        vf="scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=24,drawbox=x=0:y=650:w=1080:h=620:color=black@0.35:t=fill,drawtext=fontfile=font.ttf:textfile=caption.txt:expansion=none:fontsize=58:fontcolor=white:line_spacing=18:x=(w-tw)/2:y=(h-th)/2+20*sin(t*2):alpha='min(1,t/0.7)',format=yuv420p"
        subprocess.run(args+['-vf',vf,'-t',str(seconds),'-an','-c:v','libx264','-threads','2','-preset','ultrafast','-movflags','+faststart',str(pathlib.Path(output).resolve())],cwd=d,check=True,timeout=180,capture_output=True)
class Handler(BaseHTTPRequestHandler):
    def auth(self):
        if hmac.compare_digest(self.headers.get('Authorization',''),'Basic '+TOKEN): return True
        self.send_response(401); self.send_header('WWW-Authenticate','Basic realm="ReelFactory Owner"'); self.end_headers(); return False
    def reply(self,status,body,kind='application/json'):
        self.send_response(status); self.send_header('Content-Type',kind); self.send_header('Content-Length',str(len(body))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if not self.auth(): return
        if self.path=='/': self.reply(200,(ROOT/'static/index.html').read_bytes(),'text/html; charset=utf-8')
        else: self.reply(404,b'Not found','text/plain')
    def do_POST(self):
        if not self.auth(): return
        if self.path!='/render': return self.reply(404,b'{}')
        try:
            if self.headers.get('X-ReelFactory')!='1': raise ValueError('Invalid request')
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=30_000_000: raise ValueError('Request too large')
            data=json.loads(self.rfile.read(n)); text=data['text']; seconds=int(data['seconds']); theme=data['theme']
            if not isinstance(text,str) or not 1<=len(text)<=240 or not 3<=seconds<=30 or theme not in ('midnight','rose','ocean'): raise ValueError('Invalid render settings')
            with tempfile.TemporaryDirectory() as d:
                p=pathlib.Path(d); media=None
                if data.get('media'):
                    media=p/'input'; media.write_bytes(base64.b64decode(data['media'],validate=True))
                out=p/'reel.mp4'; render(text,seconds,theme,out,media); self.reply(200,out.read_bytes(),'video/mp4')
        except Exception as e: self.reply(400,json.dumps({'error':str(e) if isinstance(e,ValueError) else 'Rendering failed. Check FFmpeg and media format.'}).encode())
if __name__=='__main__':
    print('Owner: owner\nPassword: '+PASSWORD+'\nOpen http://127.0.0.1:8765',flush=True)
    ThreadingHTTPServer(('127.0.0.1',8765),Handler).serve_forever()
