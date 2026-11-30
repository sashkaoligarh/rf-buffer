import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.build_windows import release_version


class ReleaseVersionTests(unittest.TestCase):
    def test_local_ci_and_rerun_versions_share_project_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "pyproject.toml").write_text('[project]\nversion = "2.4.3"\n', encoding="utf-8")
            with patch("tools.build_windows.ROOT", root):
                self.assertEqual(release_version(), "2.4.3")
                self.assertEqual(release_version("17.1"), "2.4.3-build.17.1")
                self.assertEqual(release_version("17.2"), "2.4.3-build.17.2")

    def test_build_id_cannot_escape_paths_or_outputs(self):
        for build_id in ("", "0.1", "1.0", "../other", "1.1\ntag=wrong", "1", "1.1-beta"):
            with self.subTest(build_id=build_id), self.assertRaises(ValueError):
                release_version(build_id)


if __name__ == "__main__":
    unittest.main()
