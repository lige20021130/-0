import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from src.agents.database_agent import SQLiteSaveTool
from src.config.settings import settings
from src.utils.structured_export import export_structured_dataset


class StructuredHistoryTest(unittest.TestCase):
    def test_repeated_extractions_append_history_with_timestamp(self) -> None:
        original_sqlite_path = settings.sqlite_path
        original_data_dir = settings.data_dir

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            settings.sqlite_path = str(tmp_path / "history.db")
            settings.data_dir = str(tmp_path / "data")

            try:
                tool = SQLiteSaveTool()
                first = {
                    "paper_id": "paper-history-001",
                    "title": "History Paper",
                    "authors": ["Alice"],
                    "year": 2026,
                    "journal": "History Journal",
                    "doi": "10.1234/history.001",
                    "nanozyme": {
                        "nanozyme_type": "Fe3O4",
                        "composition": "Fe3O4",
                        "size_nm": 11.0,
                        "morphology": "sphere",
                    },
                    "kinetics": [{"substrate": "TMB", "enzyme_mimicking": "POD"}],
                }
                second = {
                    **first,
                    "nanozyme": {
                        "nanozyme_type": "CeO2",
                        "composition": "CeO2",
                        "size_nm": 15.0,
                        "morphology": "cube",
                    },
                }

                json.loads(tool._run(first))
                json.loads(tool._run(second))

                conn = sqlite3.connect(settings.sqlite_path)
                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) FROM papers")
                self.assertEqual(cursor.fetchone()[0], 1)
                cursor.execute("SELECT COUNT(*) FROM nanozyme_data")
                self.assertEqual(cursor.fetchone()[0], 1)
                cursor.execute("SELECT COUNT(*) FROM structured_records")
                self.assertEqual(cursor.fetchone()[0], 2)
                cursor.execute(
                    "SELECT nanozyme_type, recorded_at FROM structured_records ORDER BY id DESC LIMIT 1"
                )
                latest_type, recorded_at = cursor.fetchone()
                conn.close()

                self.assertEqual(latest_type, "CeO2")
                self.assertTrue(recorded_at)

                export_result = export_structured_dataset()
                jsonl_lines = Path(export_result["jsonl_path"]).read_text(encoding="utf-8").splitlines()
                self.assertEqual(len(jsonl_lines), 2)
                latest_payload = json.loads(jsonl_lines[0])
                self.assertEqual(latest_payload["nanozyme_type"], "CeO2")
                self.assertIn("recorded_at", latest_payload)
            finally:
                settings.sqlite_path = original_sqlite_path
                settings.data_dir = original_data_dir


if __name__ == "__main__":
    unittest.main()
