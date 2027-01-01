"""PC-only advisory watch. All external requests are fixed public feeds.
No image bytes, inventories, credentials or installation identifiers are sent.
"""
import concurrent.futures
import hashlib
import json
import os
import re
import runpy
import tempfile
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import runtime_upstream
import private_components
from inventory import require, HERE

MAX_AGE = timedelta(hours=26)
ROOT = HERE.parents[6]
DEBIAN = 'https://security-tracker.debian.org/tracker/source-package/'
SOURCES = {
    'node': 'https://nodejs.org/dist/index.json',
    'nodelts': 'https://raw.githubusercontent.com/nodejs/Release/main/schedule.json',
    'nodev': 'https://raw.githubusercontent.com/nodejs/security-wg/main/vuln/core/index.json',
    'openssl': 'https://openssl-library.org/news/vulnerabilities-3.5/',
    'sslrepo': 'https://api.github.com/repos/openssl/openssl/releases?per_page=50',
    'heifrelease': 'https://api.github.com/repos/strukturag/libheif/releases/latest',
    'matterrelease': 'https://registry.npmjs.org/@matter%2fmain/latest',
    'heif': 'https://api.github.com/repos/strukturag/libheif/security-advisories',
    'matter': 'https://api.github.com/repos/matter-js/matter.js/security-advisories',
    'sqlite3': DEBIAN+'sqlite3', 'openssh': DEBIAN+'openssh',
    'libheif': DEBIAN+'libheif', 'libde265': DEBIAN+'libde265', 'libwebp': DEBIAN+'libwebp',
}
PACKAGES = {'libheif': ('libheif1','libheif-examples','libheif-plugin-libde265'),
            'libde265': ('libde265-0',), 'libwebp': ('libwebp7','libwebpmux3','libsharpyuv0')}
MATT = '0.18.1'
PIN = json.loads((HERE/'matter-manifests.json').read_bytes())
require(set(PIN)=={'general','main','model','node','nodejs','protocol','types'}, 'Incomplete Matter inventory')

PIN12=json.loads((HERE/'matter-0182.json').read_bytes())
require(set(PIN12)==set(PIN), 'Missing Matter.js 0.18.2 component')
VERSIONS={r:'0.18.2' for r in private_components.MATTER_PROFILES}

def utc():
    return datetime.now(timezone.utc)

def checksum(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,allow_nan=False).encode()).hexdigest()

def save(path, obj):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w',encoding='utf8') as f:
        json.dump(obj,f,indent=2,allow_nan=False)
        f.write('\n')
    Path(f.name).replace(path)

def protected(data):
    return {'payload': data, 'sha256': checksum(data)}

def recover(item):
    require(item['sha256']==checksum(item['payload']), 'Corrupt runtime evidence')
    return item['payload']

def runtime_policy():
    op=private_components.POLICY
    return checksum([hashlib.sha256(p.read_bytes()).hexdigest() for p in (
        HERE/'private_components.py',HERE/'runtime_upstream.py',ROOT/'source/build/fetch-upstream.py',HERE/'matter-manifests.json',HERE/'runtime_watch.py',
        HERE/'matter-0182.json',private_components.POLICY12/'heif_security.py',private_components.POLICY12/'heif-components.json',op/'verify-beta-image.py',op/'heif_security.py',op/'heif-components.json')])

def check_matter(fs, *, expected_release=private_components.RELEASE12):
    base=private_components.MATTER+'/'
    releases=[r for r in VERSIONS if base+r+'/node' in fs.paths]
    require(len(releases)==1, 'Unexpected Matter runtime layout')
    release=releases[0]
    require(release == expected_release, 'Unexpected Matter profile')
    prefix=base+release+'/node_modules/@matter/'
    trusted=PIN12
    for path,digest in [('package.json',private_components.MATTER_PACKAGE),('package-lock.json',private_components.MATTER_LOCK)]:
        require(hashlib.sha256(fs.content(base+release+'/'+path)).hexdigest()==digest,'Unreviewed Matter '+path)
    found={k[len(prefix):].split('/')[0] for k in fs.paths
           if k.startswith(prefix) and k.endswith('/package.json') and k[len(prefix):].count('/')==1}
    require(found==set(PIN), 'Unexpected Matter.js package list. Review the bundled installation.')
    for name,pin in trusted.items():
        content=fs.content(prefix+name+'/package.json')
        pkg=json.loads(content)
        require(hashlib.sha256(content).hexdigest()==pin and pkg['version']==VERSIONS[release] and
                pkg['name']=='@matter/'+name, 'Changed Matter.js package '+name)
    return VERSIONS[release]

