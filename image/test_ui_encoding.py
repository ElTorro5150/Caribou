"""Catch recurring mojibake in built-in screen and web-panel source text."""
from pathlib import Path
import unittest


class ScreenTextEncoding(unittest.TestCase):
    def test_builtin_screen_sources_are_utf8_without_corrupt_sequences(self):
        source=Path(__file__).resolve().parents[1]
        # Code points keep the deliberately broken patterns out of source scans.
        markers=[ ''.join(map(chr,values)) for values in (
            (0xe2,0x20ac),(0xc3,),(0xc2,),(0xfffd,),(0xf0,0x178))]
        checked=0
        for directory in ('scenes','steve5150','network-recovery','network-pilot','network-portal'):
            for path in (source/directory).rglob('*'):
                if not path.is_file() or path.suffix not in ('.py','.json','.html','.js','.css','.svg'):
                    continue
                if 'tests' in path.parts or path.name.startswith('test_') or '__pycache__' in path.parts:
                    continue
                with self.subTest(file=path.relative_to(source).as_posix()):
                    text=path.read_bytes().decode('utf-8')
                    self.assertFalse(any(marker in text for marker in markers),'corrupt screen text')
                checked+=1
        self.assertGreater(checked,90)


if __name__=='__main__':unittest.main()
