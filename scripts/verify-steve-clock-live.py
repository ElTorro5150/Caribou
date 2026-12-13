"""Temporary live rendering checks; always restore preferences and photo interval."""
import io,json,time,sys,hashlib,urllib.request,urllib.parse
from pathlib import Path
from dataclasses import replace
from PIL import Image,ImageChops
sys.path.insert(0,'/srv/frameos/steve5150/app')
from steve5150 import weather,frameos_control
SETTINGS=Path('/srv/frameos/state/steve5150/app/weather_settings.json');FRAME=Path('/srv/frameos/current/frame.json')
OUT=Path('/mnt/frameos/experiments/clock-live-verification');OUT.mkdir(mode=0o700,exist_ok=True)
original=SETTINGS.read_bytes() if SETTINGS.exists() else None;preferences=weather.load_settings(SETTINGS)
status=frameos_control.get_frameos_status(FRAME);assert status['sceneId']==frameos_control.SLIDESHOW_ID
interval=status['slideshowInterval'];key=frameos_control._access_key(FRAME)
def render(cycle=300):
 frameos_control._json_request('http://127.0.0.1:8787',key,'/event/setCurrentScene',payload={'sceneId':frameos_control.SLIDESHOW_ID,'state':{'cycleSeconds':cycle,'refreshInterval':cycle,'navCommand':'hold'}})
 time.sleep(1)
def image():
 with urllib.request.urlopen('http://127.0.0.1:8787/image?k='+urllib.parse.quote(key),timeout=5) as r:body=r.read()
 return Image.open(io.BytesIO(body)).convert('RGB'),body
try:
 probe=replace(preferences,clockEnabled=True,clockFormat='12',clockCorner='upper-left',combineWidgets=False)
 weather.save_settings(SETTINGS,probe);render();before,png=image();(OUT/'clock-separate.png').write_bytes(png)
 with urllib.request.urlopen('http://127.0.0.1:5151/internal/weather',timeout=5) as r:p=json.load(r)
 assert p['clock']['enabled'] and p['clock']['format']=='12'
 old_text=p['clock']['text'];deadline=time.monotonic()+p['clock']['nextTickSeconds']+8
 print('Clock visible; waiting for the next minute while retaining the current photo',flush=True)
 while time.monotonic()<deadline:
  time.sleep(1)
  after,png=image()
  if ImageChops.difference(before.crop((18,18,228,86)),after.crop((18,18,228,86))).getbbox():break
 else:raise RuntimeError('Clock did not refresh at the minute boundary')
 assert ImageChops.difference(before.crop((0,100,1024,600)),after.crop((0,100,1024,600))).getbbox() is None,'Photo changed during clock-only tick'
 print('PASS: live minute tick changed clock pixels while photo pixels remained identical',flush=True)
 probe=replace(probe,clockFormat='24',combineWidgets=True);weather.save_settings(SETTINGS,probe);render();combined,png=image();(OUT/'clock-combined.png').write_bytes(png)
 with urllib.request.urlopen('http://127.0.0.1:5151/internal/weather',timeout=5) as r:p=json.load(r)
 assert p['clock']['format']=='24' and p['clock']['combined']
 print('PASS: live 24-hour combined widget rendered; source='+p.get('sourceLabel',''),flush=True)
finally:
 if original is None:SETTINGS.unlink(missing_ok=True)
 else:weather._atomic_json(SETTINGS,json.loads(original))
 render(interval)
 print('PASS: original widget preferences and slideshow interval restored',flush=True)