def inspect(digest, image, folder, *, expected_release=private_components.RELEASE12):
    require(expected_release in VERSIONS,'Unknown Matter profile')
    path=folder/'runtime-inventory.json'
    if image is not None:
        image=Path(image)
        require(image.is_absolute() and image.resolve()==image and image.is_relative_to(ROOT) and
                image.suffix.lower()=='.img','Use an unredirected factory image inside work-01')
        components=private_components.inspect_image(image,digest,expected_release=expected_release,
            additional_check=lambda fs:check_matter(fs,expected_release=expected_release))
        save(path,protected({'policy':runtime_policy(),'components':components,'checked_utc':utc().isoformat()}))
    else:
        require(path.is_file(),'Run Watch-Candidate with the exact disk image for an initial private runtime inventory.')
    verified=recover(json.loads(path.read_bytes()))
    require(verified['policy']==runtime_policy(),'Changed private component policy. Recheck the whole image.')
    c=verified['components']
    require(c['image_sha256']==digest and c['seed_sha256']==c['system_sha256'] and c['recovery_checked'] and
            c['matter_current']==expected_release and
            c['matter_baseline']==private_components.MATTER_PROFILES[expected_release] and
            c['files'][private_components.UNIT]==private_components.MATTER_PROFILES[expected_release]['unit'] and
            c['files'][f'{private_components.MATTER}/{expected_release}/node']==private_components.NODE_SHA256 and c['matter_version']==VERSIONS[c['matter_current']] and c['node_version']==private_components.NODE_VERSION and
            c['openssl_version']==private_components.OPENSSL_VERSION,'Mismatched private component receipt')
    return c

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('Changed runtime advisory endpoint')

def request(url):
    req=urllib.request.Request(url,headers={'User-Agent':'Caribou-source-monitor','Cache-Control':'no-cache'})
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect)
    with opener.open(req,timeout=25) as response:
        require(response.status==200 and response.geturl()==url,'Invalid runtime advisory response')
        require(abs(utc()-parsedate_to_datetime(response.headers['Date']))<timedelta(hours=1),
                'Clock or runtime advisory response date is invalid')
        raw=response.read(6_000_001)
        require(0<len(raw)<=6_000_000,'Invalid runtime feed size')
        return raw,'rel="next"' in response.headers.get('Link','')

def download(name):
    url=SOURCES[name]
    if name not in ('heif','matter'):
        return request(url)[0]
    rows=[]
    for page in range(1,11):
        data,more=request(url+'?per_page=100&page='+str(page))
        result=json.loads(data,object_pairs_hook=runtime_upstream.unique)
        require(isinstance(result,list) and len(result)<=100 and (result or page==1),
                'Missing or incomplete GitHub advisory page')
        rows.extend(result)
        if not more:
            return json.dumps(rows,ensure_ascii=True,allow_nan=False).encode()
    raise ValueError('Incomplete GitHub advisory history')

def fetch():
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        jobs={n:pool.submit(download,n) for n in SOURCES}
        out={}; errors=[]
        for n,job in jobs.items():
            try:
                out[n]=job.result()
            except Exception as exc:
                errors.append(n+' '+type(exc).__name__+' '+str(exc)[:95])
    require(not errors,'Failed runtime refresh. '+', '.join(errors))
    return out

def stable(value):
    require(isinstance(value,str) and re.fullmatch(r'v?\d+\.\d+\.\d+',value),
            'Review changed upstream version format')
    return tuple(map(int,value.lstrip('v').split('.')))

def advisory_set(data, current=None):
    records=json.loads(data,object_pairs_hook=runtime_upstream.unique)
    require(isinstance(records,list),'Invalid GitHub advisory history')
    history={};review=[]
    for item in records:
        ref=item['ghsa_id']
        require(re.fullmatch(r'GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}',ref) and ref not in history
                and item['state']=='published' and item['updated_at'],'Invalid or duplicate GitHub advisory')
        history[ref]=item['updated_at']
        if item.get('withdrawn_at'):
            continue
        versions=item.get('vulnerabilities')
        if current and versions:
            # No inference from a missing patched version, branch label, or ambiguous range.
            fixed=[str(v.get('patched_versions') or '').removeprefix('>= ') for v in versions]
            if all(re.fullmatch(r'v?\d+\.\d+\.\d+',v) and stable(v)<=current for v in fixed):
                continue
        review.append(ref)
    return dict(sorted(history.items())), sorted(review)


