"""Pure offline regressions; every USB open/transfer and network path is mocked.

Run: python3 -m unittest discover -s analysis/s1m2_v15_tools -p test_usb_tools.py -v
The install-success fixture temporarily substitutes its own digest; no upstream
backend is downloaded, imported, installed in .backend, or executed.
"""
import contextlib
import hashlib
import io
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import backend
import dump9421
import ptp
import svc2370


def forbidden(*args, **kwargs):
    raise AssertionError("unmocked USB/network/backend operation attempted")


def block_reply(data=b"\x00" * svc2370.BLOCK):
    assert len(data) == svc2370.BLOCK
    frame = bytearray(b"\x01\x00\xff\x05" + data + b"\x00\x00")
    frame[-2] = sum(frame[1:-2]) & 0xFF
    return bytes(frame)


def ptp_container(typ, code, tid, data=b""):
    return struct.pack("<IHHI", 12 + len(data), typ, code, tid) + data


def service(replies=()):
    return types.SimpleNamespace(usb=object(), close=mock.Mock(),
                                 exchange=mock.Mock(side_effect=list(replies)))


class OfflineTest(unittest.TestCase):
    def patch(self, obj, name, **kwargs):
        patcher = mock.patch.object(obj, name, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def setUp(self):
        self.open_ptp = self.patch(ptp, "open_dev", side_effect=forbidden)
        self.open_svc = self.patch(svc2370, "open_service", side_effect=forbidden)
        self.ptp_exchange = self.patch(ptp, "exchange", side_effect=forbidden)
        self.patch(ptp, "load_backend", side_effect=forbidden)
        self.patch(svc2370, "load_backend", side_effect=forbidden)
        self.patch(ptp, "reset_pipes", side_effect=forbidden)
        self.patch(dump9421, "read_raw", side_effect=forbidden)
        self.patch(dump9421, "send_cmd", side_effect=forbidden)
        self.patch(dump9421, "setto", side_effect=forbidden)
        self.patch(backend, "urlopen", side_effect=forbidden)
        self.patch(backend.importlib.util, "spec_from_file_location", side_effect=forbidden)
        self.output = io.StringIO()
        redirect = contextlib.ExitStack()
        redirect.enter_context(contextlib.redirect_stdout(self.output))
        redirect.enter_context(contextlib.redirect_stderr(self.output))
        self.addCleanup(redirect.close)


class BackendTests(OfflineTest):
    def test_help_without_backend_on_non_windows(self):
        # A fresh interpreter proves that even module import and --help need no
        # s5svc import. The captured loader raises before any backend could run.
        code = r'''
import importlib, pathlib, sys
sys.path.insert(0, sys.argv[1])
import ctypes, ctypes.wintypes
sys.platform = "linux"
sys.modules["s5svc"] = None
import backend
backend.BACKEND_FILE = pathlib.Path("/missing/offline-test/s5svc.py")
def fail(*a, **kw):
    raise AssertionError("help attempted a backend load")
backend.load = fail
for name in ("backend", "ptp", "svc2370", "dump9421"):
    module = importlib.import_module(name)
    try:
        module.main(["--help"])
    except SystemExit as exc:
        assert exc.code == 0, (name, exc.code)
    else:
        raise AssertionError((name, "help did not exit"))
assert sys.modules["s5svc"] is None
'''
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, "-c", code, str(HERE)],
                                    cwd=directory, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count("usage:"), 4)

    def test_install_hash_failure_preserves_old_file_and_creates_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "existing.py"
            target.write_bytes(b"original backend")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                backend.install(b"untrusted replacement", target)
            self.assertEqual(target.read_bytes(), b"original backend")
            missing = Path(directory) / "not-created" / "s5svc.py"
            with self.assertRaises(ValueError):
                backend.install(b"invalid", missing)
            self.assertFalse(missing.parent.exists())

    def test_install_checked_fixture_does_not_execute_it(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "executed"
            fixture = f"from pathlib import Path\nPath({str(marker)!r}).touch()\n".encode()
            target = Path(directory) / "install" / "s5svc.py"
            with mock.patch.object(backend, "SHA256", hashlib.sha256(fixture).hexdigest()):
                self.assertEqual(backend.install(fixture, target), target)
            self.assertEqual(target.read_bytes(), fixture)
            self.assertFalse(marker.exists())

    def test_install_cli_source_and_download_use_checked_bytes_without_execution(self):
        real_install = backend.install
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "executed"
            fixture = f"from pathlib import Path\nPath({str(marker)!r}).touch()\n".encode()
            source = Path(directory) / "source.py"
            source.write_bytes(fixture)
            for arguments in (["--source", str(source)], ["--install"]):
                with self.subTest(arguments=arguments):
                    target = Path(directory) / "installed" / "s5svc.py"
                    with mock.patch.object(backend, "SHA256", hashlib.sha256(fixture).hexdigest()), \
                            mock.patch.object(backend, "install", side_effect=lambda data: real_install(data, target)), \
                            mock.patch.object(backend, "urlopen", return_value=io.BytesIO(fixture)) as download:
                        self.assertEqual(backend.main(arguments), 0)
                    self.assertEqual(target.read_bytes(), fixture)
                    self.assertFalse(marker.exists())
                    if arguments == ["--install"]:
                        download.assert_called_once_with(backend.URL, timeout=30)
                    else:
                        download.assert_not_called()
            backend.importlib.util.spec_from_file_location.assert_not_called()

    def test_install_cli_hash_failure_preserves_old_file(self):
        real_install = backend.install
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "s5svc.py"
            source = Path(directory) / "invalid.py"
            target.write_bytes(b"existing dependency")
            source.write_bytes(b"incorrect download")
            with mock.patch.object(backend, "install", side_effect=lambda data: real_install(data, target)):
                with self.assertRaises(SystemExit) as caught:
                    backend.main(["--source", str(source)])
            self.assertEqual(caught.exception.code, 1)
            self.assertEqual(target.read_bytes(), b"existing dependency")

    def test_loader_rejects_bad_hash_before_import(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "s5svc.py"
            target.write_bytes(b"raise AssertionError('must never execute')\n")
            with mock.patch.object(backend, "BACKEND_FILE", target), \
                    mock.patch.object(sys, "platform", "win32"):
                with self.assertRaisesRegex(RuntimeError, "SHA-256 mismatch"):
                    backend.load()
            backend.importlib.util.spec_from_file_location.assert_not_called()

    def test_loader_rejects_non_windows_before_import(self):
        with mock.patch.object(sys, "platform", "linux"):
            with self.assertRaisesRegex(RuntimeError, "require Windows"):
                backend.load()
        backend.importlib.util.spec_from_file_location.assert_not_called()


class PTPTests(OfflineTest):
    def test_forbidden_requests_and_invalid_9421_shapes_rejected_before_open(self):
        cases = [["cmd", hex(code), "0"] for code in (0x9422, 0x9423, 0x9406)]
        cases += [["cmd", "0x9421", *params] for params in (
            [], ["0x080000a3"], ["0x80000000"], ["0x080000a2", "1024"],
            ["-1"], ["0x100000000"],
        )]
        for args in cases:
            with self.subTest(args=args), self.assertRaises(SystemExit) as caught:
                ptp.main(args)
            self.assertNotEqual(caught.exception.code, 0)
        self.open_ptp.assert_not_called()
        self.ptp_exchange.assert_not_called()

    def test_vendor_blocked_even_at_container_constructor(self):
        for code in (0x9422, 0x9423, 0x9406):
            with self.subTest(code=code), self.assertRaises(ValueError):
                ptp.cmd_container(code, 1, ())

    def test_probe_sends_only_exact_query_allowlist(self):
        camera = service()
        sent = []

        def exchange(_camera, ep_out, ep_in, code, params=(), **kwargs):
            self.assertIs(_camera, camera)
            self.assertEqual((ep_out, ep_in), (1, 0x81))
            ptp.validate_request(code, params)
            sent.append((code, tuple(params)))
            return [{"type": "response", "code": 0x2001, "tid": kwargs["tid"], "params": b""}]

        with mock.patch.object(ptp, "open_dev", return_value=(camera, 1, 0x81, 0x82)), \
                mock.patch.object(ptp, "exchange", side_effect=exchange), \
                mock.patch.object(ptp, "reset_pipes"):
            self.assertEqual(ptp.main(["probe"]), 0)
        self.assertEqual(sent, [(0x1002, (1,)), (0x1001, ()), (0x1004, ())])
        camera.close.assert_called_once_with()


class ServiceTests(OfflineTest):
    def test_probe_is_one_ping_and_closes(self):
        camera = service([block_reply()])
        with mock.patch.object(svc2370, "open_service", return_value=camera):
            self.assertEqual(svc2370.main(["probe"]), 0)
        camera.exchange.assert_called_once_with(svc2370.fr(0, 0))
        camera.close.assert_called_once_with()

    def test_window_and_legacy_alias_write_exact_blocks(self):
        for command in ("window", "--window"):
            with self.subTest(command=command), tempfile.TemporaryDirectory() as directory:
                out = Path(directory) / "dump.bin"
                camera = service([block_reply(b"A" * 1024), block_reply(b"B" * 1024)])
                with mock.patch.object(svc2370, "open_service", return_value=camera):
                    self.assertEqual(svc2370.main([command, "0x8000000", "2048", str(out)]), 0)
                self.assertEqual(out.read_bytes(), b"A" * 1024 + b"B" * 1024)
                frames = [call.args[0] for call in camera.exchange.call_args_list]
                self.assertEqual(len(frames), 2)
                for index, frame in enumerate(frames):
                    self.assertEqual(frame[:4], b"\x01\x00\xff\x5c")
                    self.assertEqual(struct.unpack_from("<II", frame, 4),
                                     (0x8000000 + index * 1024, 0x8000000 + (index + 1) * 1024))
                    self.assertEqual(frame[-2:], bytes([sum(frame[1:-2]) & 0xff, 0]))
                camera.close.assert_called_once_with()

    def test_invalid_window_ranges_rejected_before_open(self):
        ranges = [(0x8000000, 1), (0x8000000, 1025), (0x8000000, 0),
                  (0x8000000, -1024), (0x8000001, 1024), (-1024, 1024),
                  (0xfffffc00, 1024), (0x100000000, 1024),
                  (0x8000000, 1 << 64), (0xc0000000, 1024),
                  (0x803fc00, 2048)]
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "not-created.bin"
            for start, length in ranges:
                with self.subTest(start=start, length=length), self.assertRaises(SystemExit):
                    svc2370.main(["window", str(start), str(length), str(out)])
            self.assertFalse(out.exists())
        self.open_svc.assert_not_called()

    def test_payload_rejects_short_checksum_header_and_terminator(self):
        good = block_reply(b"C" * 1024)
        bad_sum = bytearray(good)
        bad_sum[-2] ^= 1
        bad_header = bytearray(good)
        bad_header[3] = 0x36
        bad_header[-2] = sum(bad_header[1:-2]) & 0xff
        bad_end = good[:-1] + b"\x01"
        for frame in (good[:16], good[:262], bytes(bad_sum), bytes(bad_header), bad_end):
            with self.subTest(length=len(frame)), self.assertRaises(ValueError):
                svc2370.payload(frame)

    def test_failed_dump_deletes_partial_and_closes(self):
        bad_sum = bytearray(block_reply())
        bad_sum[-2] ^= 1
        for failure in (block_reply()[:16], bytes(bad_sum), RuntimeError("mock transfer failed")):
            with self.subTest(failure=repr(failure)[:40]), tempfile.TemporaryDirectory() as directory:
                out = Path(directory) / "partial.bin"
                camera = service([block_reply(b"A" * 1024), failure])
                with mock.patch.object(svc2370, "open_service", return_value=camera):
                    with self.assertRaises(SystemExit):
                        svc2370.main(["window", "0x8000000", "2048", str(out)])
                self.assertFalse(out.exists())
                self.assertEqual(camera.exchange.call_count, 2)
                camera.close.assert_called_once_with()

    def test_existing_dump_is_preserved_without_open_or_exchange(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "existing.bin"
            out.write_bytes(b"existing capture")
            with self.assertRaises(SystemExit):
                svc2370.main(["window", "0x8000000", "1024", str(out)])
            camera = service()
            with self.assertRaises(FileExistsError):
                svc2370.dump_window(camera, 0x8000000, 1024, out)
            self.assertEqual(out.read_bytes(), b"existing capture")
            camera.exchange.assert_not_called()
        self.open_svc.assert_not_called()


class Dump9421Tests(OfflineTest):
    def test_stream_reassembles_split_and_coalesced_ptp_containers(self):
        first, second = b"first configuration", bytes(range(128))
        wire = (ptp_container(2, 0x9421, 6, first) + ptp_container(2, 0x9421, 6, second)
                + ptp_container(3, 0x2001, 6, struct.pack("<I", 123)))
        cuts = [0, 1, 4, 6, 13, 29, 30, 41, 63, len(wire) - 7, len(wire)]
        fragmented = [wire[left:right] for left, right in zip(cuts, cuts[1:])]
        for chunks in ([wire], fragmented):
            with self.subTest(chunk_sizes=[len(chunk) for chunk in chunks]):
                with mock.patch.object(dump9421, "read_raw",
                                       side_effect=[(chunk, True, 0) for chunk in chunks]) as reader:
                    payload, response, received = dump9421.collect(object(), 0x81, verbose=False)
                self.assertEqual(payload, first + second)
                self.assertEqual(response, {"code": 0x2001, "tid": 6, "params": struct.pack("<I", 123)})
                self.assertEqual(received, len(wire))
                self.assertEqual(reader.call_count, len(chunks))

    def test_incomplete_data_container_is_not_a_payload(self):
        partial = ptp_container(2, 0x9421, 6, b"not complete")[:-1]
        with mock.patch.object(dump9421, "read_raw", side_effect=[(partial, True, 0), (b"", False, 31)]):
            with self.assertRaises((ValueError, RuntimeError)):
                dump9421.collect(object(), 0x81, verbose=False)

    def test_collect_rejects_empty_reads_and_transport_failures(self):
        for first in ((b"", True, 0), (b"", False, 31)):
            with self.subTest(first=first), \
                    mock.patch.object(dump9421, "read_raw", side_effect=[first, (b"", False, 31)]):
                with self.assertRaises((ValueError, RuntimeError)):
                    dump9421.collect(object(), 0x81, verbose=False)

    def test_collect_rejects_invalid_declared_lengths(self):
        for length in (0, 11, (64 << 20) + 1):
            header = struct.pack("<IHHI", length, 2, 0x9421, 6)
            with self.subTest(length=length), \
                    mock.patch.object(dump9421, "read_raw",
                                      side_effect=[(header, True, 0), (b"", False, 31)]):
                with self.assertRaises((ValueError, RuntimeError)):
                    dump9421.collect(object(), 0x81, verbose=False)

    def test_collect_rejects_declared_payload_over_max_before_more_reads(self):
        header = struct.pack("<IHHI", 12 + 17, 2, 0x9421, 6)
        with mock.patch.object(dump9421, "read_raw",
                               side_effect=[(header, True, 0), (b"", False, 31)]) as reader:
            with self.assertRaises((ValueError, RuntimeError)):
                dump9421.collect(object(), 0x81, max_bytes=16, verbose=False)
        self.assertEqual(reader.call_count, 1)

    def test_collect_rejects_aggregate_payload_over_max(self):
        wire = (ptp_container(2, 0x9421, 6, b"A" * 9)
                + ptp_container(2, 0x9421, 6, b"B" * 8)
                + ptp_container(3, 0x2001, 6))
        with mock.patch.object(dump9421, "read_raw", return_value=(wire, True, 0)):
            with self.assertRaises((ValueError, RuntimeError)):
                dump9421.collect(object(), 0x81, max_bytes=16, verbose=False)

    def test_collect_accepts_exact_max_and_waits_for_complete_response(self):
        data = b"A" * 16
        chunks = [(ptp_container(2, 0x9421, 6, data), True, 0),
                  (ptp_container(3, 0x2001, 6), True, 0)]
        with mock.patch.object(dump9421, "read_raw", side_effect=chunks) as reader:
            payload, response, received = dump9421.collect(object(), 0x81, max_bytes=16, verbose=False)
        self.assertEqual(payload, data)
        self.assertEqual(response, {"code": 0x2001, "tid": 6, "params": b""})
        self.assertEqual(received, 12 + len(data) + 12)
        self.assertEqual(reader.call_count, 2)

    def test_collect_rejects_truncated_response(self):
        response = ptp_container(3, 0x2001, 6)
        for partial in (response[:1], response[:-1],
                        ptp_container(2, 0x9421, 6, b"complete DATA") + response[:7]):
            with self.subTest(bytes=len(partial)), \
                    mock.patch.object(dump9421, "read_raw",
                                      side_effect=[(partial, True, 0), (b"", False, 31)]):
                with self.assertRaises((ValueError, RuntimeError)):
                    dump9421.collect(object(), 0x81, verbose=False)

    def test_collect_rejects_unexpected_data_code_and_transaction(self):
        for data_code, data_tid, response_tid in ((0x1001, 6, 6), (0x9421, 7, 6), (0x9421, 6, 7)):
            wire = (ptp_container(2, data_code, data_tid, b"configuration")
                    + ptp_container(3, 0x2001, response_tid))
            with self.subTest(data_code=data_code, data_tid=data_tid, response_tid=response_tid), \
                    mock.patch.object(dump9421, "read_raw", return_value=(wire, True, 0)):
                with self.assertRaises((ValueError, RuntimeError)):
                    dump9421.collect(object(), 0x81, verbose=False,
                                     expected_data_code=0x9421, expected_tid=6)

    def test_invalid_tag_and_limit_rejected_before_open(self):
        cases = [["--tag", tag] for tag in ("0x080000a3", "0x80000000", "-1", "0x100000000", "invalid")]
        cases += [["--max", "0"], ["--max", "-1"]]
        for args in cases:
            with self.subTest(args=args), self.assertRaises(SystemExit) as caught:
                dump9421.main(args)
            self.assertEqual(caught.exception.code, 2)
        self.open_ptp.assert_not_called()
        dump9421.send_cmd.assert_not_called()
        dump9421.read_raw.assert_not_called()

    def test_main_refuses_existing_output_before_usb_open(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "existing.bin"
            out.write_bytes(b"original configuration")
            with self.assertRaises((SystemExit, ValueError, RuntimeError, OSError)):
                dump9421.main(["--skip-baseline", "--no-close", "--out", str(out)])
            self.assertEqual(out.read_bytes(), b"original configuration")
        self.open_ptp.assert_not_called()
        dump9421.send_cmd.assert_not_called()
        dump9421.read_raw.assert_not_called()

    def test_main_requires_nonempty_data_and_successful_matching_response(self):
        payload = b"configuration"
        failures = {
            "no DATA": ptp_container(3, 0x2001, 6),
            "empty DATA": ptp_container(2, 0x9421, 6) + ptp_container(3, 0x2001, 6),
            "error response": ptp_container(2, 0x9421, 6, payload) + ptp_container(3, 0x2002, 6),
            "no response": ptp_container(2, 0x9421, 6, payload),
            "wrong DATA code": ptp_container(2, 0x1001, 6, payload) + ptp_container(3, 0x2001, 6),
            "wrong DATA tid": ptp_container(2, 0x9421, 7, payload) + ptp_container(3, 0x2001, 6),
            "wrong response tid": ptp_container(2, 0x9421, 6, payload) + ptp_container(3, 0x2001, 7),
            "truncated response": ptp_container(2, 0x9421, 6, payload) + ptp_container(3, 0x2001, 6)[:-1],
        }
        for name, wire in failures.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                out = Path(directory) / "must-not-exist.bin"
                camera = service()
                chunks = [(ptp_container(3, 0x2001, tid), True, 0) for tid in (1, 2, 3)]
                chunks += [(wire, True, 0), (b"", False, 31)]
                with mock.patch.object(ptp, "open_dev", return_value=(camera, 1, 0x81, 0x82)), \
                        mock.patch.object(dump9421, "setto"), \
                        mock.patch.object(dump9421, "send_cmd", return_value=True), \
                        mock.patch.object(dump9421, "read_raw", side_effect=chunks):
                    with self.assertRaises((SystemExit, ValueError, RuntimeError, OSError)):
                        dump9421.main(["--skip-baseline", "--no-close", "--out", str(out)])
                self.assertFalse(out.exists())
                camera.close.assert_called_once_with()

    def test_main_failed_command_does_not_write_output(self):
        camera = service()
        chunks = [(ptp_container(3, 0x2001, tid), True, 0) for tid in (1, 2, 3)]
        chunks.append((ptp_container(2, 0x9421, 6, b"stale configuration")
                       + ptp_container(3, 0x2001, 6), True, 0))
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "failed.bin"
            with mock.patch.object(ptp, "open_dev", return_value=(camera, 1, 0x81, 0x82)), \
                    mock.patch.object(dump9421, "setto"), \
                    mock.patch.object(dump9421, "send_cmd", side_effect=[True, True, True, False]), \
                    mock.patch.object(dump9421, "read_raw", side_effect=chunks) as reader:
                with self.assertRaises((SystemExit, ValueError, RuntimeError, OSError)):
                    dump9421.main(["--skip-baseline", "--no-close", "--out", str(out)])
            self.assertFalse(out.exists())
            self.assertEqual(reader.call_count, 3)
        camera.close.assert_called_once_with()

    def test_main_saves_segmented_configuration_using_mock_transport(self):
        data = bytes(range(256)) * 3
        wire = ptp_container(2, 0x9421, 6, data) + ptp_container(3, 0x2001, 6)
        chunks = [ptp_container(3, 0x2001, tid) for tid in (1, 2, 3)]
        chunks += [wire[:3], wire[3:17], wire[17:257], wire[257:]]
        camera = service()
        sent = []

        def send(_camera, endpoint, code, params, tid):
            self.assertIs(_camera, camera)
            self.assertEqual(endpoint, 1)
            ptp.validate_request(code, params)
            sent.append((code, params, tid))
            return True

        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "configuration.bin"
            with mock.patch.object(ptp, "open_dev", return_value=(camera, 1, 0x81, 0x82)), \
                    mock.patch.object(dump9421, "setto"), \
                    mock.patch.object(dump9421, "send_cmd", side_effect=send), \
                    mock.patch.object(dump9421, "read_raw", side_effect=[(chunk, True, 0) for chunk in chunks]):
                dump9421.main(["--skip-baseline", "--no-close", "--out", str(out)])
            self.assertEqual(out.read_bytes(), data)
        self.assertEqual(sent, [(0x1003, (), 1), (0x1001, (), 2), (0x1002, (1,), 3),
                                (0x9421, (0x080000a2,), 6)])
        camera.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
