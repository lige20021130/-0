import tempfile
import unittest
from pathlib import Path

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
from src.storage.legacy_export import append_structured_record_from_canonical, export_canonical_to_legacy


class CanonicalExportTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.original_sqlite_path = settings.sqlite_path
        settings.sqlite_path = str(Path(self.tempdir.name) / "canonical.db")
        init_sqlite_tables()

    def tearDown(self) -> None:
        settings.sqlite_path = self.original_sqlite_path
        self.tempdir.cleanup()

    def _sample_doc(self) -> CanonicalExtractionDocument:
        return CanonicalExtractionDocument(
            paper=CanonicalPaper(paper_id="paper-1", title="Sample"),
            entities=[
                CanonicalEntity(
                    entity_id="ent_001",
                    nanozyme_type=CanonicalFieldValue(value="Fe3O4", status=FieldStatus.REPORTED, confidence=0.9, evidence_ids=["e1"]),
                    role=CanonicalFieldValue(value="primary", status=FieldStatus.REPORTED, confidence=0.9, evidence_ids=["e2"]),
                )
            ],
            activities=[
                CanonicalActivity(
                    activity_id="act_001",
                    entity_id="ent_001",
                    enzyme_mimicking=CanonicalFieldValue(value="POD", status=FieldStatus.REPORTED, confidence=0.8, evidence_ids=["e3"]),
                    substrate=CanonicalFieldValue(value="TMB", status=FieldStatus.REPORTED, confidence=0.8, evidence_ids=["e4"]),
                )
            ],
            kinetics=[
                CanonicalKinetics(
                    kinetic_id="kin_001",
                    activity_id="act_001",
                    assay_method=CanonicalFieldValue(value="UV-vis", status=FieldStatus.REPORTED, confidence=0.8, evidence_ids=["e5"]),
                    km=CanonicalFieldValue(value=0.25, raw_value=0.25, raw_unit="mM", canonical_unit="mM", status=FieldStatus.REPORTED, confidence=0.8, evidence_ids=["e5"]),
                    vmax=CanonicalFieldValue(value=12.0, raw_value=12.0, raw_unit="uM/s", status=FieldStatus.REPORTED, confidence=0.8, evidence_ids=["e6"]),
                )
            ],
            evidences=[
                EvidenceObject(evidence_id="e1", source_type=CandidateSourceType.TEXT, snippet="Fe3O4 nanozyme"),
            ],
            run_metadata=CanonicalRunMetadata(
                run_id="run-1",
                paper_id="paper-1",
                pipeline_version="p0",
                schema_version="canonical_v1",
                created_at="2026-03-23T12:00:00",
            ),
        )

    def test_save_canonical_document_blob(self) -> None:
        conn = get_sqlite_conn()
        save_canonical_document(self._sample_doc(), conn)
        loaded = load_latest_canonical_by_paper_id("paper-1", conn)
        conn.close()
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.paper.paper_id, "paper-1")

    def test_export_primary_entity_to_legacy_tables(self) -> None:
        conn = get_sqlite_conn()
        doc = self._sample_doc()
        save_canonical_document(doc, conn)
        result = export_canonical_to_legacy(doc, conn)
        self.assertEqual(result["status"], "success")
        cursor = conn.cursor()
        cursor.execute("SELECT nanozyme_type FROM nanozyme_data WHERE paper_id = ?", ("paper-1",))
        self.assertEqual(cursor.fetchone()[0], "Fe3O4")
        cursor.execute("SELECT assay_method FROM kinetics_data WHERE paper_id = ?", ("paper-1",))
        self.assertEqual(cursor.fetchone()[0], "UV-vis")
        conn.close()

    def test_structured_records_append_from_canonical(self) -> None:
        conn = get_sqlite_conn()
        doc = self._sample_doc()
        append_structured_record_from_canonical(doc, conn)
        cursor = conn.cursor()
        cursor.execute("SELECT run_id, schema_version FROM structured_records WHERE paper_id = ?", ("paper-1",))
        row = cursor.fetchone()
        conn.close()
        self.assertEqual(row[0], "run-1")
        self.assertEqual(row[1], "canonical_v1")


if __name__ == "__main__":
    unittest.main()
