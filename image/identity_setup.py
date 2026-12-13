"""Prepare a NEW private owner folder; never discover or modify a setup USB.

The owner copies its two prepared files onto setup media separately. Existing
setup input and retained export are read-only inputs to this portable helper.
"""
import argparse
import json
import os
from pathlib import Path
import stat

from bootstrap_config import MAX_INPUT_BYTES, parse, unique_object
from identity_recovery import MAX_BUNDLE, inspect_bundle, selection


def prepare(setup_raw, bundle_raw, selection_raw):
    setup = parse(setup_raw)
    if setup.identity_recovery is not None:
        raise ValueError('existing-recovery-selection-refused')
    if not isinstance(selection_raw,bytes) or len(selection_raw)>8192:
        raise ValueError('invalid-recovery-selection-file')
    chosen = json.loads(selection_raw.decode('utf-8'),object_pairs_hook=unique_object)
    if not isinstance(chosen,dict) or set(chosen)!={'identityRecovery'}:
        raise ValueError('invalid-recovery-selection-file')
    selected = selection(chosen['identityRecovery'])
    inspect_bundle(bundle_raw,selected,setup.hostname)
    value = json.loads(setup_raw.decode('utf-8'),object_pairs_hook=unique_object)
    value['identityRecovery'] = selected
    updated = (json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode()
    parse(updated)
    return {'steve-setup.json':updated,'steve-identity-v1.json':bundle_raw}


def read_input(path, limit):
    flags = os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)|getattr(os,'O_BINARY',0)
    fd = os.open(path,flags)
    with os.fdopen(fd,'rb') as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or not 1<=before.st_size<=limit:
            raise ValueError('bounded-regular-private-input-required')
        value = stream.read(limit+1)
        after = os.fstat(stream.fileno())
        stable = lambda i:(i.st_dev,i.st_ino,i.st_size,i.st_mtime_ns,i.st_ctime_ns)
        if len(value)>limit or stable(before)!=stable(after):
            raise ValueError('private-input-changed')
        return value


def write_new(directory, files):
    if set(files)!={'steve-setup.json','steve-identity-v1.json'}:
        raise ValueError('fixed-private-setup-inventory-required')
    path = Path(directory)
    if not path.is_absolute() or path.exists() or path.is_symlink():
        raise ValueError('new-absolute-private-output-required')
    # The caller chooses an owner-private location, outside source/release and
    # cloud-sync folders. mkdir and file creation both refuse existing names.
    path.mkdir(mode=0o700)
    for name,value in files.items():
        out = os.open(path/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_BINARY',0),0o600)
        with os.fdopen(out,'wb') as stream:
            stream.write(value);stream.flush();os.fsync(stream.fileno())
        if read_input(path/name,max(MAX_INPUT_BYTES,MAX_BUNDLE))!=value:
            raise ValueError('prepared-private-file-readback-failed')
    # Partial output is retained on failure for review, never deleted/reused.


def main():
    parser = argparse.ArgumentParser(description='Prepare private identity-preserving setup files in a new owner folder; never upload these files.')
    parser.add_argument('--setup-file',required=True)
    parser.add_argument('--identity-bundle',required=True)
    parser.add_argument('--identity-selection',required=True)
    parser.add_argument('--new-private-directory',required=True)
    args = parser.parse_args()
    files = prepare(read_input(args.setup_file,MAX_INPUT_BYTES),read_input(args.identity_bundle,MAX_BUNDLE),read_input(args.identity_selection,8192))
    write_new(args.new_private_directory,files)
    print('PASS: new private setup files prepared and read back; original setup/export and USB unchanged')
    print('These files contain private keys and Wi-Fi setup secrets. Keep them outside GitHub and cloud-sync folders.')
    print('First boot will also verify the actual key pairs and certificate chain before admitting services.')


if __name__=='__main__':
    try:main()
    except Exception:raise SystemExit('Private setup preparation refused. Original inputs are unchanged; retain any partial output for review. No secret details displayed.') from None
