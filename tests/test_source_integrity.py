"""Regression: missing project modules must be caught before startup."""
import shutil
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from check_source import find_problems


class SourceIntegrityTests(unittest.TestCase):
    def test_repository_contains_required_files(self):
        self.assertEqual(find_problems(ROOT), [])

    def test_missing_video_service_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory) / "source"
            copy.mkdir()
            for path in list(ROOT.glob("*.py")) + [
                ROOT / "requirements.txt", ROOT / ".env.example"
            ]:
                shutil.copy2(path, copy / path.name)
            for name in ("templates", "static"):
                shutil.copytree(ROOT / name, copy / name)
            (copy / "video_service.py").unlink()
            self.assertIn("Missing file: video_service.py", find_problems(copy))
