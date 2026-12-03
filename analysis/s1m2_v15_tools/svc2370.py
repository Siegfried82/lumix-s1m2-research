"""S1M2 service queries: explicit ping or bounded historical window dump.

Only 0x5C is built. Window bounds are historical observations, not a proof of
safety on another firmware/session. No automatic address sweep occurs.
"""
import argparse
import struct
import sys
from pathlib import Path
from backend import load as load_backend

BLOCK = 1024
FRAME_SIZE = BLOCK + 6
WINDOWS = {0x0000000: 0x30000, 0x8400000: 0x30000,
           0x8000000: 0x40000, 0x8200000: 0x20000}


def fr(start, end):
    if not 0 <= start <= end <= 0xFFFFFFFF:
        raise ValueError("start/end must be ordered u32 values")
    if (start, end) != (0, 0) and (start % BLOCK or end - start != BLOCK):
        raise ValueError("block request must be aligned and cover exactly 1024 bytes")
    frame = bytearray(FRAME_SIZE)
    frame[:4] = b"\x01\x00\xff\x5c"
    struct.pack_into("<II", frame, 4, start, end)
    frame[-2] = sum(frame[1:-2]) & 0xFF
    return bytes(frame)


def payload(reply):
    if (len(reply) != FRAME_SIZE or reply[:4] != b"\x01\x00\xff\x05"
            or reply[-1] != 0 or reply[-2] != (sum(reply[1:-2]) & 0xFF)):
        raise ValueError("invalid/incomplete 0x5C reply; no payload accepted")
    return reply[4:4 + BLOCK]


def validate_window(start, length):
    if start < 0 or length <= 0 or start % BLOCK or length % BLOCK:
        raise ValueError("window start and positive length must be 1024-byte aligned")
    end = start + length
    if end > 0xFFFFFFFF:
        raise ValueError("exclusive end cannot be encoded as u32")
    if not any(base <= start < end <= base + size for base, size in WINDOWS.items()):
        raise ValueError("range lies outside the explicitly recorded S1M2 windows")
    return end


def open_service():
    backend = load_backend()
    backend.VID, backend.PID = 0x04DA, 0x2370
    backend.EP_OUT, backend.EP_IN = 0x01, 0x81
    backend.READ_OPCODES = frozenset({0x5C})
    return backend.Service(settle=0.01)


def dump_window(service, start, length, out):
    end = validate_window(start, length)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("xb") as stream:
        try:
            for address in range(start, end, BLOCK):
                stream.write(payload(service.exchange(fr(address, address + BLOCK))))
        except BaseException:
            stream.close()
            out.unlink()
            raise
    return length


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "--window":
        argv[0] = "window"
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("probe", help="one 0x5C ping; no address scan")
    window = sub.add_parser("window", help="dump complete blocks within a recorded window")
    window.add_argument("start", type=lambda s: int(s, 0))
    window.add_argument("length", type=lambda s: int(s, 0))
    window.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "window":
            validate_window(args.start, args.length)
            if args.out.exists():
                raise ValueError("refusing to overwrite an existing output")
        service = open_service()
        try:
            if args.action == "probe":
                payload(service.exchange(fr(0, 0)))
                print("ping reply frame valid; payload is not a memory capture")
            else:
                length = dump_window(service, args.start, args.length, args.out)
                print(f"Saved {length} bytes to {args.out}")
        finally:
            service.close()
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(1, f"ERROR: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
