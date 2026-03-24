import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.run_direct_p0_smoke import compute_final_status, init_run_context, run_direct_p0_smoke, validate_sqlite_outputs, write_json
from src.agents.database_agent import init_sqlite_tables
from src.config.settings import settings


class DirectP0SmokeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.original_sqlite_path = settings.sqlite_path
        settings.sqlite_path = str(Path(self.tempdir.name) / "smoke.db")
        init_sqlite_tables()

    def tearDown(self) -> None:
        settings.sqlite_path = self.original_sqlite_path
        self.tempdir.cleanup()

    def test_run_summary_generation(self) -> None:
        run_ctx = init_run_context("paper-1")
        summary = {
            "run_id": run_ctx["run_id"],
            "paper_id": "paper-1",
            "final_status": "partial_success",
            "sqlite_validation": {},
        }
        path = run_ctx["run_dir"] / "run_summary.json"
        write_json(path, summary)
        self.assertTrue(path.exists())
        self.assertIn("paper-1", path.read_text(encoding="utf-8"))

    def test_sqlite_validation_output_structure(self) -> None:
        results = validate_sqlite_outputs("paper-1", "run-1")
        self.assertEqual(
            set(results.keys()),
            {"papers", "nanozyme_data", "kinetics_data", "structured_records", "canonical_documents", "review_tasks"},
        )
        self.assertTrue(all("query_success" in item for item in results.values()))

    def test_compute_final_status(self) -> None:
        self.assertEqual(
            compute_final_status(True, True, True, None, {"nanozyme_type": {"value": None}}),
            "success_empty_or_non_target",
        )
        self.assertEqual(
            compute_final_status(True, False, False, None, {"nanozyme_type": {"value": "Fe3O4"}}),
            "partial_success",
        )
        self.assertEqual(
            compute_final_status(False, False, False, "parse", {}),
            "failure",
        )

    @patch("scripts.run_direct_p0_smoke.run_storage_stage")
    @patch("scripts.run_direct_p0_smoke.run_extraction_stage")
    @patch("scripts.run_direct_p0_smoke.run_parse_stage")
    @patch("scripts.run_direct_p0_smoke.prepare_safe_pdf_path")
    def test_heuristic_mode_summary_fields(self, mock_safe, mock_parse, mock_extract, mock_store) -> None:
        mock_safe.return_value = ("paper.pdf", {"original_path": "paper.pdf", "working_path": "paper.pdf"})
        mock_parse.return_value = (type("Parsed", (), {"parser_used": "docling"})(), {"pages": 1, "blocks": 1, "tables": 0, "figures": 0})
        mock_extract.return_value = (type("Doc", (), {"model_dump": lambda self: {}, "run_metadata": type("RM", (), {"run_id": "run-1"})()})(), {
            "provider": "modelscope",
            "model": "ZhipuAI/GLM-5",
            "retrieval_stats": {},
            "extraction_summary": {"nanozyme_type": {"value": None}},
            "verification_summary": {},
        })
        mock_store.return_value = {
            "canonical_saved": True,
            "legacy_exported": True,
            "structured_record_written": True,
            "review_task_count": 0,
            "review_ids": [],
        }

        summary = run_direct_p0_smoke(pdf_path="paper.pdf", paper_id="paper-1", mode="heuristic")
        self.assertEqual(summary["requested_mode"], "heuristic")
        self.assertEqual(summary["effective_mode"], "heuristic")
        self.assertFalse(summary["fallback_used"])

    @patch("scripts.run_direct_p0_smoke.run_storage_stage")
    @patch("scripts.run_direct_p0_smoke.run_extraction_stage")
    @patch("scripts.run_direct_p0_smoke.run_parse_stage")
    @patch("scripts.run_direct_p0_smoke.prepare_safe_pdf_path")
    def test_auto_mode_records_fallback(self, mock_safe, mock_parse, mock_extract, mock_store) -> None:
        mock_safe.return_value = ("paper.pdf", {"original_path": "paper.pdf", "working_path": "paper.pdf"})
        mock_parse.return_value = (type("Parsed", (), {"parser_used": "docling"})(), {"pages": 1, "blocks": 1, "tables": 0, "figures": 0})
        mock_extract.side_effect = [
            RuntimeError("llm unavailable"),
            (type("Doc", (), {"model_dump": lambda self: {}, "run_metadata": type("RM", (), {"run_id": "run-1"})()})(), {
                "provider": "modelscope",
                "model": "ZhipuAI/GLM-5",
                "retrieval_stats": {},
                "extraction_summary": {"nanozyme_type": {"value": None}},
                "verification_summary": {},
            }),
        ]
        mock_store.return_value = {
            "canonical_saved": True,
            "legacy_exported": True,
            "structured_record_written": True,
            "review_task_count": 0,
            "review_ids": [],
        }

        summary = run_direct_p0_smoke(pdf_path="paper.pdf", paper_id="paper-1", mode="auto")
        self.assertEqual(summary["requested_mode"], "auto")
        self.assertEqual(summary["effective_mode"], "heuristic")
        self.assertTrue(summary["fallback_used"])
        self.assertIn("llm unavailable", summary["fallback_reason"])

    @patch("scripts.run_direct_p0_smoke.run_extraction_stage")
    @patch("scripts.run_direct_p0_smoke.run_parse_stage")
    @patch("scripts.run_direct_p0_smoke.prepare_safe_pdf_path")
    def test_llm_mode_failure_not_masked(self, mock_safe, mock_parse, mock_extract) -> None:
        mock_safe.return_value = ("paper.pdf", {"original_path": "paper.pdf", "working_path": "paper.pdf"})
        mock_parse.return_value = (type("Parsed", (), {"parser_used": "docling"})(), {"pages": 1, "blocks": 1, "tables": 0, "figures": 0})
        mock_extract.side_effect = RuntimeError("structured output failed")

        summary = run_direct_p0_smoke(pdf_path="paper.pdf", paper_id="paper-1", mode="llm")
        self.assertEqual(summary["requested_mode"], "llm")
        self.assertEqual(summary["effective_mode"], "llm")
        self.assertFalse(summary["fallback_used"])
        self.assertEqual(summary["final_status"], "failure")


if __name__ == "__main__":
    unittest.main()
