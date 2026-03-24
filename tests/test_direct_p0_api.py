import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.api.server import app


class DirectP0ApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    @patch("src.api.server.run_direct_p0_smoke")
    def test_smoke_direct_returns_structured_result(self, mock_run) -> None:
        mock_run.return_value = {
            "run_id": "run-1",
            "paper_id": "paper-1",
            "final_status": "success",
            "requested_mode": "heuristic",
            "effective_mode": "heuristic",
            "canonical_saved": True,
            "legacy_exported": True,
            "review_task_count": 0,
        }
        response = self.client.post(
            "/api/v1/p0/smoke-direct",
            json={
                "pdf_path": "paper.pdf",
                "paper_id": "paper-1",
                "preferred_parser": "auto",
                "mode": "heuristic",
            },
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["run_id"], "run-1")
        self.assertEqual(payload["effective_mode"], "heuristic")

    def test_smoke_direct_validates_required_fields(self) -> None:
        response = self.client.post("/api/v1/p0/smoke-direct", json={"paper_id": "paper-1"})
        self.assertEqual(response.status_code, 422)

    def test_smoke_direct_rejects_invalid_mode(self) -> None:
        response = self.client.post(
            "/api/v1/p0/smoke-direct",
            json={
                "pdf_path": "paper.pdf",
                "paper_id": "paper-1",
                "preferred_parser": "auto",
                "mode": "invalid",
            },
        )
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
