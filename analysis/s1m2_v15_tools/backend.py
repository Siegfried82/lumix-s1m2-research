"""Install/load a pinned Windows transport; installation never opens USB."""
import argparse
import hashlib
import importlib.util
import sys
from pathlib import Path
from urllib.request import urlopen

REVISION = "454e01aaf2ade65a262958fcf9dd9ce80da09b39"
URL = f"https://raw.githubusercontent.com/LumiMod/Lumix_Tool/{REVISION}/app/python/s5svc.py"
SHA256 = "f0c544d739624c2aab23bd5120911a0b9a9cc11de8b572e202aa03cbc1f90564"
BACKEND_FILE = Path(__file__).resolve().parent / ".backend" / "s5svc.py"


def install(data, target=BACKEND_FILE):
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("s5svc SHA-256 mismatch; dependency was not installed")
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def load():
    if sys.platform != "win32":
        raise RuntimeError("USB tools require Windows with WinUSB; offline tools work on all platforms")
    if not BACKEND_FILE.is_file():
        raise RuntimeError("USB backend missing: run python analysis/s1m2_v15_tools/backend.py --install")
    if hashlib.sha256(BACKEND_FILE.read_bytes()).hexdigest() != SHA256:
        raise RuntimeError("USB backend SHA-256 mismatch; reinstall the pinned dependency")
    spec = importlib.util.spec_from_file_location("s1m2_pinned_s5svc", BACKEND_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true", help="download pinned transport; never opens USB")
    parser.add_argument("--source", type=Path, help="install previously downloaded exact source file")
    args = parser.parse_args(argv)
    if not args.install and args.source is None:
        parser.error("choose --install or --source FILE")
    try:
        if args.source is not None:
            data = args.source.read_bytes()
        else:
            with urlopen(URL, timeout=30) as response:
                data = response.read(1 << 20)
        target = install(data)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"Installed pinned s5svc ({SHA256}) to {target}; no code imported or USB opened")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
