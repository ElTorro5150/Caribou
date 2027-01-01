"""Assemble only release code, locked dependencies and ARM64 Node. Never walk user state."""
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import sys
import tarfile

HERE = Path(__file__).resolve().parent
spec = runpy.run_path(str(HERE / "install.py"))


def pack(output, runtime, modules=None):
    sha=spec["sha"]
    if sha(runtime)!=spec["NODE_SHA"]:
        raise ValueError("Unexpected Node checksum")
    output.mkdir(exist_ok=True)
    shutil.copyfile(runtime,output/spec["NODE"])
    for name in (*spec["CODE"],spec["UNIT"],"install.py"):
        shutil.copyfile(HERE/name,output/name)
    target=output/"modules.tgz"
    if modules is None:
        with tarfile.open(target,"w:gz") as archive:
            archive.add(HERE/"node_modules",arcname="node_modules")
    elif sha(modules)=="f0e86f640b6500a75a747bf96d76c9556da7b3970480dde12f9ae38fac9a9127":
        # The Caribou SQLite-hardened 0.18.2 tar contains node_modules only. Pin its matching package and lock independently.
        if sha(HERE/"package-lock.json")!="91a85f1b559b5dd06bcc8acf9196d403b556c62a159fb2870fe5b129fffc8029" or sha(HERE/"package.json")!="38972a654033957fa18306e96f42b3d16359e78dc9dc4142c42bd689b1b1cf56":
            raise ValueError("Unexpected package or lock for the reviewed Matter archive")
        shutil.copyfile(modules,target)
        if sha(target)!="f0e86f640b6500a75a747bf96d76c9556da7b3970480dde12f9ae38fac9a9127":
            raise ValueError("Matter archive changed during copy")
    else:
        # Reuse the exact dependencies exercised during the first Google Home trial.
        if sha(modules)!="427fcb141806e35cee8222fa57319d0376dd02aef33160eb67f7dcbad7bbd4d9":
            raise ValueError("Unexpected prototype archive")
        with tarfile.open(modules) as archive:
            if archive.extractfile("package-lock.json").read()!=(HERE/"package-lock.json").read_bytes():
                raise ValueError("Install new dependencies with npm ci")
        shutil.copyfile(modules,target)
    manifest={n:sha(output/n) for n in (*spec["CODE"],spec["UNIT"],"modules.tgz")}
    (output/"matter.json").write_text(json.dumps(manifest,sort_keys=True))
    print("Matter software release",sha(output/"matter.json")[:20])


if __name__=="__main__":
    pack(*(Path(arg) for arg in sys.argv[1:]))
