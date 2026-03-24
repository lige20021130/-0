import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz
from fastapi.testclient import TestClient

import main
from celery_app import celery_app, submit_extraction_workflow
from src.config.settings import settings
from workflow_store import create_job, get_job, init_job_store


class CeleryTaskApiSmokeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tempdir.name)
        self.pdf_path = self.tmp_path / "sample.pdf"

        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 72), "Abstract")
        page.insert_text(
            (72, 108),
            "Fe3O4 nanozyme with peroxidase activity showed Km = 0.25 mM for TMB in a biosensor assay.",
        )
        doc.save(self.pdf_path)
        doc.close()

        self.original_settings = {
            "workflow_db_path": settings.workflow_db_path,
            "task_artifact_dir": settings.task_artifact_dir,
            "sqlite_path": settings.sqlite_path,
            "work_dir": settings.work_dir,
        }
        self.original_celery_conf = {
            "task_always_eager": celery_app.conf.task_always_eager,
            "broker_url": celery_app.conf.broker_url,
            "result_backend": celery_app.conf.result_backend,
            "task_store_eager_result": celery_app.conf.task_store_eager_result,
        }

        settings.workflow_db_path = str(self.tmp_path / "workflows.db")
        settings.task_artifact_dir = str(self.tmp_path / "tasks")
        settings.sqlite_path = str(self.tmp_path / "nanozyme.db")
        settings.work_dir = str(self.tmp_path)

        celery_app.conf.task_always_eager = True
        celery_app.conf.broker_url = "memory://"
        celery_app.conf.result_backend = "cache+memory://"
        celery_app.conf.task_store_eager_result = True

        init_job_store()

    def tearDown(self) -> None:
        settings.workflow_db_path = self.original_settings["workflow_db_path"]
        settings.task_artifact_dir = self.original_settings["task_artifact_dir"]
        settings.sqlite_path = self.original_settings["sqlite_path"]
        settings.work_dir = self.original_settings["work_dir"]

        celery_app.conf.task_always_eager = self.original_celery_conf["task_always_eager"]
        celery_app.conf.broker_url = self.original_celery_conf["broker_url"]
        celery_app.conf.result_backend = self.original_celery_conf["result_backend"]
        celery_app.conf.task_store_eager_result = self.original_celery_conf["task_store_eager_result"]

        self.tempdir.cleanup()

    @staticmethod
    def _mock_llm_payload() -> dict:
        return {
            "nanozyme": {
                "nanozyme_type": "Fe3O4",
                "composition": "Fe3O4",
                "size_nm": 12.5,
                "morphology": "sphere",
            },
            "synthesis": {
                "method": "coprecipitation",
                "precursors": ["FeCl3", "FeCl2"],
                "temperature_celsius": 25,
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
        }

    @patch("tasks.extract.text_mining_agent.run_text_mining")
    def test_submit_extraction_workflow_persists_results(self, mock_run_text_mining) -> None:
        mock_run_text_mining.return_value = self._mock_llm_payload()

        job = create_job(str(self.pdf_path), paper_id="celery-test-paper", requested_parser="pymupdf")
        result = submit_extraction_workflow(job["job_id"])
        state = get_job(job["job_id"])

        self.assertTrue(result.successful())
        self.assertEqual(state["status"], "SUCCESS")
        self.assertEqual(state["progress"], 100)
        self.assertEqual(state["current_step"], "save_to_db")
        self.assertTrue(Path(state["result_path"]).exists())

        conn = sqlite3.connect(settings.sqlite_path)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM papers WHERE paper_id = ?", ("celery-test-paper",))
        self.assertEqual(cursor.fetchone()[0], 1)
        cursor.execute("SELECT COUNT(*) FROM kinetics_data WHERE paper_id = ?", ("celery-test-paper",))
        self.assertEqual(cursor.fetchone()[0], 1)
        conn.close()

    @patch("tasks.extract.text_mining_agent.run_text_mining")
    def test_extract_and_task_api_report_workflow_status(self, mock_run_text_mining) -> None:
        mock_run_text_mining.return_value = self._mock_llm_payload()
        client = TestClient(main.app)

        response = client.post(
            "/extract",
            json={
                "pdf_path": str(self.pdf_path),
                "paper_id": "api-test-paper",
                "parser": "pymupdf",
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIn("task_id", payload)
        self.assertEqual(payload["workflow"]["steps"], ["parse_pdf", "extract_entities", "build_graph", "save_to_db"])

        status_response = client.get(f"/task/{payload['task_id']}")
        self.assertEqual(status_response.status_code, 200)
        status_payload = status_response.json()
        self.assertEqual(status_payload["status"], "SUCCESS")
        self.assertEqual(status_payload["progress"], 100)
        self.assertEqual(status_payload["current_step"], "save_to_db")
        self.assertEqual(status_payload["parser_name"], "pymupdf")


if __name__ == "__main__":
    unittest.main()
