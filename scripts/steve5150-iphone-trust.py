#!/usr/bin/env python3
"""Export public CA-only iPhone profile and temporarily serve a fixed whitelist."""
import argparse
import hashlib
import html
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import plistlib
import pwd
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid

ROOT = Path('/srv/frameos/steve5150')
PUBLIC = ROOT / 'public-trust'
CA = Path('/srv/frameos/state/steve5150/caddy-data/caddy/pki/authorities/local/root.crt')
PINNED_PEM_SHA256 = '41994cc0f135d167f52aa1ac73dc6e5025dc9f9f4e630c7e9c59fbf923b5a409'


def profile(der):
    fingerprint = hashlib.sha256(der).hexdigest()
    payload = {
        'PayloadType': 'com.apple.security.root', 'PayloadVersion': 1,
        'PayloadIdentifier': 'local.steve5150.root-ca',
        'PayloadUUID': str(uuid.uuid5(uuid.NAMESPACE_URL, 'steve5150-root:' + fingerprint)).upper(),
        'PayloadDisplayName': 'Steve 5150 Root CA',
        'PayloadDescription': 'Public root certificate for Steve photo uploader HTTPS. No device management or other settings.',
        'PayloadCertificateFileName': 'Steve5150-Root-CA.cer', 'PayloadContent': der,
    }
    document = {
        'PayloadType': 'Configuration', 'PayloadVersion': 1,
        'PayloadIdentifier': 'local.steve5150.https-trust',
        'PayloadUUID': str(uuid.uuid5(uuid.NAMESPACE_URL, 'steve5150-profile:' + fingerprint)).upper(),
        'PayloadDisplayName': 'Steve 5150 HTTPS Trust',
        'PayloadOrganization': 'Steve Digital Picture Frame',
        'PayloadDescription': 'Installs Steve public root certificate only. Enable SSL trust separately after reviewing the certificate.',
        'PayloadRemovalDisallowed': False, 'PayloadContent': [payload],
    }
    return plistlib.dumps(document, fmt=plistlib.FMT_XML, sort_keys=False)


def prepare():
    assert pwd.getpwuid(os.getuid()).pw_name == 'sonic'
    os.umask(0o077)
    pem = CA.read_bytes()
    digest = hashlib.sha256(pem).hexdigest()
    assert digest == PINNED_PEM_SHA256 == json.loads((ROOT / 'STAGED.json').read_text())['ca_sha256']
    assert b'PRIVATE KEY' not in pem and pem.count(b'-----BEGIN CERTIFICATE-----') == 1
    subprocess.run(['openssl', 'verify', '-CAfile', str(CA), str(CA)], check=True)
    subprocess.run(['openssl', 'x509', '-in', str(CA), '-noout', '-checkend', '86400'], check=True)
    details = subprocess.check_output(['openssl', 'x509', '-in', str(CA), '-noout', '-subject', '-issuer', '-dates', '-fingerprint', '-sha256'], text=True)
    constraints = subprocess.check_output(['openssl', 'x509', '-in', str(CA), '-noout', '-ext', 'basicConstraints'], text=True)
    assert 'CA:TRUE' in constraints
    der = ssl.PEM_cert_to_DER_cert(pem.decode('ascii'))
    encoded = profile(der)
    parsed = plistlib.loads(encoded)
    assert len(parsed['PayloadContent']) == 1
    assert parsed['PayloadContent'][0]['PayloadType'] == 'com.apple.security.root'
    assert parsed['PayloadContent'][0]['PayloadContent'] == der
    assert parsed['PayloadRemovalDisallowed'] is False
    assert not PUBLIC.is_symlink()
    PUBLIC.mkdir(mode=0o700, exist_ok=True)
    PUBLIC.chmod(0o700)
    for name, data in (('Steve5150-Root-CA.cer', der), ('Steve5150-HTTPS.mobileconfig', encoded)):
        target = PUBLIC / name
        assert not target.is_symlink()
        target.write_bytes(data)
        target.chmod(0o600)
    report = {'pem_sha256': digest, 'certificate_der_sha256': hashlib.sha256(der).hexdigest(),
              'profile_sha256': hashlib.sha256(encoded).hexdigest(), 'certificate_details': details,
              'profile_payload_types': ['com.apple.security.root'], 'profile_signed': False}
    (PUBLIC / 'PUBLIC-TRUST.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2), flush=True)
    return report


def make_server(address, port, seconds):
    report = json.loads((PUBLIC / 'PUBLIC-TRUST.json').read_text())
    der = (PUBLIC / 'Steve5150-Root-CA.cer').read_bytes()
    encoded = (PUBLIC / 'Steve5150-HTTPS.mobileconfig').read_bytes()
    assert hashlib.sha256(der).hexdigest() == report['certificate_der_sha256']
    assert hashlib.sha256(encoded).hexdigest() == report['profile_sha256']
    assert hashlib.sha256(CA.read_bytes()).hexdigest() == PINNED_PEM_SHA256
    routes = {
        '/Steve5150-Root-CA.cer': (der, 'application/x-x509-ca-cert'),
        '/Steve5150-HTTPS.mobileconfig': (encoded, 'application/x-apple-aspen-config'),
        '/healthz': (json.dumps({'ok': True, 'certificate_der_sha256': report['certificate_der_sha256']}).encode(), 'application/json'),
    }
    fingerprint = ':'.join(report['certificate_der_sha256'][i:i+2].upper() for i in range(0, 64, 2))
    page = ('<!doctype html><html><meta name="viewport" content="width=device-width,initial-scale=1"><title>Steve HTTPS Setup</title>'
            '<body><h1>Steve HTTPS Setup</h1><p>This temporary page supplies one public root certificate.</p>'
            '<p><a href="/Steve5150-HTTPS.mobileconfig">Download Steve HTTPS Trust profile</a></p>'
            '<p>Profile name: <strong>Steve 5150 HTTPS Trust</strong>. Contains one certificate. It is unsigned and contains no device management.</p>'
            '<p>Certificate SHA-256 fingerprint:</p><pre>' + html.escape(fingerprint) + '</pre>'
            '<p>After installing the profile, enable its root under Settings → General → About → Certificate Trust Settings.</p>'
            '<p><a href="https://steve.local:5150">Test Steve Photo Uploader</a></p>'
            '<p>Once the uploader opens without a certificate warning, return here and close this download window.</p>'
            '<form method="post" action="/finish"><button type="submit">Close certificate download window</button></form></body></html>').encode()
    routes['/'] = (page, 'text/html; charset=utf-8')

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *args):
            pass

        def reply(self, code, body, content_type='text/plain; charset=utf-8'):
            self.send_response(code)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'none'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def do_GET(self):
            result = routes.get(self.path)
            if result is None:
                self.reply(404, b'Not found\n')
            else:
                self.reply(200, *result)

        do_HEAD = do_GET

        def do_POST(self):
            if self.path != '/finish' or self.headers.get('Origin') != 'http://steve.local:5152':
                self.reply(403, b'Forbidden\n')
                return
            self.reply(200, b'Certificate download window closed. Steve uploader stays running.\n')
            threading.Thread(target=self.server.shutdown, daemon=True).start()

    server = HTTPServer((address, port), Handler)
    server.timeout = 1
    timer = threading.Timer(seconds, server.shutdown)
    timer.daemon = True
    return server, timer


