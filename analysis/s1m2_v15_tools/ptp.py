"""ptp.py — S1M2 的 PTP 客户端（04DA:2382，WinUSB 后可用）。

作者历史记录（2026-11-23；本次修复未重验设备）：
  iface class=0x06/0x01/0x01 (Still Image / PTP)，EP 0x01 bulk OUT / 0x81 bulk IN / 0x82 interrupt
  OpenSession  -> 12 00 00 00 03 00 01 20 01 00 00 00      (type=3 response, code=0x2001 OK)
  GetDeviceInfo-> 245 字节 data 容器 type=2 code=0x1001

注意：读 0x82（event）超时会 wedge 端点，因此默认**不读** event；需要读时先 ResetPipe。

用法：
    python analysis/s1m2_v15_tools/ptp.py info
    python analysis/s1m2_v15_tools/ptp.py probe                 # 仅查询设备信息及存储 ID
    python analysis/s1m2_v15_tools/ptp.py cmd 0x1001
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import struct
import time

from backend import load as load_backend

PID = 0x2382
S = W = QIS = QP = ABORT = RESET = None


class USB_INTERFACE_DESCRIPTOR(ctypes.Structure):
    _fields_ = [("bLength", ctypes.c_ubyte), ("bDescriptorType", ctypes.c_ubyte),
                ("bInterfaceNumber", ctypes.c_ubyte), ("bAlternateSetting", ctypes.c_ubyte),
                ("bNumEndpoints", ctypes.c_ubyte), ("bInterfaceClass", ctypes.c_ubyte),
                ("bInterfaceSubClass", ctypes.c_ubyte), ("bInterfaceProtocol", ctypes.c_ubyte),
                ("iInterface", ctypes.c_ubyte)]


class WINUSB_PIPE_INFORMATION(ctypes.Structure):
    _fields_ = [("PipeType", ctypes.c_int), ("PipeId", ctypes.c_ubyte),
                ("MaximumPacketSize", ctypes.c_ushort), ("Interval", ctypes.c_ubyte)]


def initialize_backend(pid):
    global S, W, QIS, QP, ABORT, RESET
    S = load_backend()
    S.VID, S.PID = 0x04DA, pid
    S.EP_OUT, S.EP_IN = 0x01, 0x81
    W = S.winusb
    QIS = W.WinUsb_QueryInterfaceSettings
    QIS.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.POINTER(USB_INTERFACE_DESCRIPTOR)]
    QIS.restype = wt.BOOL
    QP = W.WinUsb_QueryPipe
    QP.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_ubyte, ctypes.POINTER(WINUSB_PIPE_INFORMATION)]
    QP.restype = wt.BOOL
    ABORT = W.WinUsb_AbortPipe
    ABORT.argtypes = [ctypes.c_void_p, ctypes.c_ubyte]
    ABORT.restype = wt.BOOL
    RESET = W.WinUsb_ResetPipe
    RESET.argtypes = [ctypes.c_void_p, ctypes.c_ubyte]
    RESET.restype = wt.BOOL


# These exact request shapes are the only ones exposed by the query clients.
# Opening/closing sessions and USB host writes still change protocol state.
QUERY_REQUESTS = {0x1001: {()}, 0x1002: {(1,)}, 0x1003: {()},
                  0x1004: {()}, 0x9104: {()},
                  0x9421: {(0x080000a2,), (0x080000a1,), (0,)}}


def validate_request(code, params=()):
    if tuple(params) not in QUERY_REQUESTS.get(code, set()):
        raise ValueError(f"request {code:#06x} with parameters {tuple(params)} is outside the query allowlist")

RESP_CODE = {
    0x2000: "Undefined", 0x2001: "OK", 0x2002: "GeneralError", 0x2003: "SessionNotOpen",
    0x2004: "InvalidTransactionID", 0x2005: "OperationNotSupported", 0x2006: "ParameterNotSupported",
    0x2007: "IncompleteTransfer", 0x2008: "InvalidStorageId", 0x2009: "InvalidObjectHandle",
    0x200A: "DevicePropNotSupported", 0x200B: "InvalidObjectFormatCode",
    0x2019: "DeviceBusy", 0x201D: "InvalidParentObject", 0x2020: "DevicePropNotSupported2",
}


def setto(svc, ep, ms):
    t = wt.ULONG(ms)
    W.WinUsb_SetPipePolicy(svc.usb, ep, S.PIPE_TRANSFER_TIMEOUT, ctypes.sizeof(t), ctypes.byref(t))


def reset_pipes(svc, eps=(0x01, 0x81, 0x82)):
    for ep in eps:
        try:
            ABORT(svc.usb, ep)
            RESET(svc.usb, ep)
        except Exception:
            pass


def open_dev(pid=PID):
    initialize_backend(pid)
    svc = S.Service(settle=0.01)
    ifd = USB_INTERFACE_DESCRIPTOR()
    if not QIS(svc.usb, 0, ctypes.byref(ifd)):
        svc.close()
        raise RuntimeError("QueryInterfaceSettings failed")
    pipes = []
    for i in range(ifd.bNumEndpoints):
        pi = WINUSB_PIPE_INFORMATION()
        if QP(svc.usb, 0, i, ctypes.byref(pi)):
            pipes.append(pi)
    print(f"iface class={ifd.bInterfaceClass:#04x}/{ifd.bInterfaceSubClass:#04x}/"
          f"{ifd.bInterfaceProtocol:#04x} nEP={ifd.bNumEndpoints}")
    for p in pipes:
        kind = {0: "Control", 1: "Iso", 2: "Bulk", 3: "Interrupt"}.get(p.PipeType, p.PipeType)
        print(f"  ep {p.PipeId:#04x} {kind:<9} maxpkt={p.MaximumPacketSize} interval={p.Interval}")
    ep_out = next((p.PipeId for p in pipes if p.PipeType == 2 and not (p.PipeId & 0x80)), 0x01)
    ep_in = next((p.PipeId for p in pipes if p.PipeType == 2 and (p.PipeId & 0x80)), 0x81)
    ep_ev = next((p.PipeId for p in pipes if p.PipeType == 3 and (p.PipeId & 0x80)), None)
    for ep in (ep_out, ep_in):     # 不设 ep_ev 的超时，避免误用
        setto(svc, ep, 3000)
    return svc, ep_out, ep_in, ep_ev


def cmd_container(code, tid, params=()):
    validate_request(code, params)
    body = struct.pack("<HHI", 1, code, tid) + b"".join(struct.pack("<I", p) for p in params)
    return struct.pack("<I", len(body) + 4) + body


def parse(data):
    if len(data) < 12:
        return None
    ln, typ, code, tid = struct.unpack_from("<IHHI", data, 0)
    ln = min(ln, len(data))
    if typ == 3:
        return {"type": "response", "code": code, "tid": tid, "params": data[12:ln]}
    if typ == 2:
        return {"type": "data", "code": code, "payload": data[12:ln]}
    return {"type": typ, "code": code, "tid": tid}


def exchange(svc, ep_out, ep_in, code, params=(), tid=1, extra=None, read_len=8192,
             read_event=False, verbose=True):
    if extra is not None or read_event:
        raise ValueError("data-out and event reads are not supported by this query client")
    frame = cmd_container(code, tid, params)
    buf = ctypes.create_string_buffer(frame, len(frame))
    wr = wt.ULONG(0)
    ok = W.WinUsb_WritePipe(svc.usb, ep_out, buf, len(frame), ctypes.byref(wr), None)
    ew = 0 if ok else ctypes.get_last_error()
    if verbose:
        print(f"  cmd {code:#06x} tid={tid} params={list(params)} write ok={ok} err={ew}")
    if not ok:
        return None
    if extra:
        eb = ctypes.create_string_buffer(bytes(extra), len(extra))
        wr2 = wt.ULONG(0)
        ok2 = W.WinUsb_WritePipe(svc.usb, ep_out, eb, len(extra), ctypes.byref(wr2), None)
        if verbose:
            print(f"    data-out ok={ok2} wrote={wr2.value}")

    results = []
    for _ in range(4):
        time.sleep(0.02)
        rb = ctypes.create_string_buffer(read_len)
        got = wt.ULONG(0)
        okr = W.WinUsb_ReadPipe(svc.usb, ep_in, rb, read_len, ctypes.byref(got), None)
        er = 0 if okr else ctypes.get_last_error()
        if verbose:
            print(f"    bulk-in ok={okr} got={got.value} err={er}")
        if not okr or got.value == 0:
            break
        c = parse(rb.raw[:got.value])
        if c:
            results.append(c)
            if verbose:
                if c["type"] == "data":
                    print(f"      data {len(c['payload'])}B: {c['payload'][:48].hex()}")
                else:
                    nm = RESP_CODE.get(c["code"], hex(c["code"]))
                    print(f"      response code={c['code']:#06x} ({nm}) params={c['params'].hex()}")
            if c["type"] == "response":
                break
    return results


def last_response(results):
    if not results:
        return None
    for r in reversed(results):
        if r and r["type"] == "response":
            return r
    return None


def cmd_info(a):
    svc, ep_out, ep_in, ep_ev = open_dev()
    try:
        reset_pipes(svc, (ep_out, ep_in))
        print("\n[OpenSession]")
        r = exchange(svc, ep_out, ep_in, 0x1002, (1,), tid=1)
        print("\n[GetDeviceInfo]")
        r = exchange(svc, ep_out, ep_in, 0x1001, (), tid=2, read_len=8192)
        dv = next((x for x in (r or []) if x and x["type"] == "data"), None)
        if dv:
            txt = dv["payload"].decode("utf-16-le", "replace")
            print("  --- DeviceInfo (前 800 字符) ---")
            print("  " + txt[:800].replace("\n", "\n  "))
        print("\n[GetStorageIDs 0x1004]")
        exchange(svc, ep_out, ep_in, 0x1004, (), tid=3)
    finally:
        svc.close()


def cmd_probe(a):
    """Query device info and storage IDs, without sweeping vendor opcodes."""
    svc, ep_out, ep_in, ep_ev = open_dev()
    try:
        reset_pipes(svc, (ep_out, ep_in))
        print("\n[OpenSession]")
        exchange(svc, ep_out, ep_in, 0x1002, (1,), tid=1)
        trials = [(0x1001, ()), (0x1004, ())]
        tid = 10
        for code, params in trials:
            print(f"\n--- {code:#06x} {list(params)}")
            reset_pipes(svc, (ep_out, ep_in))
            exchange(svc, ep_out, ep_in, code, params, tid=tid, read_len=65536)
            tid += 1
    finally:
        svc.close()


def cmd_one(a):
    code = int(a[0], 0)
    params = tuple(int(x, 0) for x in a[1:6])
    validate_request(code, params)
    if code == 0x9421:
        raise ValueError("use dump9421.py for the streamed configuration response")
    svc, ep_out, ep_in, ep_ev = open_dev()
    try:
        reset_pipes(svc, (ep_out, ep_in))
        exchange(svc, ep_out, ep_in, 0x1002, (1,), tid=1)
        print(f"\n[{code:#06x} {list(params)}]")
        exchange(svc, ep_out, ep_in, code, params, tid=7, read_len=65536)
    finally:
        svc.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("info")
    sub.add_parser("probe", help="only GetDeviceInfo/GetStorageIDs; no vendor opcode sweep")
    command = sub.add_parser("cmd", help="only exact allowlisted query requests")
    command.add_argument("code")
    command.add_argument("params", nargs="*", metavar="PARAM")
    args = parser.parse_args(argv)
    try:
        if args.action == "info":
            cmd_info(None)
        elif args.action == "probe":
            cmd_probe(None)
        else:
            if len(args.params) > 5:
                parser.error("PTP permits at most five parameters")
            cmd_one([args.code, *args.params])
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(1, f"ERROR: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
