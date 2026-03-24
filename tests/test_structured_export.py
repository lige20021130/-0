import json
import tempfile
import unittest
from pathlib import Path

from src.agents.database_agent import SQLiteSaveTool
from src.config.settings import settings
from src.utils.structured_export import export_structured_dataset


class StructuredExportTest(unittest.TestCase):
    def test_export_structured_dataset_writes_csv_and_jsonl(self) -> None:
        original_sqlite_path = settings.sqlite_path
        original_data_dir = settings.data_dir

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            settings.sqlite_path = str(tmp_path / "export.db")
            settings.data_dir = str(tmp_path / "data")

            try:
                SQLiteSaveTool()._run(
                    {
                        "paper_id": "paper-export-001",
                        "title": "Export Paper",
                        "authors": ["Alice"],
                        "year": 2026,
                        "journal": "Export Journal",
                        "doi": "10.1234/export.001",
                        "nanozyme": {
                            "nanozyme_type": "Fe3O4",
                            "composition": "Fe3O4",
                            "size_nm": 12.5,
                            "morphology": "sphere",
                        },
                        "kinetics": [
                            {
                                "substrate": "TMB",
                                "km_mM": 0.25,
                                "enzyme_mimicking": "POD",
                            }
                        ],
                        "application": {
                            "application_field": "biosensor",
                            "detection_target": "H2O2",
                        },
                    }
                )

                result = export_structured_dataset()
                csv_path = Path(result["csv_path"])
                jsonl_path = Path(result["jsonl_path"])

                self.assertTrue(csv_path.exists())
                self.assertTrue(jsonl_path.exists())
                self.assertEqual(result["rows"], 1)
                self.assertIn("paper-export-001", csv_path.read_text(encoding="utf-8-sig"))

                jsonl_lines = jsonl_path.read_text(encoding="utf-8").splitlines()
                self.assertEqual(len(jsonl_lines), 1)
                payload = json.loads(jsonl_lines[0])
                self.assertEqual(payload["paper_id"], "paper-export-001")
                self.assertEqual(payload["nanozyme_type"], "Fe3O4")
            finally:
                settings.sqlite_path = original_sqlite_path
                settings.data_dir = original_data_dir


if __name__ == "__main__":
    unittest.main()