def self_test():
    server, timer = make_server('127.0.0.1', 0, 30)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f'http://127.0.0.1:{server.server_port}'
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        for route, filename in (('/Steve5150-Root-CA.cer', 'Steve5150-Root-CA.cer'), ('/Steve5150-HTTPS.mobileconfig', 'Steve5150-HTTPS.mobileconfig')):
            with opener.open(base + route, timeout=3) as response:
                assert response.read() == (PUBLIC / filename).read_bytes()
                assert response.headers['Cache-Control'] == 'no-store'
        for route in ('/root.key', '/root.crt', '/../../root.key', '/PUBLIC-TRUST.json', '/caddy-data/', '/?file=root.key'):
            try:
                opener.open(base + route, timeout=3)
                raise AssertionError(f'Unexpected route served: {route}')
            except urllib.error.HTTPError as error:
                assert error.code == 404
        try:
            opener.open(urllib.request.Request(base + '/finish', data=b'', method='POST'), timeout=3)
            raise AssertionError('Stop request accepted without same-origin header')
        except urllib.error.HTTPError as error:
            assert error.code == 403
        print('PASS: certificate-only profile, exact public-file whitelist and no private-key/directory access.', flush=True)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=('prepare', 'serve'))
    parser.add_argument('--seconds', type=int, default=1800)
    args = parser.parse_args()
    assert pwd.getpwuid(os.getuid()).pw_name == 'sonic'
    if args.mode == 'prepare':
        prepare()
        self_test()
        return
    assert 60 <= args.seconds <= 1800
    addresses = subprocess.check_output(['getent', 'ahostsv4', 'steve.local'], text=True).splitlines()
    address = addresses[0].split()[0]
    server, timer = make_server(address, 5152, args.seconds)
    timer.start()
    print(f'READY: http://steve.local:5152/; expires in {args.seconds} seconds', flush=True)
    try:
        server.serve_forever()
    finally:
        timer.cancel()
        server.server_close()
    print('CLOSED: temporary certificate download listener stopped.', flush=True)


if __name__ == '__main__':
    main()

