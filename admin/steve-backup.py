#!/usr/bin/env python3
"""Private, stdlib-only snapshots. Restore drills never target live directories."""
from contextlib import closing
import argparse
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath
import shutil
import stat
import sqlite3
import tarfile
import tempfile
import unicodedata
from urllib.parse import quote

BASE=Path("/srv/frameos")
DEST=BASE/"steve5150/backups"
DB=BASE/"state/steve5150/app/steve5150.sqlite3"
MAX_BYTES=8*1024**3
NETWORK_RECOVERY_CODE=Path('/usr/local/libexec/steve-network-recovery/reset_control.py')
NETWORK_BASELINE=Path('/var/lib/steve-backup-helpers/network-baseline.tar')

def network_baseline_source(code=NETWORK_RECOVERY_CODE,bundle=NETWORK_BASELINE):
    if not code.exists() and not code.is_symlink():return None
    info=code.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise ValueError('trusted-network-recovery-code-required')
    info=bundle.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>8*1024**2:raise ValueError('private-network-baseline-export-required')
    age=dt.datetime.now(dt.timezone.utc).timestamp()-info.st_mtime
    if not 0<=age<=120:raise ValueError('network-baseline-export-stale')
    return bundle

def digest(path):
    if isinstance(path, bytes):
        return hashlib.sha256(path).hexdigest()
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):h.update(block)
    return h.hexdigest()

def sources(base):
    # Clean images keep mutable configuration outside immutable release code.
    # Select the real state directory, never follow a replacement state symlink.
    state=base/"state/frameos"
    clean_state=state.exists() or state.is_symlink()
    if clean_state and (state.is_symlink() or not state.is_dir()):
        raise ValueError("unsafe frame state")
    frame_state=state if clean_state else base/"current/state"
    frame_config=state/"frame.json" if clean_state else base/"current/frame.json"
    trees={"photos":Path("/srv/assets") if base==BASE else base/"assets", "settings":base/"state/steve5150/app", "certificates":base/"state/steve5150/caddy-data", "caddy-config":base/"state/steve5150/caddy-config", "application":base/"steve5150/app/steve5150", "frame-state":frame_state, "frame-drivers":base/"current/drivers", "frame-scenes":base/"current/scenes"}
    files={"config/config.env":base/"steve5150/config.env", "frame/frame.json":frame_config, "frame/scenes.json":base/"current/scenes.json"}
    if (base/"current/frameos").is_file():files["frame/frameos"]=base/"current/frameos"
    for name,root in trees.items():
        if root.is_symlink():raise ValueError("symlink source")
        if not root.exists():continue
        for p in sorted(root.rglob("*")):
            if p.is_symlink():raise ValueError("symlink source")
            if name=="frame-state" and p==frame_config:continue
            if not p.is_file() or "__pycache__" in p.parts or p.name.startswith("steve5150.sqlite3"):continue
            files[name+"/"+p.relative_to(root).as_posix()]=p
    if base==BASE:
        for p in Path("/etc/systemd/system").glob("steve*"):
            if p.is_file() and not p.is_symlink():files["services/"+p.name]=p
        helper_bundle=Path("/var/lib/steve-backup-helpers/helpers.tar")
        if helper_bundle.is_symlink() or not helper_bundle.is_file():raise ValueError("recovery helper snapshot missing")
        age=dt.datetime.now(dt.timezone.utc).timestamp()-helper_bundle.stat().st_mtime
        if not 0<=age<=120:raise ValueError("recovery helper snapshot stale; run steve-backup.service")
        files["root-recovery/helpers.tar"]=helper_bundle
        network_bundle=network_baseline_source()
        if network_bundle is not None:files['network-recovery/baseline.tar']=network_bundle
    return files

def orange_pi_generated(name):
    """Recognize only the frame's reserved caches and in-flight upload files."""
    return (name.startswith(("photos/.frameos/scene_images/", "photos/.cache/"))
            or re.fullmatch(r"photos/\.steve5150-upload-[A-Za-z0-9_-]{22}\.part", name) is not None)


