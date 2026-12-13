"""Visible synthetic-only touch check inside the isolated browser namespace."""
import json,socket,sys,threading
sys.path.insert(0,'/app')
from renderer import admit_process,create_window
from browser_policy import parse_request

PAGE=b'''<!doctype html><title>Steve browser touch test</title><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{font:24px sans-serif;background:#fff7ed;padding:16px;color:#111827}input{font:26px sans-serif;width:80%;padding:12px;margin:8px}iframe{height:120px;width:95%;border:1px solid #888}</style>
<h2>Steve browser touch test</h2><p>Use made-up words only. Tap each box, open Steve's keyboard, and try typing. Press Done at the top to return to photos.</p>
<input placeholder="Normal text"><input type="password" placeholder="Made-up password"><iframe src="/embedded"></iframe>'''
EMBEDDED=b'<!doctype html><style>input{font:24px sans-serif;padding:10px;width:80%}</style><input placeholder="Text inside an embedded page">'

def proxy(server):
    while True:
        try:client,_=server.accept()
        except OSError:return
        client.settimeout(2)
        try:
            data=bytearray()
            while b'\r\n\r\n' not in data and len(data)<32768:
                part=client.recv(4096)
                if not part:break
                data.extend(part)
            end=data.find(b'\r\n\r\n')+4
            request=parse_request(bytes(data[:end]))
            if request.method!='GET' or request.host!='portal.example' or request.port!=80:raise ValueError('synthetic-page-only')
            body=EMBEDDED if request.forward.startswith(b'GET /embedded ') else PAGE
            client.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nCache-Control: no-store\r\nConnection: close\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body)
        except Exception:
            try:client.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            except OSError:pass
        finally:client.close()

def main():
    admit_process()
    server=socket.socket(socket.AF_INET,socket.SOCK_STREAM);server.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    server.bind(('127.0.0.1',8877));server.listen(8)
    threading.Thread(target=proxy,args=(server,),daemon=True).start()
    expired={'value':False}
    ui=create_window('http://portal.example/start',lambda:ui.Gtk.main_quit())
    def expiry():expired['value']=True;ui.window.destroy();return False
    ui.GLib.timeout_add_seconds(120,expiry);ui.Gtk.main();server.close()
    print('STEVE_PHYSICAL_PUBLIC_FIXTURE_RESULT '+json.dumps({'done':ui.result['closed'],'failed':ui.result['failed'],'expired':expired['value']}),flush=True)
    return 2 if ui.result['failed'] or expired['value'] else 0

if __name__=='__main__':raise SystemExit(main())
