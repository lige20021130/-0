import tempfile
import unittest
from pathlib import Path

from src.utils.safe_path import has_non_ascii_path, has_risky_unicode, materialize_safe_working_copy, needs_safe_copy


class SafePathTest(unittest.TestCase):
    def test_non_ascii_path_detected(self) -> None:
        path = r"C:\Users\lcl\Desktop\老师发的文献\sample.pdf"
        self.assertTrue(has_non_ascii_path(path))
        self.assertTrue(needs_safe_copy(path))

    def test_risky_unicode_detected(self) -> None:
        path = r"C:\tmp\human–AI.pdf"
        self.assertTrue(has_risky_unicode(path))
        self.assertTrue(needs_safe_copy(path))

    def test_safe_copy_reused(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            source = Path(tempdir) / "input.pdf"
            source.write_bytes(b"%PDF-1.4\n%mock\n")
            work_root = Path(tempdir) / "artifacts"

            working_1, meta_1 = materialize_safe_working_copy(str(source), "paper-1", str(work_root))
            working_2, meta_2 = materialize_safe_working_copy(str(source), "paper-1", str(work_root))

            self.assertEqual(working_1, working_2)
            self.assertFalse(meta_1["reused"])
            self.assertTrue(meta_2["reused"])


if __name__ == "__main__":
    unittest.main()