SLIDESHOW_FILE = "scene-7a78b1af-7446-4c63-9ac2-1a07a52d5c72.json"
SLIDE_INTERVALS = (15, 30, 60, 300, 900, 1200, 1800, 3600)
MATTER_NAMES = {"screen": "Caribou Screen", "extras": "Lou Extras", "weather": "Lou Weather",
                "calendar": "Lou Calendar", "cowbell": "More Cowbell"}


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate preference field")
    return result


def preference(name, value):
    """Validate and serialize the same bounded projections on export and import."""
    if not isinstance(value, dict):
        raise ValueError("Expected a preference object")
    if name == "settings/slideshow.json":
        if (set(value) != {"interval", "imageOrder"} or type(value["interval"]) is not int
                or value["interval"] not in SLIDE_INTERVALS or value["imageOrder"] not in ("random", "alphabetical")):
            raise ValueError("Invalid slideshow preferences")
    elif name == "settings/wifi_strength.json":
        if (set(value) != {"style", "mirror"} or value["style"] not in ("bars", "bar", "percent")
                or type(value["mirror"]) is not bool):
            raise ValueError("Invalid signal display preferences")
    elif name == "settings/matter_labels.json":
        # Match matter/actions.js. Only explicit local choices are portable.
        if not value.keys() <= MATTER_NAMES.keys():
            raise ValueError("Unexpected Smart Home field")
        seen = set()
        for label in (MATTER_NAMES | value).values():
            if (not isinstance(label, str) or not label or label.strip() != label
                    or not unicodedata.is_normalized("NFC", label) or len(label.encode()) > 32
                    or any(unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zl", "Zp") for ch in label)):
                raise ValueError("Invalid Smart Home name")
            folded = "".join(unicodedata.normalize("NFKC", label).upper().split())
            if folded in seen:
                raise ValueError("Duplicate Smart Home name")
            seen.add(folded)
    else:
        raise ValueError("Unknown preference")
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")


def read_preference(path, maximum):
    """Reject redirected, multiply-linked and oversized settings."""
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError("Unsafe preference path")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > maximum:
            raise ValueError("Expected a bounded preference file")
        data = stream.read(maximum + 1)
        if len(data) != info.st_size:
            raise ValueError("source changed during backup")
    value = json.loads(data.decode("utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(value, dict):
        raise ValueError("Expected a preference object")
    return value


def orange_pi_preferences(root, state, frame):
    # The playlist, history and current filename stay on the target.
    files = {}
    scene = read_preference(frame / SLIDESHOW_FILE, 16 * 1024**2)
    if scene is not None and ("cycleSeconds" in scene or "imageOrder" in scene):
        seconds = scene.get("cycleSeconds", 300)
        # FrameOS may persist a role-bound duration as a decimal string.
        if isinstance(seconds, str) and re.fullmatch(r"[0-9]{1,4}(?:\.0+)?", seconds):
            seconds = int(seconds.split(".")[0])
        if isinstance(seconds, float) and seconds.is_integer():
            seconds = int(seconds)
        name = "settings/slideshow.json"
        files[name] = preference(name, {"interval": seconds, "imageOrder": scene.get("imageOrder", "random")})
    signal = read_preference(state / "wifi_strength.json", 2048)
    if signal is not None:
        name = "settings/wifi_strength.json"
        files[name] = preference(name, signal)
    names = read_preference(state / "matter_labels.json", 2048)
    if names is None:
        # An upgraded Beta 2 frame may not have edited its names again.
        names = read_preference(root / "var/lib/caribou-matter/labels.json", 2048)
    if names is not None:
        name = "settings/matter_labels.json"
        files[name] = preference(name, names)
    return files


def orange_pi_sources(root=Path("/")):
    photos = root / "var/lib/steveos-frameos-smoke/assets"
    state = root / "var/lib/steveos-ssmp"
    weather = root / "var/lib/steveos-weather"
    files = orange_pi_preferences(root, state, photos.parent)
    if photos.is_symlink() or not photos.is_dir():
        raise ValueError("unsafe Orange Pi photo directory")
    for photo in sorted(photos.rglob("*")):
        if photo.is_symlink():
            raise ValueError("symlink source")
        name = "photos/" + photo.relative_to(photos).as_posix()
        if not orange_pi_generated(name) and photo.is_file():
            files[name] = photo
    for path in (state / "display_schedule.json", weather / "weather_settings.json", state / "startup_splash.json"):
        if path.exists() or path.is_symlink():
            files["settings/" + path.name] = path
    return files


def check_snapshot_schema(db):
    """CSMP uses ordinary tables and indexes. Reject active schema objects before any drill or cleanup."""
    db.execute("PRAGMA trusted_schema=OFF")
    if hasattr(sqlite3, "SQLITE_DBCONFIG_DEFENSIVE"):
        db.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    # Views, triggers and virtual tables have a zero or NULL root page.
    # In particular, no full-text search table belongs in an owner snapshot.
    if db.execute("SELECT 1 FROM sqlite_master WHERE type NOT IN ('table','index') "
                  "OR rootpage IS NULL OR rootpage <= 0 LIMIT 1").fetchone():
        raise ValueError("unexpected snapshot schema")


def database_snapshot(source,target):
    if source.is_symlink() or not source.is_file():raise ValueError("unsafe database")
    with closing(sqlite3.connect("file:"+quote(str(source.resolve()),safe="/")+"?mode=ro",uri=True)) as live, closing(sqlite3.connect(target)) as saved:
        live.backup(saved)
        check_snapshot_schema(saved)
        for table in ("sessions","auth_flows","pairing"):saved.execute("DELETE FROM "+table)
        saved.commit()
        if saved.execute("PRAGMA integrity_check").fetchone()[0]!="ok":raise ValueError("database integrity")
        if saved.execute("PRAGMA foreign_key_check").fetchall():raise ValueError("database references")
        saved.execute("VACUUM")
    os.chmod(target,0o600)

def require_emmc(destination, device_id):
    """Pin this service's actual writable bind, even with systemd PrivateDevices."""
    info = destination.lstat()
    photos = Path("/var/lib/steveos-frameos-smoke/assets")
    # fstab pins the UUID and systemd owns the bind. A missing bind must never
    # redirect snapshots into the small root filesystem or back onto the SSD.
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700 or destination.resolve() != destination
            or device_id != f"{os.major(info.st_dev)}:{os.minor(info.st_dev)}"
            or info.st_dev == destination.parent.stat().st_dev
            or photos.stat().st_dev in {info.st_dev, destination.parent.stat().st_dev}):
        raise ValueError("dedicated eMMC backup volume required")
    for row in Path("/proc/self/mountinfo").read_text().splitlines():
        mount, _, filesystem = row.partition(" - ")
        fields = mount.split()
        if (len(fields) >= 6 and fields[2] == device_id and fields[4] == str(destination)
                and filesystem.startswith("ext4 ") and "rw" in fields[5].split(",")):
            return
    raise ValueError("missing writable eMMC backup mount")


def check_restore_inputs(entries, stage, archive):
    """Apply the installed Orange Pi restore limits without a second extraction."""
    import runpy
    bundle = runpy.run_path(str(Path(__file__).parent / "caribou-restore/bundle.py"))
    bundle["tar_preflight"](archive, local_snapshot=True)
    data_files = 0
    for name, entry in entries.items():
        if name == "database/steve5150.sqlite3":
            continue
        if entry["bytes"] > bundle["local_limit"](name):
            raise ValueError("oversized restore file")
        if name.startswith("settings/") and not isinstance(json.loads((stage/name).read_bytes()), dict):
            raise ValueError("invalid saved settings")
        data_files += 1
    if not data_files:
        raise ValueError("empty restore")


def snapshots(destination):
    return sorted(p for p in destination.iterdir()
                  if re.fullmatch(r"steve-[0-9]{8}T[0-9]{6}-[0-9]{6}Z[.]tar", p.name)
                  and p.is_file() and not p.is_symlink())


def rotate_emmc(destination, device_id, final):
    """Never remove a fallback until the current and previous files pass readback."""
    require_emmc(destination, device_id)
    archives = snapshots(destination)
    if not archives or archives[-1] != final:
        raise ValueError("unexpected backup inventory")
    for path in reversed(archives):
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise ValueError("untrusted retention file")
        verify(path)
    for old in archives[:-2]:
        old.unlink()
    if len(archives) > 2:
        fd = os.open(destination, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def create(base=BASE,destination=DEST, *, source_files=None, database=None, emmc_device_id=None):
    for attempt in range(3):
        try:return _create(base,destination,source_files=source_files,database=database,emmc_device_id=emmc_device_id)
        except (ValueError,FileNotFoundError) as error:
            if attempt==2 or (isinstance(error,ValueError) and "source changed" not in str(error)):raise

def _create(base=BASE,destination=DEST, *, source_files=None, database=None, emmc_device_id=None):
    if emmc_device_id is not None:
        require_emmc(destination, emmc_device_id)
    if destination.is_symlink():raise ValueError("unsafe backup directory")
    destination.mkdir(parents=True,exist_ok=True,mode=0o700)
    if os.name=="posix" and destination.stat().st_mode & 0o077:raise ValueError("backup directory must be private")
    collect = source_files if source_files is not None else lambda: sources(base)
    files = collect()
    if database is None:
        database = DB if base == BASE else base / "state/steve5150/app/steve5150.sqlite3"
    size=sum(len(p) if isinstance(p, bytes) else p.stat().st_size for p in files.values())+database.stat().st_size
    if size>MAX_BYTES or shutil.disk_usage(destination).free<size*2+128*1024**2:raise ValueError("insufficient backup space")
    label=dt.datetime.now(dt.timezone.utc).strftime("steve-%Y%m%dT%H%M%S-%fZ.tar")
    final=destination/label
    with tempfile.TemporaryDirectory(prefix=".snapshot-",dir=destination) as td:
        stage=Path(td);entries={}
        for name,source in files.items():
            target=stage/name;target.parent.mkdir(parents=True,exist_ok=True)
            if isinstance(source, bytes):
                before = digest(source)
                target.write_bytes(source)
                mode = 0o600
            else:
                if source.is_symlink():raise ValueError("unsafe source")
                before = digest(source)
                shutil.copyfile(source, target)
                mode = source.stat().st_mode & 0o777
            os.chmod(target,0o600)
            if before!=digest(target) or before!=digest(source):raise ValueError("source changed during backup")
            entries[name]={"sha256":before,"bytes":target.stat().st_size,"mode":mode}
        target=stage/"database/steve5150.sqlite3";target.parent.mkdir()
        database_snapshot(database,target)
        entries["database/steve5150.sqlite3"]={"sha256":digest(target),"bytes":target.stat().st_size,"mode":0o600}
        latest=collect()
        if set(latest)!=set(files) or any(digest(latest[name])!=entries[name]["sha256"] for name in files):raise ValueError("source changed during backup")
        manifest={"version":1,"createdAt":dt.datetime.now(dt.timezone.utc).isoformat(),"transientAccessRemoved":True,"files":entries}
        (stage/"manifest.json").write_text(json.dumps(manifest,sort_keys=True),encoding="utf-8")
        archive=stage/"bundle.tar"
        with tarfile.open(archive,"w") as out:
            for name in ["manifest.json",*entries]:out.add(stage/name,arcname=name,recursive=False)
        os.chmod(archive,0o600)
        if emmc_device_id is not None:
            check_restore_inputs(entries, stage, archive)
            previous = snapshots(destination)
            if (previous and previous[-1] >= final) or final.is_symlink():
                raise ValueError("backup clock is behind existing snapshots")
            with archive.open("r+b") as f:
                os.fsync(f.fileno())
        verify(archive)
        if emmc_device_id is not None:
            require_emmc(destination, emmc_device_id)
        os.replace(archive,final)
        with final.open("r+b") as f:os.fsync(f.fileno())
        if os.name=="posix":
            fd=os.open(destination,os.O_RDONLY)
            try:os.fsync(fd)
            finally:os.close(fd)
    if emmc_device_id is not None:
        rotate_emmc(destination, emmc_device_id, final)
    else:
        retain(destination,7)
    return final

def retain(destination,count):
    archives=snapshots(destination)
    for old in archives[:-count]:
        if os.name=="posix" and old.stat().st_uid!=os.getuid():raise ValueError("untrusted retention file")
        verify(old)
        old.unlink()

def verify(archive,destination=None, *, frame_data_only=False):
    """Check every member. Only an explicit frame restore may omit database extraction."""
    db_member = "database/steve5150.sqlite3"
    if frame_data_only and destination is None:
        raise ValueError("missing frame restore target")
    if archive.is_symlink():raise ValueError("unsafe archive")
    if destination is not None:
        if destination.exists() or destination.is_symlink():raise ValueError("restore target must not exist")
        resolved=destination.resolve()
        if os.name=="posix" and not str(resolved).startswith("/tmp/"):raise ValueError("restore drills must be in /tmp")
    with tarfile.open(archive,"r:") as bundle:
        members=bundle.getmembers();names=[m.name for m in members]
        if len(set(names))!=len(names) or any(not m.isfile() or PurePosixPath(m.name).is_absolute() or ".." in PurePosixPath(m.name).parts or "\\" in m.name or ":" in m.name for m in members):raise ValueError("unsafe archive members")
        info=bundle.getmember("manifest.json")
        if info.size>4*1024**2:raise ValueError("oversized manifest")
        manifest=json.load(bundle.extractfile(info), object_pairs_hook=unique_fields)
        if (not isinstance(manifest, dict) or manifest.get("version") != 1
                or manifest.get("transientAccessRemoved") is not True
                or not isinstance(manifest.get("files"), dict)):
            raise ValueError("unsupported snapshot")
        entries=manifest["files"]
        if destination is not None:
            if db_member not in entries or any(
                str(PurePosixPath(name)) != name or name == "database"
                or (name.startswith("database/") and name != db_member)
                for name in entries
            ):
                raise ValueError("unexpected backup database contents")
            if frame_data_only and any(name != db_member and not name.startswith(("photos/", "settings/"))
                                       for name in entries):
                raise ValueError("unexpected frame backup contents")
        if set(names)!={"manifest.json",*entries} or sum(m.size for m in members)>MAX_BYTES:raise ValueError("unexpected archive contents")
        for name,entry in entries.items():
            member=bundle.getmember(name)
            if (not isinstance(entry, dict) or type(entry.get("bytes")) is not int
                    or member.size != entry["bytes"] or member.size < 0):
                raise ValueError("size mismatch")
            h=hashlib.sha256()
            with bundle.extractfile(member) as src:
                for block in iter(lambda:src.read(1024*1024),b""):h.update(block)
            if h.hexdigest()!=entry["sha256"]:raise ValueError("checksum mismatch")
        if destination is not None:
            destination.mkdir(parents=True,mode=0o700)
            for name in entries:
                if frame_data_only and name == db_member:
                    continue
                # parents=True applies mode only to the final directory. Create
                # every level explicitly, including with a service umask of 0022.
                parent=destination
                for part in PurePosixPath(name).parts[:-1]:
                    parent=parent/part
                    try:parent.mkdir(mode=0o700)
                    except FileExistsError:
                        if parent.is_symlink() or not parent.is_dir() or parent.stat().st_mode&0o077:
                            raise ValueError("unsafe restore directory")
                target=destination/name
                with bundle.extractfile(name) as source,target.open("xb") as output:shutil.copyfileobj(source,output)
                os.chmod(target,0o600)
        if destination is not None and not frame_data_only:
            dbpath=destination/db_member
            with closing(sqlite3.connect(dbpath.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                check_snapshot_schema(db)
                if db.execute("PRAGMA integrity_check").fetchone()[0]!="ok":raise ValueError("restored database integrity")
                for table in ("sessions","auth_flows","pairing"):
                    if db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0]:raise ValueError("transient access retained")
    return {"files":len(entries),"bytes":sum(e["bytes"] for e in entries.values())}

def main():
    parser=argparse.ArgumentParser();parser.add_argument("command",choices=["create","verify","drill"]);parser.add_argument("--archive",type=Path);parser.add_argument("--target",type=Path)
    parser.add_argument("--board", choices=["orange-pi-4-pro"])
    args=parser.parse_args()
    if args.command=="create":
        if args.board == "orange-pi-4-pro":
            state = Path("/var/lib/steveos-ssmp")
            archive = create(destination=state / "backups", source_files=orange_pi_sources,
                             database=state / "ssmp.sqlite3",
                             emmc_device_id=os.environ.get("CARIBOU_EMMC_BACKUP_DEVICE_ID"))
        else:
            archive = create()
        print("PASS: private backup created: " + str(archive))
    else:
        if args.archive is None:parser.error("--archive required")
        if args.command=="drill" and args.target is None:parser.error("--target required")
        print("PASS: "+json.dumps(verify(args.archive,args.target if args.command=="drill" else None)))

if __name__=="__main__":main()
