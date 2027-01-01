"""Release-host checks and byte payload for the isolated CSMP Python upgrade."""
import hashlib
from pathlib import Path


# The shipping source tree contains this small adapter. Keep the downloaded
# wheels and the guest installer together in the private workspace next to it.
BUNDLE = Path(__file__).resolve().parents[4] / "python-remediation/bundle"
PINS = {
    "cryptography-51.0.1-cp311-abi3-manylinux2014_aarch64.manylinux_2_17_aarch64.whl":
        "51cc4746ce08b4c6eb6d923e2951e020f4caf4f42a9859a9e24a6fa9ca448536",
    "pyopenssl-26.5.1-py3-none-any.whl":
        "4bac4bdf7c4a8004318afbf6291b0a67da0ac5c83c70a277215cd7a846f5df1c",
    "install.py": "342c38129b4e312e4775583268d47e715986358ce17a25686c9c49ce4f0d5ff3",
    "manifest.json": "a3def7cc25763d1900bfbc69211664893e618762abdd6c29e6d75c1e5c1c1ca9",
    "pillow-13.0.0-cp313-cp313-manylinux_2_27_aarch64.manylinux_2_28_aarch64.whl":
        "19b66ca0a4d25cc0200b381ce824c7ea090db61427315e73cfb05dbf1b35c369",
    "pyasn1-0.6.5-py3-none-any.whl":
        "4017b0fce125096b8573b39c989fdb1a4b19cf761e683398184550fea0e66587",
}


def payload():
    files = {}
    for name, pin in PINS.items():
        path = BUNDLE / name
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("Unsafe Python upgrade input " + name)
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != pin:
            raise ValueError("Unreviewed Python upgrade input " + name)
        files[name] = data
    return files


def check(read, paths=None):
    """Use the same manifest and exact files as the guest. Never execute image code."""
    trusted = payload()
    script = str(BUNDLE / "install.py")
    namespace = dict(__name__="python_fixes", __file__=script)
    exec(compile(trusted["install.py"], script, "exec"), namespace)
    namespace["check_files"](read, paths)
