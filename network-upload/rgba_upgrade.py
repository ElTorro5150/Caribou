"""Exact upload-dialog layout/polling upgrade; no network or service operation."""
import os,sys
from pathlib import Path
import installer as files
PAYLOAD={}
PINS={}
TARGET='/usr/local/libexec/steve-upload-wifi/ui.py'
RETAIN=Path('/var/lib/steve-upload-layout-fix-v1')
def recover():
    if not RETAIN.exists():return
    transaction=files.Transaction(PAYLOAD,PINS,RETAIN);transaction.load()
    if transaction.journal['complete']:return
    if not transaction.rollback():raise ValueError('changed-ui-retained-for-review')
def install():
    if os.geteuid()!=0 or set(PAYLOAD)!={TARGET} or set(PINS)!={TARGET}:raise ValueError('exact-dialog-upgrade-required')
    if files.state('steve-wifi-session.service') not in ('inactive','failed'):raise ValueError('close-wifi-panel-first')
    if files.state('frameos.service')!='active':raise ValueError('working-slideshow-required')
    transaction=files.Transaction(PAYLOAD,PINS,RETAIN)
    try:
        transaction.install();transaction.journal['complete']=True;transaction.save()
        print('PASS: steady upload buttons and complete page header installed; original UI retained; no network or service operation')
    except BaseException:
        if RETAIN.exists():recover()
        raise
def main():
    if os.geteuid()!=0 or len(sys.argv)!=2 or sys.argv[1] not in ('install','recover'):raise ValueError('fixed-maintenance-action-required')
    if sys.argv[1]=='recover':recover()
    else:install()
if __name__=='__main__':main()
