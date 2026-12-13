"""Serial-only control for the disposable public-input image builder."""
import base64
from pathlib import Path
import socket
import sys
import time
import uuid
sys.stdout.reconfigure(encoding='utf-8')

def receive(sock, marker, timeout=180, progress=None):
    data = b''
    deadline = time.monotonic() + timeout
    while marker not in data:
        if time.monotonic() > deadline:
            raise TimeoutError('Build VM serial deadline')
        try:
            chunk = sock.recv(65536)
            if not chunk:
                raise ConnectionError('Build VM serial closed')
            data += chunk
            if progress is not None:
                progress.write(chunk)
                progress.flush()
        except socket.timeout:
            pass
    return data

def run(sock, command, timeout=180, progress=None):
    token = uuid.uuid4().hex
    # Split marker prevents a terminal-echoed command from being completion.
    sock.sendall((command + "; printf '\\nBUILD_%s%s\\n' '" + token[:16] + "' '" + token[16:] + "'\n").encode())
    return receive(sock, ('BUILD_' + token).encode(), timeout, progress)

if __name__ == '__main__':
    with socket.create_connection(('127.0.0.1', 45679), timeout=5) as sock:
        sock.settimeout(1)
        check = run(sock, 'hostname')
        if b'steve-image-build' not in [line.strip() for line in check.splitlines()]:
            raise SystemExit('Wrong VM hostname; refusing')
        run(sock, 'stty -echo')
        if sys.argv[1] == 'upload':
            encoded = base64.b64encode(Path(sys.argv[2]).read_bytes()).decode()
            run(sock, ': > /tmp/build-transfer.b64')
            for pos in range(0, len(encoded), 1000):
                run(sock, "printf '%s' '" + encoded[pos:pos+1000] + "' >> /tmp/build-transfer.b64")
            remote = sys.argv[3]
            if not remote.startswith('/root/') or any(c not in '/._-abcdefghijklmnopqrstuvwxyz0123456789' for c in remote):
                raise SystemExit('Unsafe build upload destination')
            output = run(sock, 'base64 -d /tmp/build-transfer.b64 > ' + remote)
        else:
            output = run(sock, sys.argv[2], int(sys.argv[4]) if len(sys.argv)>4 else 180)
        log = (Path(sys.argv[3]) if sys.argv[1] != 'upload' else
               Path(__file__).resolve().parent/'BuildVM'/('upload-' + Path(sys.argv[2]).name + '.log'))
        log.write_bytes(output)
        print(output.decode(errors='replace'))
