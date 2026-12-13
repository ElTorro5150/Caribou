"""Exercise the complete OS terminal bundle in an isolated synthetic login."""
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
import unittest

class PromptColor(unittest.TestCase):
    def setUp(self):
        self.highlight = runpy.run_path(str(Path(__file__).with_name("highlight.py")))
        self.output = []
        self.stream = self.highlight["Output"](self.output.append)

    def test_password_prompt_after_unflushed_redraw_controls(self):
        prefix = b'\x1b[?25l\x1b(B\x1b[m\x1b[1B\x1b[2K'
        self.stream.feed(prefix + b'[sudo] password for steve: ')
        self.stream.flush()
        self.assertEqual(b''.join(self.output), prefix + self.highlight["PURPLE"] +
                         b'[sudo]' + self.highlight["MINT"] + b' password for steve: ')

    def test_render_controls_flushed_before_password_prompt(self):
        prefix = b'\x1b[1A\x1b[2K\x1b[?2004l'
        self.stream.feed(prefix)
        self.stream.flush()
        self.stream.feed(b'[sudo] password for steve: ')
        self.stream.flush()
        self.assertEqual(b''.join(self.output), prefix + self.highlight["PURPLE"] +
                         b'[sudo]' + self.highlight["MINT"] + b' password for steve: ')

    def test_clearing_a_partial_row_recovers_prompt_coloring(self):
        self.stream.feed(b'> previous input')
        self.stream.flush()
        self.stream.feed(b'\r\x1b[2K')
        self.stream.flush()
        self.stream.feed(b'[sudo] password for steve: ')
        self.stream.flush()
        self.assertIn(self.highlight["PURPLE"] + b'[sudo]' + self.highlight["MINT"], b''.join(self.output))

    def test_printed_prompt_token_and_full_screen_application_are_untouched(self):
        self.stream.feed(b"echo '")
        self.stream.flush()
        self.stream.feed(b"[sudo] password for steve: '\r\n")
        fullscreen = b'\x1b[?1049h\x1b[2K[sudo] application text\x1b[?1049l'
        self.stream.feed(fullscreen)
        self.assertEqual(b''.join(self.output), b"echo '[sudo] password for steve: '\r\n" + fullscreen)

    def test_sudo_error_keeps_the_marker_purple_and_error_red(self):
        self.stream.feed(b'[sudo] error loading configuration\r\n')
        self.assertEqual(b''.join(self.output), self.highlight["PURPLE"] + b'[sudo]' + self.highlight["RED"] +
                         b' error loading configuration' + self.highlight["MINT"] + b'\r\n')


