"""Validate a public signed-package decoder bundle for clean image assembly."""
import hashlib,io,json,zipfile
from pathlib import Path

def payload(source, archive):
    source=Path(source)
    spec=json.loads((source/'image/heif-components.json').read_bytes())
    return verified_payload(spec, archive)


def verified_payload(spec, archive):
    if hashlib.sha256(archive).hexdigest()!=spec['zipSha256']:
        raise ValueError('signed-public-heif-bundle-pin-required')
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        if len(z.namelist())!=len(spec['files']) or set(z.namelist())!=set(spec['files']):
            raise ValueError('exact-public-heif-inventory-required')
        result={}
        for name,expected in spec['files'].items():
            if name.startswith('/') or '..' in Path(name).parts:
                raise ValueError('unsafe-heif-bundle-path')
            data=z.read(name)
            if hashlib.sha256(data).hexdigest()!=expected:
                raise ValueError('public-heif-component-pin-required')
            result['srv/frameos/tools/heif-modern-v1/'+name]=data
    return result
