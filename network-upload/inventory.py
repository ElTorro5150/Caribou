"""Exact public-source inventory; never reads installed owner state."""
from pathlib import Path
MODULES=('model.py','manager.py','session_manager.py','session_lifecycle.py',
         'probe.py','worker.py','client.py','connection_card.py','ui.py',
         'vendor/__init__.py','vendor/qrcodegen.py','vendor/PROVENANCE.json')
def source_map():
    result={'usr/local/libexec/steve-upload-wifi/'+name:'network-upload/'+name for name in MODULES}
    for name in ('steve-upload-wifi.socket','steve-upload-wifi.service'):
        result['etc/systemd/system/'+name]='network-upload/'+name
    result['etc/systemd/system/steve-network-reset.service.d/upload-wifi.conf']='network-upload/network-reset-upload.conf'
    return result
def files(repo):return {name:(Path(repo)/source).read_bytes() for name,source in source_map().items()}
