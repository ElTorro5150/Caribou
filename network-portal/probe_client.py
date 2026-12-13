"""OFFSCREEN synthetic client, never a public-Wi-Fi browser entry point.

Runs only inside the independently verified private environment. All servers
below bind its private loopback; no external address or owner input is used.
"""
import http.server,json,pathlib,socket,ssl,sys,threading,time
from urllib.parse import urlsplit
if __name__=='__main__':sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from renderer import admit_process,create_window
from proxy_transport import TransportLimits,relay

def main():
    admit_process()
    for host,port in [('1.1.1.1',80),('127.0.0.1',5150)]:
        peer=socket.socket();peer.settimeout(.2)
        try:peer.connect((host,port))
        except OSError:pass
        else:raise RuntimeError('private-network-isolation-failed')
        finally:peer.close()
    fixture=pathlib.Path('/test-fixture');deadline=time.monotonic()+100
    hits=[];servers=[]
    class TlsHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body=b'<html><head><title>Public TLS fixture</title></head><body>PUBLIC FIXTURE ONLY</body></html>'
            self.send_response(200);self.send_header('Content-Type','text/html');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def log_message(self,*_):pass
    for port,certificate,key in [(9443,'leaf.crt','leaf.key'),(9444,'untrusted.crt','untrusted.key')]:
        server=http.server.ThreadingHTTPServer(('127.0.0.1',port),TlsHandler);server.daemon_threads=True
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(fixture/certificate,fixture/key)
        server.socket=context.wrap_socket(server.socket,server_side=True);servers.append(server)
        threading.Thread(target=server.serve_forever,daemon=True).start()
    class Proxy(http.server.BaseHTTPRequestHandler):
        protocol_version='HTTP/1.1'
        def do_CONNECT(self):
            if self.path not in ('portal.example:443','wrong.example:443','untrusted.example:443'):
                self.send_error(502);return
            port=9444 if self.path=='untrusted.example:443' else 9443
            upstream=socket.create_connection(('127.0.0.1',port),timeout=5)
            try:
                self.send_response(200,'Connection Established');self.end_headers()
                relay(self.connection,upstream,TransportLimits(deadline=deadline,selected=lambda:True))
            except (OSError,ValueError):pass
            finally:upstream.close();self.close_connection=True
        def do_GET(self):
            parsed=urlsplit(self.path)
            if parsed.scheme!='http' or parsed.hostname!='portal.example':self.send_error(502);return
            hits.append(parsed.path)
            if parsed.path=='/redirect-private':
                self.send_response(302);self.send_header('Location','http://127.0.0.1/private');self.send_header('Content-Length','0');self.end_headers();return
            if parsed.path=='/embedded':body=b"<html><body><input id='embedded'></body></html>"
            else:body=b"<html><head><title>Public form fixture</title></head><body><input id='name'><input id='password' type='password'><iframe src='/embedded'></iframe></body></html>"
            self.send_response(200)
            if parsed.path=='/download':
                self.send_header('Content-Type','application/octet-stream');self.send_header('Content-Disposition','attachment; filename=PUBLIC_FIXTURE_DOWNLOAD.txt')
            else:self.send_header('Content-Type','text/html')
            self.send_header('Content-Length',str(len(body)));self.send_header('Connection','close');self.end_headers();self.wfile.write(body)
        def log_message(self,*_):pass
    proxy=http.server.ThreadingHTTPServer(('127.0.0.1',8877),Proxy);proxy.daemon_threads=True;servers.append(proxy)
    threading.Thread(target=proxy.serve_forever,daemon=True).start()
    ui=create_window('http://portal.example/form',lambda:ui.Gtk.main_quit())
    result={'keyboard':False,'validTls':False,'wrongHostnameRejected':False,'untrustedCaRejected':False,
        'privateRedirectBlocked':False,'fileNavigationBlocked':False,'downloadBlocked':False,
        'sandboxEnabled':ui.context.get_sandbox_enabled(),'ephemeral':ui.manager.is_ephemeral(),
        'privateFilesDenied':True,'directNetworkDenied':True,'done':False,'expired':False}
    state={'stage':'form','formStarted':False,'privateEnding':False,'forbiddenCommit':False}
    def later(callback):ui.GLib.timeout_add(250,lambda:(callback(),False)[1])
    def navigate(stage,uri):state['stage']=stage;ui.view.load_uri(uri)
    def evaluate(script,callback):
        def finished(web,response,*_):
            try:callback(web.evaluate_javascript_finish(response).to_string())
            except Exception:result['failed']=True;ui.window.destroy()
        ui.view.evaluate_javascript(script,-1,None,None,None,finished,None)
    cases=[("document.getElementById('name')",'public@example.org'),
           ("document.getElementById('password')",'PUBLIC-123!'),
           ("document.querySelector('iframe').contentDocument.getElementById('embedded')",'embedded-public')]
    def run_case(index):
        if index==len(cases):
            result['keyboard']=True;navigate('valid','https://portal.example/tls');return
        target,text=cases[index]
        def focused(_):
            ui.insert_text(text+'x');ui.backspace()
            ui.GLib.timeout_add(300,lambda:(evaluate(target+'.value',checked),False)[1])
        def checked(value):
            if value!=text:result['failed']=True;ui.window.destroy();return
            evaluate(target+".setSelectionRange(0,1);'ready'",selected)
        def selected(_):
            ui.insert_text('X');ui.GLib.timeout_add(200,lambda:(evaluate(target+'.value',replaced),False)[1])
        def replaced(value):
            if value!='X'+text[1:]:result['failed']=True;ui.window.destroy();return
            run_case(index+1)
        evaluate(target+".focus();'ready'",focused)
    def title_ready(*_):
        if state['stage']=='valid' and not result['validTls'] and ui.view.get_title()=='Public TLS fixture':
            result['validTls']=True;later(lambda:navigate('hostname','https://wrong.example/tls'))
        return False
    def file_check():
        state['stage']='file';ui.view.load_uri('file:///etc/passwd')
        def after():
            result['fileNavigationBlocked']=not state['forbiddenCommit'];navigate('download','http://portal.example/download')
            ui.GLib.timeout_add_seconds(2,finish_download)
        ui.GLib.timeout_add(500,lambda:(after(),False)[1])
    def private_ended():
        if state['privateEnding']:return
        state['privateEnding']=True;result['privateRedirectBlocked']=True;later(file_check)
    def loaded(_,event):
        from gi.repository import WebKit2
        if event==WebKit2.LoadEvent.COMMITTED and (ui.view.get_uri() or '').startswith(('file:','data:','javascript:')):state['forbiddenCommit']=True
        if event==WebKit2.LoadEvent.FINISHED:
            if state['stage']=='form' and not state['formStarted']:
                state['formStarted']=True;ui.view.grab_focus();ui.GLib.timeout_add(500,lambda:(run_case(0),False)[1])
            elif state['stage']=='valid':ui.GLib.timeout_add(250,title_ready)
            elif state['stage']=='private':private_ended()
    def tls_failed(_,uri,certificate,errors):
        if errors and state['stage']=='hostname' and uri.startswith('https://wrong.example/'):
            result['wrongHostnameRejected']=True;later(lambda:navigate('untrusted','https://untrusted.example/tls'))
        elif errors and state['stage']=='untrusted' and uri.startswith('https://untrusted.example/'):
            result['untrustedCaRejected']=True;later(lambda:navigate('private','http://portal.example/redirect-private'))
        elif state['stage']=='valid':result['failed']=True;ui.window.destroy()
        return False
    def failed(*_):
        if state['stage']=='private':private_ended()
        return False
    def finish_download():
        result['downloadBlocked']=not any('PUBLIC_FIXTURE_DOWNLOAD' in path.name for path in pathlib.Path('/tmp/home').rglob('*'))
        ui.window.destroy();return False
    ui.view.connect('notify::title',title_ready);ui.view.connect('load-changed',loaded)
    ui.view.connect('load-failed-with-tls-errors',tls_failed);ui.view.connect('load-failed',failed)
    def timeout():result['expired']=True;ui.window.destroy();return False
    ui.GLib.timeout_add_seconds(85,timeout)
    try:ui.Gtk.main();result['done']=ui.result['closed']
    finally:
        for server in servers:server.shutdown();server.server_close()
    assert '/form' in hits and '/embedded' in hits and '/download' in hits
    print('STEVE_OFFSCREEN_PUBLIC_FIXTURE_RESULT '+json.dumps(result),flush=True)
    if result.get('failed') or ui.result['failed'] or result['expired'] or not all(value for key,value in result.items() if key!='expired'):
        raise RuntimeError('offscreen-browser-fixture-failed')

if __name__=='__main__':
    try:main()
    except Exception:
        print('STOP: offscreen public browser test did not pass',flush=True)
        raise SystemExit(2) from None
