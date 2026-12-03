"""dump9421.py — PTP 0x9421 配置 dump（只读），流式容器解析版。

依据社区资料：0x9421 只有一个参数 tag（默认 0x080000a2，备选 0x080000a1、0x00000000），
单次读无 offset；S5 返回 65,545 B，S1M2 记录到 9,197,421 B。

实现要点：PTP DATA 可能被 bulk 分块传输，必须按容器 length 流式重组，
不能假设每次 ReadPipe 恰好是一个完整容器。
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import struct
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ptp                                           # noqa: E402

PER_READ = 1 << 20
TIMEOUT_MS = 8000


def setto(svc, ep, ms=TIMEOUT_MS):
    t = wt.ULONG(ms)
    ptp.W.WinUsb_SetPipePolicy(svc.usb, ep, S_PIPE_TIMEOUT, ctypes.sizeof(t), ctypes.byref(t))


S_PIPE_TIMEOUT = 0x03


def send_cmd(svc, ep_out, code, params, tid):
    frame = ptp.cmd_container(code, tid, params)
    buf = ctypes.create_string_buffer(frame, len(frame))
    wr = wt.ULONG(0)
    ok = ptp.W.WinUsb_WritePipe(svc.usb, ep_out, buf, len(frame), ctypes.byref(wr), None)
    e = 0 if ok else ctypes.get_last_error()
    print(f"  -> {code:#06x} tid={tid} params={[hex(p) for p in params]} ok={ok} err={e}")
    return bool(ok and wr.value == len(frame))


def send_required(svc, ep_out, code, params, tid):
    if not send_cmd(svc, ep_out, code, params, tid):
        raise RuntimeError(f"PTP command {code:#06x} was not fully sent; refusing to read stale data")


def read_raw(svc, ep_in, size=PER_READ):
    rb = ctypes.create_string_buffer(size)
    got = wt.ULONG(0)
    ok = ptp.W.WinUsb_ReadPipe(svc.usb, ep_in, rb, size, ctypes.byref(got), None)
    e = 0 if ok else ctypes.get_last_error()
    return (rb.raw[:got.value] if ok else b""), ok, e


def collect(svc, ep_in, max_bytes=32 << 20, verbose=True,
            expected_data_code=None, expected_tid=None):
    """流式解析 PTP 容器，返回 (data_payloads, response, raw_bytes)。"""
    buf = bytearray()
    payloads = bytearray()
    resp = None
    total = 0
    reads = 0
    while reads < 8192:
        reads += 1
        chunk, ok, e = read_raw(svc, ep_in)
        if not ok or not chunk:
            raise RuntimeError(f"incomplete PTP transfer at read {reads} (error={e})")
        buf += chunk
        total += len(chunk)
        while len(buf) >= 12:
            ln, typ, code, tid = struct.unpack_from("<IHHI", buf, 0)
            if ln < 12 or ln > (64 << 20):
                raise ValueError(f"invalid PTP container length {ln}")
            if expected_tid is not None and tid != expected_tid:
                raise ValueError("PTP transaction ID mismatch")
            if typ == 2:
                if expected_data_code is not None and code != expected_data_code:
                    raise ValueError("PTP DATA operation code mismatch")
                if ln - 12 > max_bytes - len(payloads):
                    raise ValueError("PTP DATA exceeds --max; capture not saved")
            if len(buf) < ln:
                break
            body = bytes(buf[12:ln])
            del buf[:ln]
            if typ == 2:
                payloads += body
                if verbose:
                    print(f"  DATA {len(body):,}B (累计 {len(payloads):,}B)")
            elif typ == 3:
                resp = {"code": code, "tid": tid, "params": body}
                if verbose:
                    nm = ptp.RESP_CODE.get(code, hex(code))
                    print(f"  RESP {code:#06x} {nm} params={body.hex()}")
                return bytes(payloads), resp, total
            else:
                raise ValueError(f"unexpected PTP container type {typ}")
    raise RuntimeError("PTP response not received within read limit")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="0x080000a2")
    ap.add_argument("-o", "--out", default=str(HERE.parent / "out" / "config_0x9421.bin"))
    ap.add_argument("--max", type=int, default=32 << 20)
    ap.add_argument("--skip-baseline", action="store_true")
    ap.add_argument("--no-close", action="store_true")
    a = ap.parse_args(argv)
    try:
        tag = int(a.tag, 0)
        ptp.validate_request(0x9421, (tag,))
        if a.max <= 0:
            raise ValueError("--max must be positive")
        outp = Path(a.out)
        if outp.exists():
            raise ValueError("refusing to overwrite an existing capture")
    except ValueError as exc:
        ap.error(str(exc))

    try:
        svc, ep_out, ep_in, ep_ev = ptp.open_dev()
    except (RuntimeError, OSError) as exc:
        ap.exit(1, f"ERROR: {exc}\n")
    try:
        for ep in (ep_out, ep_in):
            setto(svc, ep)

        print("\n[0] CloseSession (清理残留会话)")
        send_required(svc, ep_out, 0x1003, (), 1)
        collect(svc, ep_in, max_bytes=4096, verbose=False)

        print("\n[1] GetDeviceInfo")
        send_required(svc, ep_out, 0x1001, (), 2)
        collect(svc, ep_in, max_bytes=1 << 20, verbose=False)

        print("\n[2] OpenSession")
        send_required(svc, ep_out, 0x1002, (1,), 3)
        _, r, _ = collect(svc, ep_in, max_bytes=4096, verbose=True)

        if not a.skip_baseline:
            print("\n[3] GetStorageIDs")
            send_required(svc, ep_out, 0x1004, (), 4)
            collect(svc, ep_in, max_bytes=1 << 20, verbose=False)
            print("\n[4] GetSyncList 0x9104")
            send_required(svc, ep_out, 0x9104, (), 5)
            collect(svc, ep_in, max_bytes=1 << 20, verbose=False)

        print(f"\n[5] 0x9421 dump tag={tag:#010x}")
        send_required(svc, ep_out, 0x9421, (tag,), 6)
        payload, resp, raw = collect(svc, ep_in, max_bytes=a.max,
                                     expected_data_code=0x9421, expected_tid=6)
        if not resp or resp["code"] != 0x2001 or not payload:
            raise ValueError("configuration transfer incomplete or unsuccessful; capture not saved")

        outp.parent.mkdir(parents=True, exist_ok=True)
        with outp.open("xb") as stream:
            try:
                stream.write(payload)
            except BaseException:
                stream.close()
                outp.unlink()
                raise
        print(f"\n[+] {len(payload):,} 字节 -> {outp}  (raw 收 {raw:,}B)")
        if payload:
            print(f"    head {payload[:32].hex()}")
            print(f"    tail {payload[-32:].hex()}")
        if resp:
            print(f"    response {resp['code']:#06x} {ptp.RESP_CODE.get(resp['code'],'')}")

        if not a.no_close:
            print("\n[6] CloseSession")
            send_required(svc, ep_out, 0x1003, (), 7)
            collect(svc, ep_in, max_bytes=4096, verbose=False)
    except (ValueError, RuntimeError, OSError) as exc:
        ap.exit(1, f"ERROR: {exc}\n")
    finally:
        svc.close()


if __name__ == "__main__":
    main()
