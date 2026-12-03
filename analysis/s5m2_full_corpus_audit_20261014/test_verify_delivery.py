"""Offline regressions for delivery file-set and content verification."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path, PureWindowsPath

from verify_delivery import selected, verify


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.rows = []
        for name, content in (("README.md", b"documentation"),
                              ("corpus_audit.py", b"synthetic source"),
                              ("results/check.json", b"{}")):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            self.rows.append({"path": name, "bytes": len(content),
                              "sha256": hashlib.sha256(content).hexdigest()})
        self.write_manifest(self.rows)

    def write_manifest(self, rows):
        (self.root / "delivery_manifest.json").write_text(
            json.dumps({"schema_version": 1, "files": rows}), encoding="utf-8")

    def test_windows_ordered_manifest_is_accepted(self):
        rows = sorted(self.rows, key=lambda row: PureWindowsPath(row["path"]))
        self.assertNotEqual([r["path"] for r in rows],
                            sorted(r["path"] for r in rows))
        self.write_manifest(rows)
        self.assertEqual(verify(self.root), 3)
        self.assertEqual([p.relative_to(self.root).as_posix() for p in selected(self.root)],
                         ["README.md", "corpus_audit.py", "results/check.json"])

    def test_manifest_order_does_not_change_file_set(self):
        self.write_manifest(list(reversed(self.rows)))
        self.assertEqual(verify(self.root), 3)

    def test_duplicate_manifest_path_is_rejected(self):
        self.write_manifest(self.rows + [self.rows[0]])
        with self.assertRaisesRegex(ValueError, "Duplicate delivery path"):
            verify(self.root)

    def test_missing_file_is_rejected(self):
        (self.root / "README.md").unlink()
        with self.assertRaisesRegex(ValueError, "Delivery file set differs"):
            verify(self.root)

    def test_extra_file_is_rejected(self):
        (self.root / "unexpected.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Delivery file set differs"):
            verify(self.root)

    def test_same_size_content_change_is_rejected(self):
        (self.root / "results/check.json").write_bytes(b"[]")
        with self.assertRaisesRegex(ValueError, "Delivery hash mismatch"):
            verify(self.root)

    def test_size_change_is_rejected(self):
        (self.root / "results/check.json").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "Delivery hash mismatch"):
            verify(self.root)

    def test_noncanonical_manifest_path_is_rejected(self):
        self.rows[0] = dict(self.rows[0], path="../README.md")
        self.write_manifest(self.rows)
        with self.assertRaisesRegex(ValueError, "Delivery file set differs"):
            verify(self.root)

    def test_symlink_outside_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as other:
            outside = Path(other) / "check.json"
            outside.write_bytes(b"{}")
            path = self.root / "results/check.json"
            path.unlink()
            try:
                path.symlink_to(outside)
            except (OSError, NotImplementedError) as error:
                self.skipTest("Symlink creation unavailable: " + str(error))
            with self.assertRaisesRegex(ValueError, "Delivery hash mismatch"):
                verify(self.root)


if __name__ == "__main__":
    unittest.main()
