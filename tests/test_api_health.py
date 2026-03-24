import unittest

from fastapi.testclient import TestClient

from src.api.server import app


class HealthApiSmokeTest(unittest.TestCase):
    def test_health_endpoint_returns_expected_shape(self) -> None:
        client = TestClient(app)

        response = client.get("/api/v1/health")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "healthy")
        self.assertEqual(payload["version"], "1.0.0")
        self.assertIn("pipeline", payload)
        self.assertIn("llm_model", payload)
        self.assertIn("vision_model", payload)


if __name__ == "__main__":
    unittest.main()
