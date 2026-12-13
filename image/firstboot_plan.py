"""Construct and commit fresh per-frame files; no services/network activation.

The image assembler must prepare parent directories and keep all access masked.
This library is not yet a complete provisioning entry point or installed service.
"""
import base64
import json
from pathlib import Path
import secrets
import time
import uuid
from bootstrap_config import parse, keyfile
from firstboot_files import Files, apply, record

def prepare(root, raw, profile_path=None, fault=None, identity_files=None, recovery_files=None):
    setup = parse(raw)
    tree = Files(root)
    try:
        prior = tree.read('var/lib/steve-firstboot/transaction.json')
        if prior is not None:
            # Reuse durable identity material rather than regenerating on retry.
            return apply(root, raw, {}, fault)
        shadow = tree.read('etc/shadow')
        if shadow is None or shadow['uid'] != 0 or shadow['mode'] != 0o640:
            raise ValueError('fresh-shadow-metadata-required')
        rows = base64.b64decode(shadow['data']).decode().splitlines()
    finally:
        tree.close()
    count = 0
    for index, row in enumerate(rows):
        fields = row.split(':')
        if fields[0] != 'sonic': continue
        if len(fields) != 9 or fields[1] != '!':
            raise ValueError('fresh-locked-account-required')
        fields[1] = setup.admin_password_hash
        fields[2] = str(max(1, int(time.time()//86400)))
        rows[index] = ':'.join(fields)
        count += 1
    if count != 1:
        raise ValueError('single-sonic-account-required')
    profile = Path(profile_path) if profile_path else Path(__file__).with_name('frameos-build-profile.json')
    frame = json.loads(profile.read_text())
    frame.update({'frameHost':setup.hostname+'.local', 'bindHost':'127.0.0.1',
                  'frameAccess':'private', 'frameAccessKey':secrets.token_urlsafe(32),
                  'frameAdminAuth':{'enabled':False}, 'serverSendLogs':False})
    origin = 'https://'+setup.hostname+'.local:5150'
    environment = (
        'STEVE5150_DB=/srv/frameos/state/steve5150/app/steve5150.sqlite3\n'
        'STEVE5150_ASSETS=/srv/assets\n'
        'STEVE5150_STAGING=/srv/frameos/state/steve5150/staging\n'
        'STEVE5150_FRAMEOS_FRAME_JSON=/srv/frameos/state/frameos/frame.json\n'
        'STEVE5150_FRAMEOS_BASE_URL=http://127.0.0.1:8787\n'
        'STEVE5150_RP_ID='+setup.hostname+'.local\n'
        'STEVE5150_ORIGIN='+origin+'\n'
        'STEVE5150_RP_NAME=Family Frame\n')
    caddy = ('{\n admin off\n skip_install_trust\n auto_https disable_redirects\n}\n'
             +setup.hostname+'.local:5150 {\n tls internal\n encode zstd gzip\n'
             ' header X-Content-Type-Options nosniff\n header X-Frame-Options DENY\n'
             ' header Referrer-Policy no-referrer\n reverse_proxy 127.0.0.1:5151\n}\n')
    plan = {
        'etc/hostname':record((setup.hostname+'\n').encode(),mode=0o644),
        'etc/hosts':record(('127.0.0.1 localhost\n127.0.1.1 '+setup.hostname+'.local '+setup.hostname+'\n::1 localhost ip6-localhost ip6-loopback\n').encode(),mode=0o644),
        'etc/shadow':record(('\n'.join(rows)+'\n').encode(),mode=0o640,gid=shadow['gid']),
        'etc/NetworkManager/system-connections/steve-owner.nmconnection':record(keyfile(setup,str(uuid.uuid4())).encode()),
        'home/sonic/.ssh/authorized_keys':record((setup.ssh_public_key+'\n').encode(),uid=1000,gid=1000),
        'srv/frameos/state/frameos/frame.json':record((json.dumps(frame,indent=2)+'\n').encode(),uid=1000,gid=1000),
        'srv/frameos/steve5150/config.env':record(environment.encode(),uid=1000,gid=1000),
        'srv/frameos/steve5150/Caddyfile':record(caddy.encode(),mode=0o644),
    }
    if identity_files is not None:
        if set(identity_files) != {'etc/ssh/ssh_host_ed25519_key','etc/ssh/ssh_host_ed25519_key.pub'}:
            raise ValueError('invalid-host-identity-plan')
        plan.update(identity_files)
    if recovery_files is not None:
        from identity_recovery import CA_BASE, DB_PATH, PENDING
        allowed = {CA_BASE+name for name in ('root.crt','root.key','intermediate.crt','intermediate.key')} | {DB_PATH,PENDING}
        if setup.identity_recovery is None or set(recovery_files) != allowed:
            raise ValueError('invalid-recovered-identity-plan')
        plan.update(recovery_files)
    template=profile.with_name('scenes-template.json')
    if template.exists():
        raw_template=template.read_bytes()
        if len(raw_template)>262144:raise ValueError('scene-template-too-large')
        scenes=json.loads(raw_template.decode().replace('@@STEVE_ORIGIN@@',origin))
        if not isinstance(scenes,list) or len(scenes)!=9 or len({s['id'] for s in scenes})!=9:
            raise ValueError('invalid-clean-scenes')
        plan['srv/frameos/releases/source-d553cc9a/scenes.json']=record((json.dumps(scenes,separators=(',',':'))+'\n').encode(),uid=1000,gid=1000)
        # Startup selection is compiled into scenes/scenes.nim. The runtime's
        # FrameConfig does not consume a frame.json defaultSceneId field.
        plan['srv/frameos/state/frameos/frame.json']=record((json.dumps(frame,indent=2)+'\n').encode(),uid=1000,gid=1000)
    if profile.with_name('current-features.json').exists():
        # Bind future baseline admission to the original provisioned profile.
        # This record is private and replayed with the same transaction/UUID.
        import configparser
        import hashlib
        profile_bytes = base64.b64decode(plan['etc/NetworkManager/system-connections/steve-owner.nmconnection']['data'])
        parsed = configparser.ConfigParser(interpolation=None)
        parsed.read_string(profile_bytes.decode('utf-8'))
        enrollment = {'schema': 1, 'wifiUuid': parsed['connection']['uuid'],
                      'ownerProfileSha256': hashlib.sha256(profile_bytes).hexdigest()}
        plan['var/lib/steve-network-reset/enrollment.json'] = record((json.dumps(enrollment)+'\n').encode())
    return apply(root,raw,plan,fault)