@unittest.skipUnless(os.name == 'posix', 'Linux terminal integration')
class Session(unittest.TestCase):
    def test_first_load_creates_user_cache_without_system_code_writes(self):
        import pty, select, signal
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'image'))
        from terminal_assets import artifacts
        with tempfile.TemporaryDirectory() as d:
            home=Path(d)
            for name,data in artifacts(Path(__file__).resolve().parents[1]).items():
                target=home/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
            base=home/'usr/share/steve-terminal'
            pid,master=pty.fork()
            if pid==0:
                os.environ.update(HOME=d,TERM='xterm-256color',LANG='C.UTF-8')
                for name in ('SSH_TTY','XDG_CACHE_HOME','STEVE_TERMINAL_LOADED','NO_COLOR'):
                    os.environ.pop(name,None)
                os.execv('/bin/bash',['bash','--noprofile','--rcfile',str(base/'init.bash'),'-i'])
            try:
                output=b'';end=time.monotonic()+8
                while time.monotonic()<end:
                    if select.select([master],[],[],.05)[0]:
                        try:output+=os.read(master,65536)
                        except OSError:break
                self.assertTrue((home/'.cache/blesh').is_dir())
                self.assertFalse((base/'blesh/cache.d').exists())
                self.assertNotIn(b'failed to initialize',output)
            finally:
                os.kill(pid,signal.SIGTERM);os.close(master);os.waitpid(pid,0)

    def test_login_palette_syntax_errors_and_terminal_behavior(self):
        import fcntl
        import pty
        import select
        import signal
        import struct
        import termios
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'image'))
        from terminal_assets import artifacts
        with tempfile.TemporaryDirectory() as d:
            home=Path(d)
            for name,data in artifacts(Path(__file__).resolve().parents[1]).items():
                target=home/name;target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(data)
            base=home/'usr/share/steve-terminal'
            (home/'.bashrc').write_text('source "'+str(base/'init.bash')+'"\n'
                'bleopt char_width_mode=west char_width_version=15.0\n'
                'builtin printf "\\nCARIBOU_PTY_READY\\n"\n')
            (home/'.profile').write_text('source "$HOME/.bashrc"\n')
            pid,master=pty.fork()
            if pid==0:
                os.chdir(home)
                os.environ.update(HOME=d, TERM='xterm-256color', LANG='C.UTF-8', SSH_TTY=os.ttyname(0))
                for name in ('STEVE_COLOR_SESSION','STEVE_TERMINAL_LOADED','NO_COLOR','STEVE_NO_HIGHLIGHT','XDG_CACHE_HOME'):
                    os.environ.pop(name,None)
                os.execv('/bin/bash',['bash','-il'])
            fcntl.ioctl(master,termios.TIOCSWINSZ,struct.pack('HHHH',40,110,0,0))
            transcript=b''
            def read_for(seconds, until=None):
                nonlocal transcript
                out=b'';deadline=time.monotonic()+seconds
                while time.monotonic()<deadline:
                    ready,_,_=select.select([master],[],[],.05)
                    if ready:
                        try:data=os.read(master,65536)
                        except OSError:break
                        if not data:break
                        out+=data
                        if until and until in out:
                            break
                transcript+=out
                return out
            def command(text):
                os.write(master,text.encode()+b'\r')
                return read_for(2)
            red=b'\x1b[38;2;255;107;107m'
            green=b'\x1b[38;2;126;231;135m'
            purple=b'\x1b[38;2;203;166;247m'
            try:
                initial=read_for(25, until=b'CARIBOU_PTY_READY\r\n')
                self.assertIn(b'CARIBOU_PTY_READY\r\n', initial)
                self.assertIn(b'\x1b]11;#000000\x07',initial)
                self.assertIn(b'\x1b]10;#7ee787\x07',initial)
                self.assertIn(b'100;149;237',initial)
                os.write(master,b"printf '\\n===W999 START===\\n'")
                edited=read_for(.8)
                self.assertIn(b'203;166;247',edited) # purple command name
                self.assertIn(b'255;218;106',edited) # literal marker argument
                os.write(master,b'\r');read_for(.8)
                error=command("printf 'Permission denied\\n'")
                self.assertIn(red+b'Permission denied'+green,error)
                error=command("python3 -c 'raise ValueError(12345)'")
                self.assertIn(red+b'ValueError: 12345'+green,error)
                self.assertIn(b'All_OK\r\n',command("echo All_OK"))
                tty_check=command('test -t 0 && test -t 1 && test -t 2 && echo TTY_OK')
                self.assertIn(b'TTY_OK\r\n',tty_check,repr(transcript[-4000:]))
                prompt=command("read -rs -p '[sudo] password for steve: ' synthetic; echo; test ${#synthetic} = 16 && echo HIDDEN_OK")
                self.assertIn(purple+b'[sudo]'+green+b' password for steve: ',prompt)
                secret=command('synthetic-secret')
                self.assertNotIn(b'synthetic-secret',secret)
                self.assertIn(b'HIDDEN_OK\r\n',secret)
                command("sudo() { read -rs -p '[sudo] password for steve: ' input </dev/tty; "
                        "echo; IFS= read -r payload; [[ $input == synthetic-secret && "
                        "$payload == heredoc-body ]] && echo HEREDOC_OK; }")
                os.write(master, b"\x1b[200~sudo sh -eu <<'SH'\nheredoc-body\nSH\x1b[201~")
                read_for(.8)
                os.write(master, b'\x0a')
                heredoc_prompt = read_for(2)
                self.assertIn(purple+b'[sudo]'+green+b' password for steve: ', heredoc_prompt,
                              repr(transcript[-4000:]))
                secret = command('synthetic-secret')
                self.assertNotIn(b'synthetic-secret', secret)
                self.assertIn(b'HEREDOC_OK\r\n', secret)
                fcntl.ioctl(master,termios.TIOCSWINSZ,struct.pack('HHHH',42,112,0,0))
                read_for(.2)
                self.assertIn(b'42 112\r\n',command('stty size'))
                os.write(master,b'sleep 20\r');read_for(2);os.write(master,b'\x03');read_for(2)
                self.assertIn(b'INTERRUPT_OK\r\n',command('echo INTERRUPT_OK'))
                success=command("printf '\\n===W999 END status=%s===\\n' 0")
                self.assertIn(b'\x1b[38;2;203;166;247m\r\n===W999 END status=0===',success,repr(transcript[-7000:]))
                failed=command("false; printf '\\n===W999 END status=%s===\\n' \"$?\"")
                self.assertIn(red+b'\r\n===W999 END status=1===',failed)
                command('exit 7')
                deadline=time.monotonic()+5
                while True:
                    ended,status=os.waitpid(pid,os.WNOHANG)
                    if ended:
                        pid=None
                        break
                    if time.monotonic()>deadline:
                        self.fail('interactive shell did not exit')
                    read_for(.1)
                self.assertEqual(os.WEXITSTATUS(status),7)
                self.assertIn(b'\x1b]110\x07\x1b]111\x07',transcript)
            finally:
                os.close(master)
                if pid:
                    try:os.kill(pid,signal.SIGTERM)
                    except ProcessLookupError:pass

if __name__=='__main__':unittest.main()
