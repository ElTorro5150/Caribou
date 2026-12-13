"""Private synthetic records only; no provider requests or live settings."""
import datetime as dt
from dataclasses import asdict
import importlib.util,json,os,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock
from steve5150.weather import WeatherSettings,save_settings

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('weather_worker',ROOT/'scripts/refresh-steve-weather.py')
worker=importlib.util.module_from_spec(spec);spec.loader.exec_module(worker)

@unittest.skipUnless(hasattr(os,'O_DIRECTORY'),'Linux private weather worker')
class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.settings=self.root/'weather_settings.json'
        self.cache=self.root/'weather_cache.json';self.database=self.root/'app.sqlite3'
        sqlite3.connect(self.database).close()
        self.now=dt.datetime(2026,11,20,tzinfo=dt.timezone.utc)
        self.location={'id':123,'label':'Synthetic 90210','latitude':34.0736,'longitude':-118.4004,'timezone':'America/Los_Angeles','country':'US'}
        save_settings(self.settings,WeatherSettings(enabled=True,location=self.location))
        self.calls=[]
    def cached(self,path=None,age=0,location=None):
        loc=location or self.location
        data={'latitude':loc['latitude'],'longitude':loc['longitude'],'temperatureF':72,'fetchedAt':(self.now-dt.timedelta(seconds=age)).isoformat()}
        p=path or self.cache;p.write_text(json.dumps(data));p.chmod(0o600)
    def fetch(self,path,settings):
        self.calls.append(settings)
        # A slow provider must not hold the application database write lock.
        with sqlite3.connect(self.database,timeout=0) as db:db.execute('BEGIN IMMEDIATE')
        self.cached(path,location=settings.location)
    def run_worker(self,fetch=None):return worker.run(self.settings,self.cache,self.database,fetch=fetch or self.fetch,now=self.now)
    def test_missing_cache_uses_users_selected_location(self):
        before=self.settings.read_bytes()
        self.assertEqual(self.run_worker(),'refreshed');self.assertEqual(self.calls[0].location,self.location)
        self.assertEqual(self.settings.read_bytes(),before)
        self.assertEqual(json.loads(self.cache.read_text())['latitude'],self.location['latitude'])
    def test_current_cache_skips_provider(self):
        self.cached();self.assertEqual(self.run_worker(),'current');self.assertEqual(self.calls,[])
    def test_stale_cache_refreshes(self):
        self.cached(age=601);self.assertEqual(self.run_worker(),'refreshed');self.assertEqual(len(self.calls),1)
    def test_wrong_location_refreshes_even_if_recent(self):
        self.cached(location={**self.location,'latitude':0});self.assertEqual(self.run_worker(),'refreshed')
    def test_disabled_skips_provider_and_keeps_cache(self):
        self.cached();before=self.cache.read_bytes();save_settings(self.settings,WeatherSettings(enabled=False,location=self.location))
        self.assertEqual(self.run_worker(),'disabled');self.assertEqual(self.calls,[]);self.assertEqual(self.cache.read_bytes(),before)
    def test_no_settings_does_not_create_defaults(self):
        self.settings.unlink();self.assertEqual(self.run_worker(),'not-configured');self.assertFalse(self.cache.exists())
    def test_provider_failure_keeps_previous_weather(self):
        self.cached(age=601);before=self.cache.read_bytes()
        with self.assertRaises(OSError):self.run_worker(Mock(side_effect=OSError('synthetic provider unavailable')))
        self.assertEqual(self.cache.read_bytes(),before);self.assertEqual(list(self.root.glob('.weather-refresh-*')),[])
    def test_new_owner_location_wins_during_provider_wait(self):
        self.cached(age=601);before=self.cache.read_bytes()
        def fetch(path,settings):
            self.fetch(path,settings)
            save_settings(self.settings,WeatherSettings(enabled=True,location={**self.location,'id':456,'latitude':40}))
        self.assertEqual(self.run_worker(fetch),'settings-changed');self.assertEqual(self.cache.read_bytes(),before)
        self.assertEqual(json.loads(self.settings.read_text())['location']['id'],456)
    def test_missing_database_is_not_created(self):
        self.database.unlink()
        def fetch(path,settings):self.cached(path)
        with self.assertRaises(sqlite3.OperationalError):self.run_worker(fetch)
        self.assertFalse(self.database.exists());self.assertFalse(self.cache.exists())
    def test_symlinked_settings_refused(self):
        target=self.settings.with_suffix('.original');self.settings.rename(target);self.settings.symlink_to(target)
        with self.assertRaises(OSError):self.run_worker()

class UnitTests(unittest.TestCase):
    def test_worker_follows_app_lifecycle_and_cannot_access_photos_or_keys(self):
        service=(ROOT/'deploy/steve5150/steve-weather-refresh.service').read_text()
        timer=(ROOT/'deploy/steve5150/steve-weather-refresh.timer').read_text()
        app=(ROOT/'deploy/steve5150/steve5150-app.service').read_text()
        self.assertIn('User=sonic',service);self.assertIn('CapabilityBoundingSet=\n',service)
        self.assertIn('PartOf=steve5150-app.service',service);self.assertIn('PartOf=steve5150-app.service',timer)
        self.assertIn('InaccessiblePaths=',service);self.assertIn('/srv/assets',service)
        self.assertIn('TimeoutStartSec=90',service);self.assertIn('OnUnitInactiveSec=2min',timer)
        self.assertIn('steve-weather-refresh.timer',app)

if __name__=='__main__':unittest.main()
