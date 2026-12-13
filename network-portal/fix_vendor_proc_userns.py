"""Apply the procfs namespace-owner correction to one exact public vendor file."""
import hashlib
import pathlib
import sys

SOURCE_SHA256 = 'be65ce8f3dacf242ab08eb80884b1147c1de12ffdd284aa11c5ff4eb894a26a6'
OLD = b'\tsb = sget(fs_type, proc_test_super, proc_set_super, flags, ns);'
NEW = (b'\tsb = sget_userns(fs_type, proc_test_super, proc_set_super, flags,\n'
       b'\t\t\t ns->user_ns, ns);')


def corrected(data):
    if hashlib.sha256(data).hexdigest() != SOURCE_SHA256 or data.count(OLD) != 1:
        raise ValueError('exact-public-vendor-proc-source-required')
    return data.replace(OLD, NEW, 1)


if __name__ == '__main__':
    path = pathlib.Path(sys.argv[1]) / 'fs/proc/root.c'
    if path.is_symlink() or not path.is_file():
        raise SystemExit('regular-public-source-file-required')
    path.write_bytes(corrected(path.read_bytes()))
