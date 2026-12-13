"""Deploy only clock/widget app files and scene actions; preserve photos and System UI."""
import importlib.util,json,hashlib,os,shutil,signal,sys,time,fcntl
from pathlib import Path
REPO=Path(__file__).resolve().parents[1]
def module(name,path):
 spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
web=module('web_deploy',REPO/'scripts/deploy-steve-ssmp.py')
slide=module('slide_deploy',REPO/'scripts/deploy-steve-swipe-slideshow.py')
GUARDS={'app.py': '7f46c00c7fd6dc3e4cb7bc4ebbf1216da3c719ed1f543b0b22545b61313d79d6', 'weather.py': 'b2b3dd752e9026721d715055f44ba65792c9f10fc1ceb5496182cdaf9309e7ca', 'frameos_control.py': '6e602e2f6aaac9652be2ad5d1a77bdccb356ece8d1720d25285f12419e46fe71', 'templates/index.html': '4bbbc7ae2ee8617906d0cb921e9c478fadee9fbc31627ad76840598a6ca1350d', 'static/steve5150.js': 'dec403b079841eadaffc07f26c8cb8d8a18292f6dc8a23606f3bfc8fc4454ea7'}
with open('/srv/frameos/.steve-clock-widgets.lock','a') as lock:
 fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 live=web.LIVE
 for name,expected in GUARDS.items():
  if web.sha(live/name)!=expected:raise RuntimeError('Live app baseline differs: '+name)
 if __import__('subprocess').run(['systemctl','is-active','--quiet','steve-wifi-session.service']).returncode==0:raise RuntimeError('Close Wi-Fi first')
 release=Path('/srv/frameos/current').resolve(strict=True);path=release/'scenes.json'
 scenes=json.loads(path.read_text(encoding='utf-8'));scene=next(s for s in scenes if s['id']==slide.SLIDESHOW_ID)
 keys=['steveSwipeSlideshow','steveWeatherOverlay','steveWeatherRefresh']
 if hashlib.sha256(json.dumps({k:scene['apps'][k] for k in keys},sort_keys=True).encode()).hexdigest()!='056b80611013842b6bb81ae24e3810ec1bafbd6a42279c8559b22d852358de59':raise RuntimeError('Live widget actions differ; preserve them')
 if slide.states(release/'frame.json').get('sceneId')!=slide.SLIDESHOW_ID:raise RuntimeError('Slideshow must be active')
 before=web.photo_hash();master=web.master_pid();children=web.child_pids(master)
 backup=Path('/srv/frameos/steve5150/reviewed')/('clock-widgets-backup-'+str(time.time_ns()));backup.mkdir(mode=0o700)
 saved={}
 for name in GUARDS:
  target=live/name;old=backup/name;old.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,old);old.chmod(0o600);saved[target]=old
 previous=backup/'scenes.json';shutil.copy2(path,previous);previous.chmod(0o600)
 candidate=json.loads((REPO/'scenes/steve-local-swipe.json').read_text(encoding='utf-8'))[0]
 try:
  for name in GUARDS:web.atomic_copy(REPO/'steve5150'/name,live/name)
  os.kill(master,signal.SIGHUP);web.wait_for_reload(master,children);web.verify_http()
  for key in keys:scene['apps'][key]=candidate['apps'][key]
  for field in candidate['fields']:
   if field['name'] in ('photoDueAt','photoCycleSeconds','weatherBounds'):
    if any(f['name']==field['name'] for f in scene['fields']):raise RuntimeError('Unexpected widget timing field')
    scene['fields'].append(field)
  live_hit=next(n for n in scene['nodes'] if n['id']=='weather-hit');new_hit=next(n for n in candidate['nodes'] if n['id']=='weather-hit');live_hit['data']['codeJS']=new_hit['data']['codeJS']
  temp=path.with_name('scenes.clock-widgets-new');temp.write_text(json.dumps(scenes,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');temp.chmod(0o644);os.replace(temp,path)
  slide.restart_frameos(release/'frameos');healthy=slide.wait_for_swipe_scene(release/'frame.json');slide.verify_swipe_round_trip(release/'frame.json',healthy)
  if web.photo_hash()!=before:raise RuntimeError('Photo library changed')
  print('PASS: clock widgets deployed; authenticated APIs, protected photos and swipe round trip verified')
  print('Rollback snapshot: '+str(backup))
 except Exception:
  web.restore(master,saved);slide.atomic_replace(previous,path);slide.restart_frameos(release/'frameos');raise