def summarize(feeds, components, today):
    require(set(feeds)==set(SOURCES),'Missing runtime source')
    result=runtime_upstream.summarize(feeds,components,today)
    reasons=result['reasons']
    installed=components['heif_packages']
    require(set(installed)=={n for group in PACKAGES.values() for n in group}
            and components['heif_version']==installed['libheif1'],'Unexpected private HEIF components')
    decoder={'packages':installed, 'sources':{}}
    upstream=runpy.run_path(str(ROOT/'source/build/fetch-upstream.py'))

    # Compare Debian source-level evidence separately from binary scanner matches.
    # A changed or truncated page cannot silently close a pending item.
    result['source_watch']={}
    for source,(versions,pin,total) in {'sqlite3': [{'trixie': '3.46.1-7+deb13u2'}, '48fd56578b2c3c622a71fb968dbb4adf31124e626ab6a04ce5f14a710820b516', 52], 'openssh': [{'trixie': '1:10.0p1-7+deb13u4', 'trixie (security)': '1:10.0p1-7+deb13u2'}, 'e2a21a7fd0efed7c1a810abaaeb084ab2812640f6ee4a65467041b7031f61c6b', 82]}.items():
        upstream['TRACKERS'][source]=DEBIAN+source
        info=upstream['debian'](feeds[source],source)
        rows=info['open_for_trixie']
        current={r['id']:r['status'] for r in rows}
        require(current and len(current)==len(rows),'Empty or duplicate source records for '+source)
        digest=hashlib.sha256(json.dumps(current,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        changed=info['versions']!=versions or digest!=pin or len(current)!=total
        result['source_watch'][source]={'versions':info['versions'],'issues':current,'changed':changed}
        if changed:
            reasons.append('Review changed Debian '+source+' list or package version. Recheck embedded copies separately.')
        reasons.append(f'Review {len(current)} Debian {source} source records. Installed features and delivered fixes need separate review.')
    for name,group in PACKAGES.items():
        upstream['TRACKERS'][name]=DEBIAN+name
        info=upstream['debian'](feeds[name],name)
        v=info['versions']
        reference=v.get('trixie (security)',v['trixie'])
        issues={x['id']:x['status'] for x in info['open_for_trixie']}
        decoder['sources'][name]={'reference':reference,'issues':issues}
        if any(installed[b]!=reference for b in group):
            reasons.append(f'Review private {name} against the Debian trixie reference {reference}.')
        if issues:
            reasons.append(f'Review open Debian {name} entries '+', '.join(sorted(issues))+'.')
    latest=runtime_upstream.parse(feeds,'heifrelease',dict)
    require(not latest['draft'] and not latest['prerelease'],'Unstable libheif release')
    version=stable(components['heif_version'].split('-')[0])
    decoder['upstream']=latest['tag_name']
    if stable(latest['tag_name'])>version:
        reasons.append('New upstream libheif version. Check Debian backports and refresh the private decoder.')
    history,review=advisory_set(feeds['heif'],version)
    require('GHSA-j87x-4gmq-cqfq' in history,'Unexpectedly incomplete libheif advisory history')
    # Preserve the upstream records. Use a manual disposition only for the
    # reviewed Debian build and the same advisory revision. Never create VEX.
    notes={}
    if installed['libheif1']=='1.23.7-2~deb13u1':
        cases={
            'GHSA-74mj-m37q-h3q9':('2026-10-26T11:56:06Z','Debian fixed this exact version',
                                   'https://security-tracker.debian.org/tracker/TEMP-0000000-0A1CC5'),
            'GHSA-5hqq-636x-r3cr':('2026-05-25T16:09:25Z','Listed in the upstream 1.22.1 security fixes',
                                   'https://github.com/strukturag/libheif/releases/tag/v1.22.1')}
        for key,(stamp,reason,url) in cases.items():
            if history.get(key)==stamp and key in review:
                notes[key]={'updated':stamp,'rationale':reason,'source':url}
                review.remove(key)
        if 'TEMP-0000000-153207' in decoder['sources']['libheif']['issues'] and 'GHSA-vr5j-9r89-725x' in review:
            notes['GHSA-vr5j-9r89-725x']={'tracked_as':'TEMP-0000000-153207',
                'source':'https://security-tracker.debian.org/tracker/TEMP-0000000-153207'}
            review.remove('GHSA-vr5j-9r89-725x')
    encoder='GHSA-wjj2-gjqj-5gr4'
    if (components.get('heif_enc_absent') and encoder in review and
        history.get(encoder)=='2026-03-27T14:40:33Z'):
        notes[encoder]={'rationale':'heif-enc TIFF input tool absent from active and recovery paths. Seed verified.',
                        'source':'https://github.com/strukturag/libheif/security/advisories/'+encoder}
        review.remove(encoder)
    decoder.update(history=history,review=review,evidence=notes)
    if review:
        reasons.append(f'Review {len(review)} libheif advisories with no confirmed upstream version cutoff for this build.')
    result['decoder']=decoder
    pkg=runtime_upstream.parse(feeds,'matterrelease',dict)
    require(pkg['name']=='@matter/main','Unexpected Matter.js release metadata')
    if stable(pkg['version'])>stable(components['matter_version']):
        reasons.append('Review newer Matter.js '+pkg['version']+' for the bundled bridge.')
    history,review=advisory_set(feeds['matter'])
    if review:
        reasons.append('Check Matter.js repository advisories against the installed bridge.')
    result['matter']={'installed':components['matter_version'],'latest':pkg['version'],
                      'history':history,'review':review}
    return result


def collect(components, refresh, path, snapshot=None):
    match={'policy':runtime_policy(),'sources':checksum(SOURCES),'inventory':checksum(components)}
    if refresh:
        started,feeds=(utc(),fetch()) if snapshot is None else snapshot
        summary=summarize(feeds,components,started.date())
        data={**match,'collected_utc':started.isoformat(),'summary':summary,
              'feed_sha256':{k:hashlib.sha256(v).hexdigest() for k,v in feeds.items()}}
    else:
        data=recover(json.loads(path.read_bytes()))
    require(all(data[k]==v for k,v in match.items()) and set(data['feed_sha256'])==set(SOURCES),
            'Runtime source, policy or inventory changed. Refresh required.')
    age=utc()-datetime.fromisoformat(data['collected_utc'])
    require(-timedelta(minutes=5)<=age<=MAX_AGE,'Stale runtime evidence. Run with -Refresh.')
    return data


def check(digest,image,refresh,folder,snapshot=None,*,expected_release=private_components.RELEASE12):
    require(re.fullmatch('[0-9a-f]{64}',digest),'Invalid runtime image identity')
    latest=folder/'runtime-latest.json'
    complete=folder/'runtime-last-complete.json'
    run={'started_utc':utc().isoformat(),'image_sha256':digest,'decision':'INCOMPLETE',
         'refresh':refresh,'whole_image_read':image is not None}
    save(latest,run)
    try:
        components=inspect(digest,image,folder,expected_release=expected_release)
        data=collect(components,refresh,folder/'runtime-feeds.json',snapshot)
        summary=data['summary']
        changes=[]
        if complete.exists():
            old=recover(json.loads(complete.read_bytes()))
            require(old['image_sha256']==digest,'Wrong previous runtime report')
            changes=[k for k in summary if summary[k]!=old['summary'].get(k)]
            for component in ('decoder','matter'):
                require(set(old['summary'][component]['history'])<=set(summary[component]['history']),
                        'Advisory history lost records. Review '+component+' source before continuing.')
        run.update(collected_utc=data['collected_utc'],summary=summary,changes=changes,
                   completed_utc=utc().isoformat(),decision='HOLD' if summary['reasons'] else 'NO_AUTOMATIC_HOLDS')
        if refresh:
            save(folder/'runtime-feeds.json',protected(data))
        save(complete,protected(run))
        save(latest,run)
        return summary
    except Exception as exc:
        run.update(decision='INCOMPLETE',error=ascii(str(exc))[:420])
        save(latest,run)
        raise


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image',type=Path)
    parser.add_argument('--image-sha256',required=True)
    parser.add_argument('--refresh',action='store_true')
    args=parser.parse_args()
    digest=args.image_sha256.lower()
    require(re.fullmatch('[0-9a-f]{64}',digest),'Invalid image SHA-256')
    folder=HERE/'reports'/digest
    require(folder.resolve()==folder,'Redirected report folder')
    folder.mkdir(parents=True,exist_ok=True)
    try:
        status=check(digest,args.image,args.refresh,folder)
    except Exception as exc:
        print('INCOMPLETE',digest,ascii(str(exc))[:420])
        raise SystemExit(2)
    print('HOLD' if status['reasons'] else 'NO_AUTOMATIC_HOLDS',digest)
    for reason in status['reasons']:
        print(' ',reason)
    raise SystemExit(int(bool(status['reasons'])))
