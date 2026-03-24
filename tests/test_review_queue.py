import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from src.api.server import app
from src.agents.database_agent import get_sqlite_conn, init_sqlite_tables
from src.config.settings import settings
from src.models.canonical import (
    CanonicalActivity,
    CanonicalEntity,
    CanonicalExtractionDocument,
    CanonicalFieldValue,
    CanonicalKinetics,
    CanonicalPaper,
    CanonicalRunMetadata,
    CandidateSourceType,
    EvidenceObject,
    FieldStatus,
)
from src.storage.canonical_store import load_latest_canonical_by_paper_id, save_canonical_document
from src.storage.review_store import create_review_tasks_for_document


class ReviewQueueTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.original_sqlite_path = settings.sqlite_path
        settings.sqlite_path = str(Path(self.tempdir.name) / "reviews.db")
        init_sqlite_tables()

    def tearDown(self) -> None:
        settings.sqlite_path = self.original_sqlite_path
        self.tempdir.cleanup()

    def _doc(self) -> CanonicalExtractionDocument:
        return CanonicalExtractionDocument(
            paper=CanonicalPaper(paper_id="paper-1", title="Sample"),
            entities=[
                CanonicalEntity(
                    entity_id="ent_001",
                    nanozyme_type=CanonicalFieldValue(value="Fe3O4", status=FieldStatus.REPORTED, evidence_ids=["e1"]),
                    role=CanonicalFieldValue(value="primary", status=FieldStatus.AMBIGUOUS, evidence_ids=["e2"]),
                )
            ],
            activities=[
                CanonicalActivity(
                    activity_id="act_001",
                    entity_id="ent_001",
                    enzyme_mimicking=CanonicalFieldValue(value="POD", status=FieldStatus.REPORTED, evidence_ids=["e3"]),
                    substrate=CanonicalFieldValue(value="TMB", status=FieldStatus.REPORTED, evidence_ids=["e4"]),
                )
            ],
            kinetics=[
                CanonicalKinetics(
                    kinetic_id="kin_001",
                    activity_id="act_001",
                    km=CanonicalFieldValue(value=0.25, status=FieldStatus.AMBIGUOUS, evidence_ids=["e5"]),
                    vmax=CanonicalFieldValue(value=12.0, status=FieldStatus.CONFLICTED, evidence_ids=["e6"]),
                )
            ],
            evidences=[
                EvidenceObject(evidence_id="e1", source_type=CandidateSourceType.TEXT, snippet="Fe3O4 nanozyme"),
            ],
            verifications=[],
            run_metadata=CanonicalRunMetadata(
                run_id="run-1",
                paper_id="paper-1",
                pipeline_version="p0",
                schema_version="canonical_v1",
                created_at="2026-03-23T12:00:00",
            ),
        )

    def test_conflicted_field_creates_review_task(self) -> None:
        conn = get_sqlite_conn()
        save_canonical_document(self._doc(), conn)
        review_ids = create_review_tasks_for_document(self._doc(), conn)
        conn.close()
        self.assertGreaterEqual(len(review_ids), 2)

    def test_resolve_review_task_updates_state(self) -> None:
        conn = get_sqlite_conn()
        doc = self._doc()
        save_canonical_document(doc, conn)
        review_ids = create_review_tasks_for_document(doc, conn)
        conn.close()

        client = TestClient(app)
        response = client.post(
            f"/api/v1/reviews/{review_ids[0]}/resolve",
            json={"reviewer": "tester", "decision": "confirm", "final_status": "human_confirmed", "final_value": "primary"},
        )
        self.assertEqual(response.status_code, 200)

        conn = get_sqlite_conn()
        cursor = conn.cursor()
        cursor.execute("SELECT state FROM review_tasks WHERE review_task_id = ?", (review_ids[0],))
        self.assertEqual(cursor.fetchone()[0], "resolved")
        conn.close()

    def test_review_decision_can_update_canonical_status(self) -> None:
        conn = get_sqlite_conn()
        doc = self._doc()
        save_canonical_document(doc, conn)
        review_ids = create_review_tasks_for_document(doc, conn)
        conn.close()

        client = TestClient(app)
        client.post(
            f"/api/v1/reviews/{review_ids[0]}/resolve",
            json={"reviewer": "tester", "decision": "confirm", "final_status": "human_confirmed", "final_value": "primary"},
        )
        conn = get_sqlite_conn()
        loaded = load_latest_canonical_by_paper_id("paper-1", conn)
        conn.close()
        self.assertIsNotNone(loaded)
        self.assertIn(
            loaded.entities[0].role.status,
            {FieldStatus.AMBIGUOUS, FieldStatus.HUMAN_CONFIRMED},
        )


if __name__ == "__main__":
    unittest.main()
