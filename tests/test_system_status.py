import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from src.api.server import app
from src.config.settings import settings


class SystemStatusApiTest(unittest.TestCase):
    @patch("src.utils.system_status.scan_local_model_runtimes", new_callable=AsyncMock)
    @patch("src.utils.system_status.test_connection", new_callable=AsyncMock)
    def test_system_status_reports_healthy_when_core_checks_pass(
        self,
        mock_test_connection,
        mock_scan_local_runtimes,
    ) -> None:
        original_data_dir = settings.data_dir
        original_sqlite_path = settings.sqlite_path
        original_always_eager = settings.celery_task_always_eager

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            settings.data_dir = str(tmp_path / "data")
            settings.sqlite_path = str(tmp_path / "data" / "status.db")
            settings.celery_task_always_eager = True
            mock_test_connection.side_effect = [
                {"ok": True, "latency_ms": 12, "message": "ok"},
                {"ok": True, "latency_ms": 18, "message": "ok"},
            ]
            mock_scan_local_runtimes.return_value = []

            try:
                client = TestClient(app)
                response = client.get("/api/v1/system/status")

                self.assertEqual(response.status_code, 200)
                payload = response.json()
                self.assertTrue(payload["runnable"])
                self.assertEqual(payload["status"], "healthy")
                self.assertTrue(any(check["name"] == "sqlite" for check in payload["checks"]))
                self.assertIn("issues", payload)
            finally:
                settings.data_dir = original_data_dir
                settings.sqlite_path = original_sqlite_path
                settings.celery_task_always_eager = original_always_eager

    @patch("src.utils.system_status.scan_local_model_runtimes", new_callable=AsyncMock)
    @patch("src.utils.system_status.test_connection", new_callable=AsyncMock)
    def test_system_status_exposes_unhealthy_reason(
        self,
        mock_test_connection,
        mock_scan_local_runtimes,
    ) -> None:
        original_always_eager = settings.celery_task_always_eager
        settings.celery_task_always_eager = True
        mock_test_connection.side_effect = [
            {"ok": False, "latency_ms": 0, "message": "API Key 未配置"},
            {"ok": True, "latency_ms": 15, "message": "ok"},
        ]
        mock_scan_local_runtimes.return_value = []

        try:
            client = TestClient(app)
            response = client.get("/api/v1/system/status")

            self.assertEqual(response.status_code, 200)
            payload = response.json()
            self.assertFalse(payload["runnable"])
            self.assertEqual(payload["status"], "unhealthy")
            self.assertTrue(any(issue["reason"] == "API Key 未配置" for issue in payload["issues"]))
        finally:
            settings.celery_task_always_eager = original_always_eager


if __name__ == "__main__":
    unittest.main()
