"""Synthetic UPD-v2 parser regressions; no firmware execution or device access."""
import argparse
import contextlib
import hashlib
import io
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

import upd_tool as upd


FIRST_REL = 0x800


def u32(data, offset, value):
    struct.pack_into("<I", data, offset, value)


def crc(data):
    u32(data, upd.CRC_OFF, zlib.crc32(data[upd.HEADER_BASE:]) & 0xFFFFFFFF)
    return data


def fixture():
    rows = (("empty0", b"", 2, FIRST_REL),
            ("stored", b"ABCD", 2, FIRST_REL),
            ("protected", b"WXYZ", 3, FIRST_REL + 4),
            ("empty1", b"", 2, FIRST_REL + 8))
    data = bytearray(upd.HEADER_BASE + FIRST_REL + 8)
    data[:4] = upd.MAGIC
    for offset in (0x04, 0x08, 0x38):
        u32(data, offset, upd.HEADER_BASE)
    data[0x0C:0x12] = b"MC8243"
    u32(data, 0x34, 3)
    u32(data, upd.SIZE_OFF, len(data) - upd.HEADER_BASE)
    data[upd.SEC_OFF:upd.SEC_OFF + 10] = b"panasonic\0"
    data[upd.INNER_OFF:upd.INNER_OFF + 0x40] = data[:0x40]
    u32(data, upd.INNER_OFF + 0x40, FIRST_REL)
    u32(data, upd.INNER_OFF + 0x44, 8)
    u32(data, upd.COUNT_OFF, len(rows))
    for index, (name, payload, flags, rel) in enumerate(rows):
        entry = upd.DIR_OFF + index * upd.ENTRY_SIZE
        data[entry:entry + len(name)] = name.encode("ascii")
        struct.pack_into("<4I", data, entry + 12, rel, len(payload), 0xDEADBEEF, flags)
        digest = hashlib.sha256(payload).digest() if flags == 2 else b"\x77" * 32
        data[entry + 28:entry + 60] = digest
        absolute = upd.HEADER_BASE + rel
        data[absolute:absolute + len(payload)] = payload
    return crc(data)


class UpdTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "fixture.bin"

    def parse(self, data):
        self.path.write_bytes(data)
        return upd.parse(self.path)

    def verify(self, data):
        self.path.write_bytes(data)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = upd.cmd_verify(argparse.Namespace(input=str(self.path)))
        return result, output.getvalue()

    def test_valid_package_preserves_empty_entries_and_raw_destination(self):
        data, entries = self.parse(fixture())
        self.assertEqual(len(entries), 4)
        self.assertEqual([e["size"] for e in entries], [0, 4, 4, 0])
        self.assertEqual(entries[0]["abs"], entries[1]["abs"])
        self.assertEqual(entries[3]["abs"], len(data))
        self.assertEqual(entries[1]["blob"], b"ABCD")
        self.assertTrue(all(e["dest"] == 0xDEADBEEF for e in entries))

    def test_versions_are_not_hardcoded_or_required_to_match(self):
        data = fixture()
        u32(data, 0x1C, 0x01900190)
        u32(data, upd.INNER_OFF + 0x1C, 0x01400140)
        self.assertEqual(len(self.parse(crc(data))[1]), 4)

    def test_directory_order_need_not_equal_payload_order(self):
        data = fixture()
        first = upd.DIR_OFF + upd.ENTRY_SIZE
        second = first + upd.ENTRY_SIZE
        left = bytes(data[first:second])
        data[first:second] = data[second:second + upd.ENTRY_SIZE]
        data[second:second + upd.ENTRY_SIZE] = left
        entries = self.parse(crc(data))[1]
        self.assertEqual(entries[1]["blob"], b"WXYZ")
        self.assertEqual(entries[2]["blob"], b"ABCD")

    def test_padding_between_payloads_is_not_treated_as_component_bytes(self):
        data = fixture()
        data.extend(b"\0" * 4)
        for base in (0, upd.INNER_OFF):
            u32(data, base + upd.SIZE_OFF, len(data) - upd.HEADER_BASE)
        u32(data, upd.DIR_OFF + 2 * upd.ENTRY_SIZE + 12, FIRST_REL + 8)
        u32(data, upd.DIR_OFF + 3 * upd.ENTRY_SIZE + 12, FIRST_REL + 12)
        data[upd.HEADER_BASE + FIRST_REL + 8:] = b"WXYZ"
        entries = self.parse(crc(data))[1]
        self.assertEqual(sum(e["size"] for e in entries), 8)
        self.assertEqual(entries[2]["blob"], b"WXYZ")

    def test_truncated_headers_are_rejected_cleanly(self):
        for size in (0, 4, upd.HEADER_BASE, upd.DIR_OFF - 1):
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, "truncated UPD headers"):
                self.parse(fixture()[:size])

    def test_outer_and_inner_magic_are_checked(self):
        for base in (0, upd.INNER_OFF):
            data = fixture()
            data[base:base + 4] = b"NOPE"
            with self.subTest(base=base), self.assertRaises(ValueError):
                self.parse(data)

    def test_header_layout_fields_are_checked(self):
        for base in (0, upd.INNER_OFF):
            for offset in (0x04, 0x08, 0x38):
                data = fixture()
                u32(data, base + offset, 0x100)
                with self.subTest(base=base, offset=offset), self.assertRaisesRegex(ValueError, "header field"):
                    self.parse(data)

    def test_selector_is_checked_in_both_headers(self):
        for base in (0, upd.INNER_OFF):
            data = fixture()
            u32(data, base + 0x34, 99)
            with self.subTest(base=base), self.assertRaisesRegex(ValueError, "selector"):
                self.parse(data)

    def test_declared_body_sizes_match_actual_file_length(self):
        for base in (0, upd.INNER_OFF):
            data = fixture()
            u32(data, base + upd.SIZE_OFF, len(data) - upd.HEADER_BASE + 1)
            with self.subTest(base=base), self.assertRaisesRegex(ValueError, "body size"):
                self.parse(data)

    def test_appended_bytes_are_not_silently_accepted(self):
        with self.assertRaisesRegex(ValueError, "body size"):
            self.parse(fixture() + b"extra")

    def test_directory_count_must_fit_complete_records(self):
        for count in (0, 0xFFFFFFFF):
            data = fixture()
            u32(data, upd.COUNT_OFF, count)
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, "directory"):
                self.parse(data)

    def test_first_payload_cannot_overlap_directory_or_exceed_eof(self):
        for relative in (upd.DIR_OFF - upd.HEADER_BASE, 0xFFFFFFFF):
            data = fixture()
            u32(data, upd.INNER_OFF + 0x40, relative)
            with self.subTest(relative=relative), self.assertRaisesRegex(ValueError, "first payload offset"):
                self.parse(data)

    def test_inner_first_payload_must_match_first_nonempty_range(self):
        data = fixture()
        u32(data, upd.INNER_OFF + 0x40, FIRST_REL - 1)
        with self.assertRaisesRegex(ValueError, "first payload offset differs"):
            self.parse(data)

    def test_inner_component_total_is_checked(self):
        data = fixture()
        u32(data, upd.INNER_OFF + 0x44, 7)
        with self.assertRaisesRegex(ValueError, "component-size total"):
            self.parse(data)

    def test_all_flags_share_payload_range_checks(self):
        for index in (0, 1, 2, 3):
            for relative in (0, 0xFFFFFFFF):
                data = fixture()
                u32(data, upd.DIR_OFF + index * upd.ENTRY_SIZE + 12, relative)
                with self.subTest(index=index, relative=relative), self.assertRaisesRegex(ValueError, "payload range"):
                    self.parse(data)

    def test_nonempty_payload_end_must_fit_eof(self):
        data = fixture()
        u32(data, upd.DIR_OFF + 2 * upd.ENTRY_SIZE + 16, 5)
        with self.assertRaisesRegex(ValueError, "payload range"):
            self.parse(data)

    def test_overlapping_payloads_are_rejected(self):
        data = fixture()
        u32(data, upd.DIR_OFF + 2 * upd.ENTRY_SIZE + 12, FIRST_REL + 2)
        with self.assertRaisesRegex(ValueError, "payload ranges overlap"):
            self.parse(data)

    def test_unknown_flags_are_rejected(self):
        for flags in (0, 1, 4, 0xFFFFFFFF):
            data = fixture()
            u32(data, upd.DIR_OFF + 2 * upd.ENTRY_SIZE + 24, flags)
            with self.subTest(flags=flags), self.assertRaisesRegex(ValueError, "unsupported flags"):
                self.parse(data)

    def test_verify_reports_limited_checks_and_flags3_unverified(self):
        result, output = self.verify(fixture())
        self.assertEqual(result, 0)
        self.assertIn("structure, CRC32 and flags=2 stored-byte digests PASS", output)
        self.assertIn("[N/A] 02 protected", output)
        self.assertIn("raw-digest-match=False", output)
        self.assertIn("device acceptance", output)

    def test_flags3_raw_digest_match_is_still_not_verified(self):
        data = fixture()
        entry = upd.DIR_OFF + 2 * upd.ENTRY_SIZE
        data[entry + 28:entry + 60] = hashlib.sha256(b"WXYZ").digest()
        result, output = self.verify(crc(data))
        self.assertEqual(result, 0)
        self.assertIn("[N/A] 02 protected", output)
        self.assertIn("raw-digest-match=True", output)
        self.assertNotIn("[OK] 02 protected", output)

    def test_empty_flags3_digest_is_still_not_verified(self):
        data = fixture()
        u32(data, upd.DIR_OFF + 24, 3)
        result, output = self.verify(crc(data))
        self.assertEqual(result, 0)
        self.assertIn("[N/A] 00 empty0", output)

    def test_crc_mismatch_fails_verify(self):
        data = fixture()
        data[upd.CRC_OFF] ^= 1
        result, output = self.verify(data)
        self.assertEqual(result, 1)
        self.assertIn("[FAIL] outer crc32", output)
        self.assertIn("RESULT: INCONSISTENT", output)

    def test_flags2_digest_mismatch_fails_even_with_valid_crc(self):
        data = fixture()
        data[upd.HEADER_BASE + FIRST_REL] ^= 1
        result, output = self.verify(crc(data))
        self.assertEqual(result, 1)
        self.assertIn("[FAIL] 01 stored", output)
        self.assertIn("RESULT: INCONSISTENT", output)

    def test_verify_cannot_skip_invalid_flags3_structure(self):
        data = fixture()
        u32(data, upd.DIR_OFF + 2 * upd.ENTRY_SIZE + 12, 0xFFFFFFFF)
        with self.assertRaisesRegex(ValueError, "payload range"):
            self.verify(crc(data))


if __name__ == "__main__":
    unittest.main()
