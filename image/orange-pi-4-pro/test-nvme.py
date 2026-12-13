"""Exercise both storage policies using only disposable folders."""
from pathlib import Path
import runpy,tempfile,os


def main():
    n=runpy.run_path(str(Path(__file__).resolve().with_name("caribou-nvme.py")))
    assert os.geteuid()==0
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
        root=Path(tmp)/'seed'
        top=Path(tmp)/'test'
        top.mkdir()
        for key,rel in n['PATHS'].items():
            t=root/rel
            t.mkdir(parents=True)
            (t/'default').write_text('sample')
            (top/key).mkdir()
            (top/key/'original').write_text('owner data')
            assert n['unit'](rel)==n['output']('systemd-escape','-p','--suffix=mount','/'+rel)
        (top/'photos/.frameos').mkdir()
        (top/'photos/.frameos/temp.png').write_text('temporary')
        for mode in ('keep','keep','delete','delete'):
            (top/'photos').chmod(0o755)
            n['refresh'](root,top,mode)
            assert (top/'photos').stat().st_mode & 0o777 == 0o700
            assert (top/'photos/original').exists()==(mode=='keep')
            assert (top/'photos/default').exists()==(mode=='delete')
            assert not (top/'photos/.frameos').exists()
            assert not (top/'backups/original').exists()
            assert (top/'restore/scratch').is_dir()
        sentinel=Path(tmp)/'untouched'
        sentinel.mkdir()
        (sentinel/'file').touch()
        (top/'photos/default').unlink()
        (top/'photos').rmdir()
        (top/'photos').symlink_to(sentinel)
        try: n['refresh'](root,top,'delete')
        except ValueError:pass
        else:raise AssertionError('symlink accepted')
        before=sentinel.stat().st_mode
        try: n['private_photos'](top,0)
        except OSError:pass
        else:raise AssertionError('photo symlink accepted')
        assert sentinel.stat().st_mode==before
        assert (sentinel/'file').exists()
        print('PASS keep/delete, repeated recovery and symlink refusal in disposable folders')



if __name__ == "__main__":
    main()
