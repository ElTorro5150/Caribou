"""Exact two-file native QR screen upgrade; never changes network or services."""
import json,os,sys
from pathlib import Path
import installer as files
PAYLOAD={}
PINS={}
RETAIN=Path('/var/lib/steve-upload-wifi-ui-fix-v1')
EXPECTED={
 '/usr/local/libexec/steve-upload-wifi/connection_card.py',
 '/usr/local/libexec/steve-upload-wifi/ui.py'}

def recover():
    if not RETAIN.exists():return
    transaction=files.Transaction(PAYLOAD,PINS,RETAIN);transaction.load()
    if transaction.journal['complete']:return
    if not transaction.rollback():raise ValueError('changed-ui-file-retained-for-review')

def install():
    if os.geteuid()!=0 or set(PAYLOAD)!=EXPECTED or set(PINS)!=EXPECTED:
        raise ValueError('exact-owner-ui-upgrade-required')
    if files.state('steve-wifi-session.service') not in ('inactive','failed'):
        raise ValueError('close-wifi-panel-return-to-photos-first')
    if files.state('frameos.service')!='active':raise ValueError('working-slideshow-required')
    transaction=files.Transaction(PAYLOAD,PINS,RETAIN)
    try:
        transaction.install()
        transaction.journal['complete']=True;transaction.save()
        print('PASS: QR joining screen updated; password text removed; no network or service changes')
    except BaseException:
        if RETAIN.exists():recover()
        raise

def main():
    if os.geteuid()!=0 or len(sys.argv)!=2 or sys.argv[1] not in ('install','recover'):raise ValueError('fixed-owner-action-required')
    if sys.argv[1]=='recover':recover()
    else:install()
if __name__=='__main__':
    try:main()
    except BaseException:raise SystemExit(1) from None
