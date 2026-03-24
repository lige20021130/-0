import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from src.agents.database_agent import SQLiteSaveTool
from src.api.server import app
from src.config.settings import settings


class ListPapersApiSmokeTest(unittest.TestCase):
    def test_list_papers_returns_object_rows(self) -> None:
        original_sqlite_path = settings.sqlite_path
        tool = SQLiteSaveTool()

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "papers.db"
            settings.sqlite_path = str(db_path)

            try:
                tool._run(
                    {
                        "paper_id": "paper-api-001",
                        "title": "API Smoke Paper",
                        "authors": ["Alice"],
                        "year": 2026,
                        "journal": "API Journal",
                        "doi": "10.1234/api.001",
                        "nanozyme": {
                            "nanozyme_type": "CeO2",
                            "size_nm": 9.2,
                            "morphology": "sphere",
                        },
                        "kinetics": [
                            {
                                "substrate": "TMB",
                                "km_mM": 0.15,
                                "vmax_uM_s": 10.5,
                                "enzyme_mimicking": "POD",
                            }
                        ],
                        "application": {
                            "application_field": "colorimetry",
                            "detection_target": "glucose",
                        },
                    }
                )

                client = TestClient(app)
                response = client.get("/api/v1/papers")

                self.assertEqual(response.status_code, 200)
                payload = response.json()
                self.assertEqual(payload["count"], 1)
                row = payload["data"][0]
                self.assertEqual(row["paper_id"], "paper-api-001")
                self.assertEqual(row["nanozyme_type"], "CeO2")
                self.assertEqual(row["application_field"], "colorimetry")
                self.assertEqual(row["enzyme_mimicking"], "POD")
            finally:
                settings.sqlite_path = original_sqlite_path


if __name__ == "__main__":
    unittest.main()
