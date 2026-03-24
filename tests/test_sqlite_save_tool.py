import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from src.agents.database_agent import SQLiteSaveTool
from src.config.settings import settings


class SQLiteSaveToolSmokeTest(unittest.TestCase):
    def test_save_tool_persists_minimal_record(self) -> None:
        tool = SQLiteSaveTool()
        original_sqlite_path = settings.sqlite_path

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "smoke.db"
            settings.sqlite_path = str(db_path)

            try:
                result = tool._run(
                    {
                        "paper_id": "paper-smoke-001",
                        "title": "Smoke Test Paper",
                        "authors": ["Alice", "Bob"],
                        "year": 2026,
                        "journal": "Test Journal",
                        "doi": "10.1234/smoke.001",
                        "abstract": "A local save smoke test.",
                        "nanozyme": {
                            "nanozyme_type": "Fe3O4",
                            "composition": "Fe3O4",
                            "size_nm": 12.5,
                            "morphology": "sphere",
                        },
                        "synthesis": {
                            "method": "hydrothermal",
                            "precursors": ["FeCl3"],
                            "temperature_celsius": 180,
                            "reaction_time_h": 6,
                            "solvent": "water",
                        },
                        "kinetics": [
                            {
                                "substrate": "TMB",
                                "km_mM": 0.25,
                                "vmax_uM_s": 12.0,
                                "enzyme_mimicking": "POD",
                            }
                        ],
                        "application": {
                            "application_field": "biosensor",
                            "detection_target": "H2O2",
                            "lod_nM": 8.0,
                        },
                        "figures": [
                            {
                                "figure_id": "fig-1",
                                "figure_type": "bar_chart",
                                "caption": "Figure 1",
                                "image_path": "figure.png",
                                "extracted_data": {"bars": 3},
                            }
                        ],
                    }
                )

                payload = json.loads(result)
                self.assertEqual(payload["status"], "success")

                conn = sqlite3.connect(str(db_path))
                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) FROM papers")
                self.assertEqual(cursor.fetchone()[0], 1)
                cursor.execute("SELECT COUNT(*) FROM nanozyme_data")
                self.assertEqual(cursor.fetchone()[0], 1)
                cursor.execute("SELECT COUNT(*) FROM kinetics_data")
                self.assertEqual(cursor.fetchone()[0], 1)
                cursor.execute("SELECT COUNT(*) FROM figures_data")
                self.assertEqual(cursor.fetchone()[0], 1)
                conn.close()
            finally:
                settings.sqlite_path = original_sqlite_path


if __name__ == "__main__":
    unittest.main()
