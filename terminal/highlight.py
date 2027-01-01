#!/usr/bin/env python3
"""Ephemeral interactive SSH output coloring; no transcript or dependencies."""
import os
import re
import sys
import time

RED = b'\x1b[38;2;255;107;107m'
MINT = b'\x1b[38;2;126;231;135m'
PURPLE = b'\x1b[38;2;203;166;247m'
SUDO_MARKER = b'[sudo]'
SGR = re.compile(rb'\x1b\[[0-9;:]*m')
PREFIX = re.compile(rb'^(?:(?:\x1b\[\?(?:25|2004)[hl])|\x1b\(B|\x1b\[[0-9;:]*m|\r)*')
TERMINAL_CONTROLS = re.compile(rb'(?:\x1b\[[0-?]*[ -/]*[@-~]|\x1b\(B|\x1b[78])*')
FAIL = re.compile(
    rb'(?i)(?:^\s*(?:error|fatal|failure|failed|panic|exception|traceback)\b'
    rb'|\b(?:permission denied|operation not permitted|access denied|command not found'
    rb'|no such file or directory|connection refused|connection timed out|network is unreachable'
    rb'|host key verification failed|authentication failure|segmentation fault'
    rb'|read-only file system|no space left on device|cannot allocate memory)\b'
    rb'|:\s*(?:error|fatal|FAILED|FAILURE)\b'
    rb'|\b(?:failed to|unable to|could not|cannot)\s+(?:start|stop|restart|open|connect|load|read|write|access|resolve|find|install|execute)\b'
    rb'|^\s*\S*(?:Error|Exception):'
    rb'|^\s*(?:AssertionError|KeyboardInterrupt|SystemExit)\b'
    rb'|^\s*(?:FAIL|ERROR):\s'
    rb'|^\s*FAILED\s*\('
    rb'|^\s*(?:Result|Active|ExecMainStatus|status)\s*[:=]\s*(?:failed|failure|exit-code|[1-9][0-9]*)\b)'
)


def terminal_tail(line):
    # A carriage return or newline can follow a ble.sh redraw while Bash
    # hands the terminal to sudo. Ignore the line's CRLF when scanning it.
    visible_end = len(line.removesuffix(b'\r\n'))
    start = line.rfind(b'\r', 0, visible_end) + 1
    return start, TERMINAL_CONTROLS.match(line, start).end()


def color_line(line, *, complete=True, partial=False):
    start, end = terminal_tail(line)
    if (start or not partial) and line[end:].startswith(SUDO_MARKER):
        tail = line[end + len(SUDO_MARKER):]
        plain = SGR.sub(b'', tail)
        body = plain.rstrip(b'\r\n')
        if complete and b'===W' not in body and b'\x1b' not in body and b'\r' not in body and FAIL.search(body):
            return line[:end] + PURPLE + SUDO_MARKER + RED + body + MINT + plain[len(body):]
        return line[:end] + PURPLE + SUDO_MARKER + MINT + tail
    if partial or not complete:
        return line

    # Readline disables bracketed paste just before the command's first output.
    end = PREFIX.match(line).end()
    prefix, content = line[:end], line[end:]
    plain = SGR.sub(b'', content)
    # Preserve explicit marker colors and terminal-control/cursor operations.
    if b'===W' in plain or b'\x1b' in plain or b'\r' in plain.rstrip(b'\r\n'):
        return line
    # Shell prompts / echoed commands must not become failure reports.
    if re.match(rb'^\S+@\S+:[^\r\n]*[$#] ', plain):
        return line
    if FAIL.search(plain):
        body = plain.rstrip(b'\r\n')
        return prefix + RED + body + MINT + plain[len(body):]
    return line


class Output:
    def __init__(self, write):
        self.write = write
        self.pending = b''
        self.partial = False
        self.fullscreen = False
        self.last = time.monotonic()

    def feed(self, data):
        self.last = time.monotonic()
        # Full-screen tools retain their own colors and cursor controls.
        if any(x in data for x in (b'\x1b[?1049h', b'\x1b[?1047h', b'\x1b[?47h')):
            self.flush()
            self.fullscreen = True
        if self.fullscreen:
            self.write(data)
            if any(x in data for x in (b'\x1b[?1049l', b'\x1b[?1047l', b'\x1b[?47l')):
                self.fullscreen = False
            return
        self.pending += data
        while b'\n' in self.pending:
            line, self.pending = self.pending.split(b'\n', 1)
            self.write(color_line(line + b'\n', partial=self.partial))
            self.partial = False
        if len(self.pending) > 16384:
            self.flush()

    def flush(self):
        if self.pending:
            # Prompts and partial progress lines must never wait for a newline.
            start, end = terminal_tail(self.pending)
            self.write(color_line(self.pending, complete=False, partial=self.partial))
            self.partial = (self.partial and not start) or bool(self.pending[end:])
            self.pending = b''


def write_all(fd, data):
    while data:
        n = os.write(fd, data)
        data = data[n:]


def main():
    import errno
    import fcntl
    import pty
    import select
    import signal
    import termios
    import tty

    if not all(os.isatty(n) for n in (0, 1, 2)):
        raise SystemExit('Steve colors requires an interactive terminal.')
    original = termios.tcgetattr(0)
    size = fcntl.ioctl(0, termios.TIOCGWINSZ, b'\0' * 8)
    pid, master = pty.fork()
    if pid == 0:
        termios.tcsetattr(0, termios.TCSANOW, original)
        fcntl.ioctl(0, termios.TIOCSWINSZ, size)
        os.environ['STEVE_COLOR_SESSION'] = '1'
        os.execv('/bin/bash', ['/bin/bash', '-il'])

    def resize(*unused):
        try:
            fcntl.ioctl(master, termios.TIOCSWINSZ,
                        fcntl.ioctl(0, termios.TIOCGWINSZ, b'\0' * 8))
        except OSError:
            pass

    previous = signal.signal(signal.SIGWINCH, resize)
    output = Output(lambda data: write_all(1, data))
    try:
        tty.setraw(0, termios.TCSANOW)
        resize()
        while True:
            ready, _, _ = select.select([0, master], [], [], .04)
            if master in ready:
                try:
                    data = os.read(master, 65536)
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    break
                if not data:
                    break
                output.feed(data)
            if 0 in ready:
                data = os.read(0, 65536)
                if not data:
                    os.kill(pid, signal.SIGHUP)
                    break
                write_all(master, data)
            if time.monotonic() - output.last >= .04:
                output.flush()
    finally:
        output.flush()
        termios.tcsetattr(0, termios.TCSANOW, original)
        signal.signal(signal.SIGWINCH, previous)
        os.close(master)
        write_all(1, b'\x1b[0m\x1b]110\x07\x1b]111\x07')
    _, status = os.waitpid(pid, 0)
    if os.WIFEXITED(status):
        return os.WEXITSTATUS(status)
    return 128 + os.WTERMSIG(status)


if __name__ == '__main__':
    sys.exit(main())
