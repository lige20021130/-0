import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz
from fastapi.testclient import TestClient

from src.agents.database_agent import SQLiteSaveTool
from src.api.server import app
from src.config.settings import settings
from src.orchestrator import orchestrator


class UploadProcessIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tempdir.name)
        self.upload_pdf = self.tmp_path / "integration-upload.pdf"
        self.existing_pdf = self.tmp_path / "integration-process.pdf"

        for pdf_path, text in (
            (self.upload_pdf, "Upload integration PDF"),
            (self.existing_pdf, "Process integration PDF"),
        ):
            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((72, 72), "Abstract")
            page.insert_text((72, 108), text)
            doc.save(pdf_path)
            doc.close()

        self.original_settings = {
            "data_dir": settings.data_dir,
            "sqlite_path": settings.sqlite_path,
        }
        settings.data_dir = str(self.tmp_path / "data")
        settings.sqlite_path = str(self.tmp_path / "nanozyme.db")
        orchestrator.active_pipelines.clear()

    def tearDown(self) -> None:
        settings.data_dir = self.original_settings["data_dir"]
        settings.sqlite_path = self.original_settings["sqlite_path"]
        orchestrator.active_pipelines.clear()
        self.tempdir.cleanup()

    @staticmethod
    async def _fake_run_full_pipeline(pdf_path: str, paper_id: str | None = None, pipeline_id: str | None = None) -> dict:
        path = Path(pdf_path)
        resolved_paper_id = paper_id or path.stem
        if not path.exists():
            raise FileNotFoundError(f"Expected uploaded pdf to exist: {path}")

        SQLiteSaveTool()._run(
            {
                "paper_id": resolved_paper_id,
                "title": f"Integrated {resolved_paper_id}",
                "authors": ["Integration Bot"],
                "year": 2026,
                "journal": "Integration Journal",
                "doi": f"10.1234/{resolved_paper_id}",
                "abstract": f"Saved from {path.name}",
                "pdf_path": str(path),
                "extraction_status": "done",
                "overall_confidence": 0.95,
                "conflict_count": 0,
                "nanozyme": {
                    "nanozyme_type": "Fe3O4",
                    "composition": "Fe3O4",
                    "size_nm": 11.5,
                    "morphology": "sphere",
                },
                "synthesis": {
                    "method": "hydrothermal",
                    "precursors": ["FeCl3"],
                },
                "kinetics": [
                    {
                        "substrate": "TMB",
                        "km_mM": 0.22,
                        "vmax_uM_s": 10.8,
                        "enzyme_mimicking": "POD",
                    }
                ],
                "application": {
                    "application_field": "biosensor",
                    "detection_target": "H2O2",
                },
            }
        )
        return {
            "paper_id": resolved_paper_id,
            "pipeline_id": pipeline_id,
            "pdf_path": str(path),
        }

    @patch("src.api.server.orchestrator.run_full_pipeline")
    def test_upload_endpoint_runs_pipeline_and_list_query_sees_saved_record(self, mock_run_full_pipeline) -> None:
        mock_run_full_pipeline.side_effect = self._fake_run_full_pipeline

        with TestClient(app) as client:
            with self.upload_pdf.open("rb") as file_obj:
                response = client.post(
                    "/api/v1/papers/upload",
                    headers={"host": "proxy.example.com"},
                    files={"file": (self.upload_pdf.name, file_obj, "application/pdf")},
                )

            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertEqual(payload["status"], "uploaded")
            self.assertEqual(payload["paper_id"], "integration-upload")
            self.assertTrue(Path(payload["file_path"]).exists())
            self.assertTrue(str(Path(settings.raw_path) / self.upload_pdf.name) == payload["file_path"])
            self.assertEqual(
                payload["ws_url"],
                f"ws://proxy.example.com/ws/pipeline/{payload['pipeline_id']}",
            )

            list_response = client.get("/api/v1/papers")
            self.assertEqual(list_response.status_code, 200)
            list_payload = list_response.json()
            self.assertEqual(list_payload["count"], 1)
            row = list_payload["data"][0]
            self.assertEqual(row["paper_id"], "integration-upload")
            self.assertEqual(row["nanozyme_type"], "Fe3O4")
            self.assertEqual(row["application_field"], "biosensor")
            self.assertEqual(row["enzyme_mimicking"], "POD")

    @patch("src.api.server.orchestrator.run_full_pipeline")
    def test_process_endpoint_runs_pipeline_for_existing_pdf_and_list_query_returns_record(self, mock_run_full_pipeline) -> None:
        mock_run_full_pipeline.side_effect = self._fake_run_full_pipeline

        with TestClient(app) as client:
            response = client.post(
                "/api/v1/papers/process",
                headers={"host": "proxy.example.com"},
                params={
                    "paper_id": "integration-process",
                    "pdf_path": str(self.existing_pdf),
                },
            )

            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertEqual(payload["status"], "started")
            self.assertEqual(payload["paper_id"], "integration-process")
            self.assertIn("pipeline_id", payload)
            self.assertEqual(
                payload["ws_url"],
                f"ws://proxy.example.com/ws/pipeline/{payload['pipeline_id']}",
            )

            list_response = client.get("/api/v1/papers")
            self.assertEqual(list_response.status_code, 200)
            list_payload = list_response.json()
            self.assertEqual(list_payload["count"], 1)
            row = list_payload["data"][0]
            self.assertEqual(row["paper_id"], "integration-process")
            self.assertEqual(row["nanozyme_type"], "Fe3O4")
            self.assertEqual(row["application_field"], "biosensor")


if __name__ == "__main__":
    unittest.main()
